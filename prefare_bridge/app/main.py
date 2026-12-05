"""Prefare Bridge: polls Prefare and publishes menus/orders to Home Assistant."""

from __future__ import annotations

import asyncio
import html
import json
import logging
import os
from datetime import datetime
from pathlib import Path

import aiohttp
from aiohttp import web

from mqtt_pub import Publisher
from prefare import TZ, LoginError, OrderError, PrefareClient

VERSION = "0.2.2"
DATA = Path("/data")
OPTIONS = DATA / "options.json"
LAST = DATA / "last.json"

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
            self.pub.publish_data(data)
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
                await self.refresh()  # publish the new order to HA right away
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

    async def loop(self) -> None:
        if self.data:
            self.pub.publish_data(self.data)  # show the last known data right away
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
        return web.json_response({"status": bridge.status, **bridge.data})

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
