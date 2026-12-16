"""Prefare Bridge: polls Prefare and publishes menus/orders to Home Assistant."""

from __future__ import annotations

import asyncio
import html
import json
import logging
import os
from datetime import date, datetime, timedelta
from pathlib import Path

import aiohttp
from aiohttp import web

import mail
from mqtt_pub import Publisher
from prefare import (TZ, LoginError, OrderError, PrefareClient, delivery_label, fix_delivery_day,
                     parse_delivery_date)

VERSION = "0.7.0"
DATA = Path("/data")
OPTIONS = DATA / "options.json"
LAST = DATA / "last.json"
UPDATED = DATA / "updated.json"      # delivery date -> {at, by}
MAIL_SEEN = DATA / "mail_seen.json"  # Message-IDs already handled
NL_SEEN = DATA / "nurturelife_seen.json"
NL_STATE = DATA / "nurturelife.json"  # newest NurtureLife delivery read from email
KS_SEEN = DATA / "kingsoopers_seen.json"  # King Soopers confirmation Message-IDs
DELIVERIES = DATA / "deliveries.json"  # every week seen, kept until its delivery day has passed

DELIVERY_KEYS = ("menu_id", "url", "delivery_date", "delivery_label", "cutoff", "open", "status",
                 "order", "meal_count", "kit_count", "subtotal", "delivery_fee", "total")

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("bridge")


async def mqtt_settings() -> dict:
    token = os.environ.get("SUPERVISOR_TOKEN")
    if not token:
        raise RuntimeError("No SUPERVISOR_TOKEN; is this running as a Home Assistant app?")
    async with aiohttp.ClientSession() as s:
        async with s.get("http://supervisor/services/mqtt",
                         headers={"Authorization": f"Bearer {token}"}) as r:
            r.raise_for_status()
            return (await r.json())["data"]


def fix_day(iso: str) -> str:
    """Same as fix_delivery_day, for an ISO date string."""
    return fix_delivery_day(date.fromisoformat(iso)).isoformat()


def fix_days(by_date: dict) -> dict:
    """Move records saved under a Sunday to the Monday; a record already there wins."""
    out = {d: v for d, v in by_date.items() if fix_day(d) == d}
    for d, v in by_date.items():
        out.setdefault(fix_day(d), v)
    return out


def fix_week(w: dict) -> dict:
    d = w.get("delivery_date")
    if not d or fix_day(d) == d:
        return w
    d = fix_day(d)
    return {**w, "delivery_date": d, "delivery_label": delivery_label(date.fromisoformat(d))}


def delivery_record(w: dict) -> dict:
    """What is kept of a week until it's delivered. The menu itself is dropped, but each
    ordered meal keeps its photo, which Prefare stops showing once the menu closes."""
    rec = {k: w.get(k) for k in DELIVERY_KEYS}
    images = {(m.get("name") or "").strip(): m.get("image") for m in w.get("menu") or []}
    rec["order"] = [{**o, "image": o.get("image") or images.get((o.get("name") or "").strip())}
                    for o in w.get("order") or []]
    return rec


