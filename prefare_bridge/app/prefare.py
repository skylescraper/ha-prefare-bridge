"""Reads Prefare's website with a headless browser.

Prefare has no public API: pages are rendered on the server and edits go through
Next.js server actions. So this drives the site the way a person would.
v0.1 is read-only: it never clicks Add, Remove, Save or Skip.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from playwright.async_api import TimeoutError as PWTimeout
from playwright.async_api import async_playwright

BASE = "https://prefaremeals.com"
TZ = ZoneInfo("America/Denver")
EXTRACT_JS = (Path(__file__).parent / "extract.js").read_text()
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MONTHS = ["january", "february", "march", "april", "may", "june", "july",
          "august", "september", "october", "november", "december"]

log = logging.getLogger("prefare")


class LoginError(Exception):
    """Prefare refused the email/password."""


def parse_delivery_date(text: str | None, today: date) -> date | None:
    """'Monday, January 4th' -> date, picking the year that lands nearest today."""
    if not text:
        return None
    m = re.search(r"([A-Za-z]+)\s+(\d{1,2})(?:st|nd|rd|th)?", text.split(",", 1)[-1])
    if not m or m.group(1).lower() not in MONTHS:
        return None
    month, day = MONTHS.index(m.group(1).lower()) + 1, int(m.group(2))
    options = []
    for y in (today.year - 1, today.year, today.year + 1):
        try:
            options.append(date(y, month, day))
        except ValueError:
            pass
    return min(options, key=lambda d: abs((d - today).days)) if options else None


def parse_cutoff(text: str | None, delivery: date | None) -> datetime | None:
    """'Edit by Friday at 10:00 AM MT' -> the last such weekday before delivery."""
    if not text or not delivery:
        return None
    m = re.search(r"Edit by\s+([A-Za-z]+)\s+at\s+(\d{1,2}):(\d{2})\s*([AP]M)", text, re.I)
    if not m or m.group(1).lower() not in WEEKDAYS:
        return None
    wd = WEEKDAYS.index(m.group(1).lower())
    hour = int(m.group(2)) % 12 + (12 if m.group(4).upper() == "PM" else 0)
    d = delivery - timedelta(days=1)
    while d.weekday() != wd:
        d -= timedelta(days=1)
    return datetime.combine(d, time(hour, int(m.group(3))), TZ)


class PrefareClient:
    def __init__(self, email: str, password: str, data_dir: Path, debug: bool):
        self.email = email
        self.password = password
        self.state_file = data_dir / "browser_state.json"
        self.debug_dir = data_dir / "debug"
        self.debug = debug
        self.debug_dir.mkdir(parents=True, exist_ok=True)

    async def scrape(self) -> dict:
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(
                headless=True, args=["--disable-dev-shm-usage", "--disable-gpu"]
            )
            try:
                ctx = await browser.new_context(
                    storage_state=str(self.state_file) if self.state_file.exists() else None,
                    viewport={"width": 1280, "height": 1600},
                    locale="en-US",
                    timezone_id="America/Denver",
                )
                page = await ctx.new_page()
                page.set_default_timeout(30_000)
                await self._ensure_login(page)
                ids = await self._discover_weeks(page)
                weeks, done = [], set()
                # Every week page also lists the other weeks, so keep going until
                # no new week ids turn up.
                while pending := sorted(set(ids) - done):
                    mid = pending[0]
                    done.add(mid)
                    weeks.append(await self._read_week(page, mid))
                    ids = set(ids) | await self._menu_ids_on_page(page)
                log.info("Open weeks: %s", sorted(done))
                await ctx.storage_state(path=str(self.state_file))
            finally:
                await browser.close()
        weeks.sort(key=lambda w: w.get("delivery_date") or "9999")
        return {"weeks": weeks, "fetched_at": datetime.now(TZ).isoformat()}

    # ---------- steps ----------

    async def _wait_loaded(self, page) -> None:
        await page.wait_for_load_state("domcontentloaded")
        try:
            await page.wait_for_function(
                "() => !document.body.innerText.includes('Loading...')", timeout=30_000
            )
        except PWTimeout:
            log.warning("Page still shows 'Loading...' after 30 s: %s", page.url)

    async def _ensure_login(self, page) -> None:
        await page.goto(f"{BASE}/dashboard")
        await self._wait_loaded(page)
        if "/login" not in page.url and await page.locator('a[href^="/menus/"]').count():
            log.info("Already signed in")
            return
        if not self.email or not self.password:
            raise LoginError("Email and password are not set in the app's configuration")
        log.info("Signing in to Prefare")
        await page.goto(f"{BASE}/login")
        await self._wait_loaded(page)
        await page.get_by_label("Email").fill(self.email)
        await page.get_by_label("Password").fill(self.password)
        await page.get_by_role("button", name="Log in", exact=True).last.click()
        try:
            await page.wait_for_url(re.compile(r"/dashboard"), timeout=30_000)
        except PWTimeout as err:
            # Never let the password end up in a debug file.
            try:
                await page.get_by_label("Password").fill("")
            except Exception:
                pass
            await self._dump(page, "login_failed")
            raise LoginError("Prefare did not accept the sign-in (still on the login page)") from err
        await self._wait_loaded(page)

    async def _menu_ids_on_page(self, page) -> set[int]:
        hrefs = await page.eval_on_selector_all(
            'a[href^="/menus/"]', "els => els.map(e => e.getAttribute('href'))"
        )
        found = {int(m.group(1)) for h in hrefs if (m := re.fullmatch(r"/menus/(\d+)", h or ""))}
        m = re.search(r"/menus/(\d+)", page.url)
        if m:
            found.add(int(m.group(1)))
        return found

    async def _discover_weeks(self, page) -> list[int]:
        ids = await self._menu_ids_on_page(page)
        if not ids:
            await self._dump(page, "dashboard")
            raise RuntimeError("No menu weeks found on the dashboard")
        # The week tabs on any menu page list every open week.
        await page.goto(f"{BASE}/menus/{min(ids)}")
        await self._wait_menu(page, min(ids))
        ids |= await self._menu_ids_on_page(page)
        return sorted(ids)

    async def _wait_menu(self, page, menu_id: int) -> None:
        """Wait until a week page has its delivery heading and week tabs."""
        await self._wait_loaded(page)
        try:
            await page.wait_for_function(
                "() => [...document.querySelectorAll('h1,h2,h3,h4')].some(h => /^(Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)day, /.test(h.innerText.trim()))",
                timeout=20_000,
            )
        except PWTimeout:
            log.warning("Menu %s: no delivery heading found", menu_id)
        try:
            await page.locator('a[href^="/menus/"]').first.wait_for(timeout=5_000)
        except PWTimeout:
            pass  # only one week open: no tabs to wait for

    async def _read_week(self, page, menu_id: int) -> dict:
        await page.goto(f"{BASE}/menus/{menu_id}")
        await self._wait_menu(page, menu_id)
        raw = await page.evaluate(EXTRACT_JS)
        if self.debug:
            await self._dump(page, f"menu_{menu_id}", raw)
        for w in raw.get("warnings", []):
            log.warning("Menu %s: %s", menu_id, w)

        today = datetime.now(TZ).date()
        delivery = parse_delivery_date(raw.get("delivery_date_text"), today)
        cutoff = parse_cutoff(raw.get("cutoff_text"), delivery)
        ordered = [i for i in raw.get("menu", []) if i.get("in_order")]
        return {
            "menu_id": menu_id,
            "url": f"{BASE}/menus/{menu_id}",
            "delivery_date": delivery.isoformat() if delivery else None,
            "delivery_label": raw.get("delivery_date_text"),
            "cutoff": cutoff.isoformat() if cutoff else None,
            "cutoff_label": raw.get("cutoff_text"),
            "open": bool(cutoff and cutoff > datetime.now(TZ)),
            "status": raw.get("status"),
            "order_number": raw.get("order_number"),
            "meal_count": len(raw.get("cart") or ordered),
            "kit_count": sum((c.get("qty") or 0) for c in (raw.get("cart") or ordered)),
            "order": raw.get("cart") or [],
            "subtotal": raw.get("subtotal"),
            "delivery_fee": raw.get("delivery_fee"),
            "total": raw.get("total"),
            "menu": raw.get("menu") or [],
            "warnings": raw.get("warnings") or [],
        }

    async def _dump(self, page, name: str, extracted: dict | None = None) -> None:
        """Save what the browser saw, for tuning the page reader (kept in /data, never committed)."""
        try:
            (self.debug_dir / f"{name}.html").write_text(await page.content())
            (self.debug_dir / f"{name}.aria.yaml").write_text(
                await page.locator("body").aria_snapshot()
            )
            if extracted is not None:
                (self.debug_dir / f"{name}.json").write_text(json.dumps(extracted, indent=2))
        except Exception as err:  # debugging aid only; never fail a scrape over it
            log.warning("Could not save debug dump %s: %s", name, err)
