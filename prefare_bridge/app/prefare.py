"""Reads Prefare's website with a headless browser.

Prefare has no public API: pages are rendered on the server and edits go through
Next.js server actions. So this drives the site the way a person would.
v0.1 is read-only: it never clicks Add, Remove, Save or Skip.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from contextlib import asynccontextmanager
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from playwright.async_api import TimeoutError as PWTimeout
from playwright.async_api import async_playwright

BASE = "https://prefaremeals.com"
TZ = ZoneInfo("America/Denver")
EXTRACT_JS = (Path(__file__).parent / "extract.js").read_text()
CONTROLS_JS = (Path(__file__).parent / "controls.js").read_text()
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MONTHS = ["january", "february", "march", "april", "may", "june", "july",
          "august", "september", "october", "november", "december"]

log = logging.getLogger("prefare")


class LoginError(Exception):
    """Prefare refused the email/password."""


def confirm_token_for(menu_id: int, target: dict[str, int]) -> str:
    """Ties a confirmation to one exact order, for today only."""
    key = json.dumps([menu_id, sorted(target.items()), datetime.now(TZ).date().isoformat()])
    return hashlib.sha256(key.encode()).hexdigest()[:10]


class OrderError(Exception):
    """An order change was refused or didn't stick; nothing was saved."""


def fix_delivery_day(d: date) -> date:
    """Prefare delivers on Mondays, but its pages sometimes show the date a day early
    (Sunday). Read a Sunday as the Monday after it; leave any other day alone."""
    return d + timedelta(days=1) if d.weekday() == 6 else d