class Bridge:
    def __init__(self, opts: dict, pub: Publisher):
        self.opts = opts
        self.pub = pub
        self.client = PrefareClient(opts.get("email", ""), opts.get("password", ""), DATA,
                                    bool(opts.get("debug_dumps", True)))
        self.data: dict = json.loads(LAST.read_text()) if LAST.exists() else {}
        self.status = {"state": "starting", "last_error": None, "last_success": None}
        self.lock = asyncio.Lock()
        self.wake = asyncio.Event()
        self.commands: asyncio.Queue = asyncio.Queue()
        self.aloop = asyncio.get_running_loop()
        self.updated: dict = json.loads(UPDATED.read_text()) if UPDATED.exists() else {}
        self.mail_seen: set = set(json.loads(MAIL_SEEN.read_text())) if MAIL_SEEN.exists() else set()
        self.nl_seen: set = set(json.loads(NL_SEEN.read_text())) if NL_SEEN.exists() else set()
        self.nl: dict = json.loads(NL_STATE.read_text()) if NL_STATE.exists() else {}
        self.ks_seen: set = set(json.loads(KS_SEEN.read_text())) if KS_SEEN.exists() else set()
        self.deliveries: dict = json.loads(DELIVERIES.read_text()) if DELIVERIES.exists() else {}
        # Before 0.6.1 one week could be saved under both its Sunday and its Monday.
        self.updated = fix_days(self.updated)
        self.deliveries = {d: fix_week(v) for d, v in fix_days(self.deliveries).items()}
        if self.data.get("weeks"):
            self.data["weeks"] = [fix_week(w) for w in self.data["weeks"]]

    # ---------- "has this week's order been updated?" ----------

    def _publish(self) -> None:
        """Publish the last read, with each week's updated flag added."""
        if not self.data:
            return
        data = dict(self.data)
        weeks = []
        for w in self.data.get("weeks", []):
            u = self.updated.get(w.get("delivery_date") or "")
            weeks.append({**w, "updated": bool(u), "updated_at": u and u.get("at"), "updated_by": u and u.get("by")})
        data["weeks"] = weeks
        self.pub.publish_data(data)
        self.pub.publish_next_delivery(self._next_delivery())

    # ---------- deliveries still to come (closed weeks included) ----------

    def _remember_weeks(self) -> None:
        """Prefare stops listing a week once its menu closes (Friday), days before it is
        delivered (Monday). Keep the last read of every week until its delivery day has passed."""
        for w in self.data.get("weeks", []):
            d = w.get("delivery_date")
            if d:
                # One record per menu: if Prefare moves a week to another day, the old day goes.
                self.deliveries = {k: v for k, v in self.deliveries.items()
                                   if k == d or v.get("menu_id") != w.get("menu_id")}
                self.deliveries[d] = delivery_record(w)
        self._prune_deliveries()

    def _prune_deliveries(self) -> None:
        today = datetime.now(TZ).date().isoformat()
        self.deliveries = {d: v for d, v in self.deliveries.items() if d >= today}
        DELIVERIES.write_text(json.dumps(self.deliveries, indent=2))

    def _next_delivery(self) -> dict | None:
        today = datetime.now(TZ).date().isoformat()
        listed = {w.get("delivery_date") for w in self.data.get("weeks", [])}
        # Dates the bridge knows had an order but never read (e.g. a week that closed before
        # the bridge started remembering): seed them from the "updated" record.
        for d in self.updated:
            if d >= today and d not in self.deliveries:
                self.deliveries[d] = {"delivery_date": d, "seeded_from": "updated"}
        future = sorted(d for d in self.deliveries if d >= today)
        if not future:
            return None
        d = future[0]
        w = dict(self.deliveries[d])
        u = self.updated.get(d)
        w.update(delivery_date=d, listed=d in listed,
                 open=bool(w.get("open")) and d in listed,
                 updated=bool(u), updated_by=u and u.get("by"))
        return w

    def _mark(self, delivery_date: str | None, updated: bool, by: str, at: str | None = None) -> None:
        if not delivery_date:
            return
        if updated:
            self.updated[delivery_date] = {"at": at or datetime.now(TZ).isoformat(), "by": by}
        else:
            self.updated.pop(delivery_date, None)
        cutoff = (datetime.now(TZ).date() - timedelta(days=45)).isoformat()
        self.updated = {d: v for d, v in self.updated.items() if d >= cutoff}
        UPDATED.write_text(json.dumps(self.updated, indent=2))
        log.info("Week %s marked %s (%s)", delivery_date, "updated" if updated else "not updated", by)

    def _delivery_date_for(self, cmd: dict) -> str | None:
        if cmd.get("delivery_date"):
            return fix_day(str(cmd["delivery_date"]))
        mid = self._menu_id_for(cmd)
        for w in self.data.get("weeks", []):
            if int(w["menu_id"]) == mid:
                return w.get("delivery_date")
        return None

    # ---------- Prefare emails ----------

    async def mail_loop(self) -> None:
        user, pw = self.opts.get("gmail_user"), self.opts.get("gmail_app_password")
        if not user or not pw:
            log.info("Gmail not set up; not reading Prefare emails")
            return
        minutes = int(self.opts.get("mail_poll_minutes", 5))
        while True:
            try:
                new = await asyncio.to_thread(mail.fetch_new, user, pw, self.mail_seen)
                await self._handle_mail(new)
                nl = await asyncio.to_thread(mail.fetch_nurturelife, user, pw, self.nl_seen)
                self._handle_nurturelife(nl)
                ks = await asyncio.to_thread(mail.fetch_kingsoopers, user, pw, self.ks_seen)
                self._handle_kingsoopers(ks)
            except Exception as err:
                log.warning("Reading Gmail failed: %s", err)
                self.status["mail_error"] = f"{type(err).__name__}: {err}"[:200]
                self._set_status(self.status["state"])
            await asyncio.sleep(minutes * 60)

    async def _handle_mail(self, new: list[dict]) -> None:
        if self.status.pop("mail_error", None):
            self._set_status(self.status["state"])
        if not new:
            return
        today = datetime.now(TZ).date()
        for e in new:
            self.mail_seen.add(e["message_id"])
            log.info("Prefare email (%s): %s", e["kind"], e["subject"])
            if e["kind"] == "order_updated":
                d = parse_delivery_date(e.get("delivery_label"), today)
                self._mark(d.isoformat() if d else None, True, "email", e.get("received"))
            elif e.get("problem"):
                self.pub.publish_problem(e)
        MAIL_SEEN.write_text(json.dumps(sorted(self.mail_seen)))
        self.pub.publish_email(new[-1])
        self._publish()

    def _handle_nurturelife(self, new: list[dict]) -> None:
        """Keep the delivery date from the newest NurtureLife email that names one."""
        for e in new:
            self.nl_seen.add(e["message_id"])
            log.info("NurtureLife email: %s -> delivery %s", e["subject"], e.get("delivery_date"))
            if e.get("delivery_date") and (e.get("received") or "") >= (self.nl.get("received") or ""):
                self.nl = {k: e.get(k) for k in ("delivery_date", "edit_by", "subject", "received")}
        if new:
            NL_SEEN.write_text(json.dumps(sorted(self.nl_seen)))
            NL_STATE.write_text(json.dumps(self.nl, indent=2))
        self.pub.publish_nurturelife(self.nl)

    def _handle_kingsoopers(self, new: list[dict]) -> None:
        """Publish each King Soopers order confirmation once (HA records it)."""
        for e in new:
            self.ks_seen.add(e["message_id"])
            o = e.get("order")
            log.info("King Soopers email: %s -> %s", e["subject"], o)
            if not o:
                continue
            payload = {**o, "received": e.get("received"), "subject": e.get("subject")}
            for k in ("delivery_start", "delivery_end"):
                if payload.get(k):
                    payload[k] = datetime.fromisoformat(payload[k]).replace(tzinfo=TZ).isoformat()
            self.pub.publish_kingsoopers_order(payload)
        if new:
            KS_SEEN.write_text(json.dumps(sorted(self.ks_seen)))

    async def refresh(self) -> None:
        async with self.lock:
            log.info("Refreshing from Prefare")
            self._set_status("refreshing")
            try:
                data = await self.client.scrape()
            except LoginError as err:
                log.error("Login failed: %s", err)
                self._set_status("login_failed", str(err))
                return
            except Exception as err:  # keep the app alive; report and retry next cycle
                log.exception("Refresh failed")
                self._set_status("error", f"{type(err).__name__}: {err}")
                return
            self.data = data
            LAST.write_text(json.dumps(data, indent=2))
            self._remember_weeks()
            self._publish()
            self.status["last_success"] = data["fetched_at"]
            warnings = sum(len(w.get("warnings", [])) for w in data["weeks"])
            self._set_status("ok" if not warnings else "ok_with_warnings")
            log.info("Published %d weeks (%d parser warnings)", len(data["weeks"]), warnings)

    # ---------- commands ----------

    def submit(self, cmd: dict) -> None:
        """Called from the MQTT thread."""
        self.aloop.call_soon_threadsafe(self.commands.put_nowait, cmd)

    async def command_worker(self) -> None:
        while True:
            cmd = await self.commands.get()
            await self.run_command(cmd)

    def _menu_id_for(self, cmd: dict) -> int:
        if cmd.get("menu_id") is not None:
            return int(cmd["menu_id"])
        weeks = self.data.get("weeks", [])
        n = int(cmd.get("week", 0))
        if not 1 <= n <= len(weeks):
            raise OrderError(f"No week {n}; give 'week' 1-{len(weeks)} or a 'menu_id'")
        return int(weeks[n - 1]["menu_id"])

    async def run_command(self, cmd: dict) -> dict:
        action = cmd.get("action", "set_order")
        result = {"id": cmd.get("id"), "action": action, "ok": False,
                  "at": datetime.now(TZ).isoformat()}
        if action == "refresh":
            self.wake.set()
            result["ok"] = True
        elif action == "set_order":
            try:
                menu_id = self._menu_id_for(cmd)
                items = cmd.get("items")
                if not isinstance(items, dict):
                    raise OrderError("'items' must be a mapping of meal name to kits")
                async with self.lock:
                    self._set_status("ordering")
                    out = await self.client.set_order(
                        menu_id, items,
                        replace=bool(cmd.get("replace", True)),
                        dry_run=bool(cmd.get("dry_run", False)),
                        max_kits=int(self.opts.get("max_kits", 10)),
                        max_per_item=int(self.opts.get("max_per_item", 4)),
                        confirm_over=float(self.opts.get("confirm_over", 300)),
                        confirm_token=cmd.get("confirm_token"),
                    )
                result.update(out, ok=not out.get("needs_confirmation"))
                if out.get("needs_confirmation"):
                    result["error"] = (f"Total ${out['confirm_total']:.2f} is over "
                                       f"${out['confirm_over']:.0f}; confirm to save")
                self._set_status("ok")
            except (OrderError, LoginError) as err:
                log.error("Order not changed: %s", err)
                result["error"] = str(err)
                self._set_status("ok")  # the bridge itself is fine
            except Exception as err:
                log.exception("Order change failed")
                result["error"] = f"{type(err).__name__}: {err}"
                self._set_status("error", result["error"])
            if result.get("saved"):
                self._mark(result.get("delivery_date"), True, "home_assistant")
                await self.refresh()  # publish the new order to HA right away
        elif action == "mark_updated":
            try:
                d = self._delivery_date_for(cmd)
                if not d:
                    raise OrderError("Which week? Give 'delivery_date', 'menu_id' or 'week'")
                self._mark(d, bool(cmd.get("updated", True)), str(cmd.get("by", "manual")))
                self._publish()
                result.update(ok=True, delivery_date=d)
            except OrderError as err:
                result["error"] = str(err)
        else:
            result["error"] = f"Unknown action {action!r}"
        self.status["last_command"] = {k: result.get(k) for k in
                                       ("id", "action", "ok", "at", "menu_id", "changes", "saved", "dry_run", "error",
                                        "needs_confirmation", "confirm_token", "confirm_total",
                                        "estimated_total", "total")}
        self._set_status(self.status["state"])
        self.pub.publish_result(result)
        return result

    def _set_status(self, state: str, error: str | None = None) -> None:
        self.status["state"] = state
        if error:
            self.status["last_error"] = error
            self.status["last_error_at"] = datetime.now(TZ).isoformat()
        self.pub.publish_status(state, {k: v for k, v in self.status.items() if k != "state"})

    async def rollover_loop(self) -> None:
        """Re-publish shortly after each midnight so a delivered week drops off on time."""
        while True:
            now = datetime.now(TZ)
            nxt = (now + timedelta(days=1)).replace(hour=0, minute=1, second=0, microsecond=0)
            await asyncio.sleep((nxt - now).total_seconds())
            self._prune_deliveries()
            self._publish()

    def _seed_from_debug(self) -> None:
        """Weeks that closed before this memory existed: recover them from the debug page copies."""
        for p in sorted((DATA / "debug").glob("menu_*.json")):
            try:
                mid = int(p.stem.split("_", 1)[1])
                w = self.client._normalize(json.loads(p.read_text()), mid)
            except Exception as err:
                log.warning("Skipping %s: %s", p.name, err)
                continue
            d = w.get("delivery_date")
            if d and (d not in self.deliveries or self.deliveries[d].get("seeded_from")):
                self.deliveries[d] = delivery_record(w)
                log.info("Remembered delivery %s from %s", d, p.name)

    async def loop(self) -> None:
        self._seed_from_debug()
        self._remember_weeks()
        self._publish()  # show the last known data right away
        minutes = int(self.opts.get("poll_minutes", 180))
        while True:
            await self.refresh()
            self.wake.clear()
            try:
                await asyncio.wait_for(self.wake.wait(), timeout=minutes * 60)
            except asyncio.TimeoutError:
                pass


