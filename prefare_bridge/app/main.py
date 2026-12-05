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
from prefare import TZ, LoginError, PrefareClient

VERSION = "0.1.0"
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
    app.router.add_get("/debug/", debug_list)
    app.router.add_get("/debug/{name}", debug_file)
    return app


async def main() -> None:
    opts = json.loads(OPTIONS.read_text()) if OPTIONS.exists() else {}
    m = await mqtt_settings()
    pub = Publisher(m["host"], int(m["port"]), m.get("username"), m.get("password"), VERSION)
    bridge = Bridge(opts, pub)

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