def delivery_label(d: date) -> str:
    """date -> 'Monday, January 4th', the way Prefare writes it."""
    suffix = "th" if 11 <= d.day <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(d.day % 10, "th")
    return f"{d:%A}, {d:%B} {d.day}{suffix}"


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
    return fix_delivery_day(min(options, key=lambda d: abs((d - today).days))) if options else None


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

    @asynccontextmanager
    async def _session(self):
        """A signed-in browser page; saves the session cookies afterwards."""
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
                yield page
                await ctx.storage_state(path=str(self.state_file))
            finally:
                await browser.close()

    async def scrape(self) -> dict:
        async with self._session() as page:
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
        weeks.sort(key=lambda w: w.get("delivery_date") or "9999")
        return {"weeks": weeks, "fetched_at": datetime.now(TZ).isoformat()}

    # ---------- changing an order ----------

    async def set_order(self, menu_id: int, items: dict[str, int], replace: bool,
                        dry_run: bool, max_kits: int, confirm_over: float = 0,
                        confirm_token: str | None = None, max_per_item: int = 0) -> dict:
        """Make one week's order match `items` ({meal name: kits}) and press Save.

        replace=True: meals not listed go to 0. replace=False: only listed meals change.
        Nothing is saved unless the cart matches exactly what was asked for.
        An order whose total would be over `confirm_over` dollars is not saved until the
        same request comes back with the `confirm_token` from the first answer.
        """
        async with self._session() as page:
            await page.goto(f"{BASE}/menus/{menu_id}")
            await self._wait_menu(page, menu_id)
            before = await page.evaluate(EXTRACT_JS)
            week = self._normalize(before, menu_id)
            if not week["open"]:
                raise OrderError(f"Week {menu_id} is closed for changes ({week.get('cutoff_label')})")
            if before.get("unsaved_changes"):
                raise OrderError("The page already has unsaved changes; not touching it")

            names = {i["name"].lower(): i["name"] for i in before["menu"]}
            current = {i["name"]: (i["qty"] or 0) for i in before["menu"] if i["in_order"]}
            target = {} if replace else dict(current)
            unknown = []
            for raw_name, qty in items.items():
                name = names.get(str(raw_name).strip().lower())
                if not name:
                    unknown.append(raw_name)
                    continue
                q = int(qty)
                if q < 0:
                    raise OrderError(f"Negative quantity for {name}")
                target[name] = q
            if unknown:
                raise OrderError(f"Not on this week's menu: {', '.join(map(str, unknown))}")
            target = {n: q for n, q in target.items() if q > 0}
            too_many = [f"{n} ({q})" for n, q in target.items() if max_per_item and q > max_per_item]
            if too_many:
                raise OrderError(f"Over the {max_per_item}-kit limit per meal: {', '.join(too_many)}")
            if sum(target.values()) > max_kits:
                raise OrderError(f"{sum(target.values())} kits is over the {max_kits}-kit safety limit")

            plan = {n: [current.get(n, 0), target.get(n, 0)]
                    for n in sorted(set(current) | set(target))
                    if current.get(n, 0) != target.get(n, 0)}
            prices = {i["name"]: i.get("price") or 0 for i in before["menu"]}
            estimate = round(sum(prices[n] * q for n, q in target.items())
                             + (week.get("delivery_fee") or 0), 2)
            token = confirm_token_for(menu_id, target)
            confirmed = bool(confirm_over) and confirm_token == token
            result = {"menu_id": menu_id, "delivery_date": week["delivery_date"],
                      "before": current, "target": target, "changes": plan,
                      "estimated_total": estimate, "dry_run": dry_run, "saved": False}

            def needs_confirmation(total: float) -> dict:
                result.update(needs_confirmation=True, confirm_token=token,
                              confirm_total=total, confirm_over=confirm_over)
                return result

            if not plan:
                return result
            if confirm_over and estimate > confirm_over and not confirmed:
                return needs_confirmation(estimate)
            if dry_run:
                return result

            log.info("Week %s: changing %s", menu_id, plan)
            try:
                for name, (_, want) in plan.items():
                    await self._set_qty(page, name, want)
                check = await page.evaluate(EXTRACT_JS)
                got = {i["name"]: (i["qty"] or 0) for i in check["menu"] if i["in_order"]}
                if got != target:
                    raise OrderError(f"Cart doesn't match what was asked for (have {got})")
                # The page's own total is the final word (prices or fees may differ).
                if confirm_over and (check.get("total") or 0) > confirm_over and not confirmed:
                    await self._discard(page)
                    return needs_confirmation(check["total"])
                await page.get_by_role("button", name="Save order", exact=True).click()
                await page.get_by_text("All changes saved").wait_for(timeout=20_000)
            except Exception:
                await self._dump(page, f"order_{menu_id}_failed")
                await self._discard(page)
                raise

            # Read it back fresh to be sure Prefare kept it.
            await page.reload()
            await self._wait_menu(page, menu_id)
            after = await page.evaluate(EXTRACT_JS)
            saved = {i["name"]: (i["qty"] or 0) for i in after["menu"] if i["in_order"]}
            if saved != target:
                raise OrderError(f"Saved, but Prefare now shows {saved}")
            result.update(saved=True, after=saved, total=after.get("total"))
            log.info("Week %s saved: %s (total %s)", menu_id, saved, after.get("total"))
            return result

    async def _set_qty(self, page, name: str, want: int) -> None:
        for _ in range(want + 25):  # every click moves one kit; bounded so it can't run away
            c = await page.evaluate(CONTROLS_JS, name)
            if not c.get("found"):
                raise OrderError(f"Can't find {name} on the page")
            have = c.get("qty")
            if have is None:
                raise OrderError(f"{name}: {c.get('error')}")
            if have == want:
                return
            which = "add" if have == 0 else ("inc" if want > have else "dec")
            await page.locator(f'[data-pb="{which}"]').click()
            # Wait for the count to change before the next click.
            await page.wait_for_function(
                "([js, name, prev]) => { const r = eval(js)(name); return r.qty !== prev; }",
                arg=[CONTROLS_JS, name, have], timeout=10_000,
            )
        raise OrderError(f"{name}: quantity didn't reach {want}")

    async def _discard(self, page) -> None:
        try:
            btn = page.get_by_role("button", name="Discard changes", exact=True)
            if await btn.count():
                await btn.click()
                await page.get_by_role("button", name="Yes, discard changes").click(timeout=5_000)
                log.info("Discarded unsaved changes")
        except Exception as err:
            log.warning("Could not discard changes: %s", err)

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
        return self._normalize(raw, menu_id)

    def _normalize(self, raw: dict, menu_id: int) -> dict:
        today = datetime.now(TZ).date()
        delivery = parse_delivery_date(raw.get("delivery_date_text"), today)
        cutoff = parse_cutoff(raw.get("cutoff_text"), delivery)
        ordered = [i for i in raw.get("menu", []) if i.get("in_order")]
        return {
            "menu_id": menu_id,
            "url": f"{BASE}/menus/{menu_id}",
            "delivery_date": delivery.isoformat() if delivery else None,
            "delivery_label": delivery_label(delivery) if delivery else raw.get("delivery_date_text"),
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