# ---------- small web page + API (reached through HA ingress) ----------

def make_app(bridge: Bridge) -> web.Application:
    app = web.Application()
    debug_dir = DATA / "debug"

    async def index(request):
        rows = []
        for w in bridge.data.get("weeks", []):
            order = ", ".join(f"{o.get('name')} ×{o.get('qty')}" for o in w.get("order", [])) or "—"
            rows.append(
                f"<tr><td>{html.escape(str(w.get('delivery_label')))}</td>"
                f"<td>{html.escape(str(w.get('cutoff_label')))}</td>"
                f"<td>{html.escape(order)}</td><td>{w.get('total')}</td>"
                f"<td>{len(w.get('menu', []))}</td></tr>"
            )
        body = (
            "<!doctype html><meta name=viewport content='width=device-width'>"
            "<style>body{font-family:system-ui;margin:16px}td,th{padding:4px 8px;border-bottom:1px solid #ddd;text-align:left}</style>"
            f"<h2>Prefare Bridge {VERSION}</h2><p>Status: <b>{html.escape(bridge.status['state'])}</b>"
            f" · last success: {html.escape(str(bridge.status.get('last_success')))}"
            f" · last error: {html.escape(str(bridge.status.get('last_error')))}</p>"
            "<form method=post action='api/refresh'><button>Refresh now</button></form>"
            "<table><tr><th>Delivery</th><th>Cutoff</th><th>Current order</th><th>Total</th><th>Menu items</th></tr>"
            + "".join(rows) + "</table>"
        )
        return web.Response(text=body, content_type="text/html")

    async def state(request):
        return web.json_response({"status": bridge.status, "updated": bridge.updated, "nurturelife": bridge.nl,
                                  "deliveries": bridge.deliveries, **bridge.data})

    async def refresh(request):
        bridge.wake.set()
        if request.headers.get("Accept", "").startswith("application/json"):
            return web.json_response({"queued": True})
        raise web.HTTPSeeOther("../")

    async def order(request):
        try:
            body = await request.json()
        except ValueError:
            raise web.HTTPBadRequest(text="Send JSON")
        body.setdefault("action", "set_order")
        return web.json_response(await bridge.run_command(body))

    async def debug_list(request):
        files = sorted(p.name for p in debug_dir.glob("*")) if debug_dir.exists() else []
        return web.json_response(files)

    async def debug_file(request):
        name = request.match_info["name"]
        p = debug_dir / name
        if "/" in name or not p.is_file():
            raise web.HTTPNotFound()
        return web.Response(text=p.read_text(), content_type="text/plain")

    app.router.add_get("/", index)
    app.router.add_get("/api/state", state)
    app.router.add_post("/api/refresh", refresh)
    app.router.add_post("/api/order", order)
    app.router.add_get("/debug/", debug_list)
    app.router.add_get("/debug/{name}", debug_file)
    return app


async def main() -> None:
    opts = json.loads(OPTIONS.read_text()) if OPTIONS.exists() else {}
    m = await mqtt_settings()
    holder: dict = {}
    pub = Publisher(m["host"], int(m["port"]), m.get("username"), m.get("password"), VERSION,
                    on_command=lambda cmd: holder["bridge"].submit(cmd) if "bridge" in holder else None)
    bridge = Bridge(opts, pub)
    holder["bridge"] = bridge
    asyncio.get_running_loop().create_task(bridge.command_worker())
    asyncio.get_running_loop().create_task(bridge.mail_loop())
    asyncio.get_running_loop().create_task(bridge.rollover_loop())

    runner = web.AppRunner(make_app(bridge))
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", 8099).start()
    log.info("Prefare Bridge %s started", VERSION)
    try:
        await bridge.loop()
    finally:
        pub.close()
        await runner.cleanup()


if __name__ == "__main__":
    asyncio.run(main())
