"""Publishes Prefare data to Home Assistant through MQTT discovery."""

from __future__ import annotations

import json
import logging

import paho.mqtt.client as mqtt

log = logging.getLogger("mqtt")

PREFIX = "homeassistant"
BASE = "prefare"
SLOTS = 4  # Prefare keeps about four delivery weeks open at a time.


class Publisher:
    def __init__(self, host: str, port: int, username: str | None, password: str | None, version: str,
                 on_command=None):
        self.version = version
        self.on_command = on_command  # called (from the MQTT thread) with the decoded JSON
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="prefare_bridge")
        if username:
            self.client.username_pw_set(username, password)
        self.client.will_set(f"{BASE}/availability", "offline", retain=True)
        self.client.on_connect = self._on_connect
        self.client.on_message = self._on_message
        self.client.connect_async(host, port, keepalive=60)
        self.client.loop_start()

    def _on_connect(self, client, userdata, flags, reason_code, properties):
        log.info("MQTT connected (%s)", reason_code)
        self._announce()
        client.subscribe(f"{BASE}/command")
        client.publish(f"{BASE}/availability", "online", retain=True)

    def _on_message(self, client, userdata, msg):
        try:
            payload = json.loads(msg.payload or b"{}")
        except ValueError:
            log.warning("Ignoring command that isn't JSON: %r", msg.payload[:200])
            return
        if self.on_command and isinstance(payload, dict):
            self.on_command(payload)

    def publish_result(self, result: dict) -> None:
        """Outcome of a command, for automations (not retained)."""
        self._pub(f"{BASE}/command/result", result, retain=False)

    def _pub(self, topic: str, payload, retain: bool = True) -> None:
        if not isinstance(payload, str):
            payload = json.dumps(payload, default=str)
        self.client.publish(topic, payload, retain=retain)

    @property
    def device(self) -> dict:
        return {
            "identifiers": ["prefare_bridge"],
            "name": "Prefare",
            "manufacturer": "Prefare (via bridge)",
            "model": "Prefare Bridge",
            "sw_version": self.version,
        }

    def _sensor(self, key: str, name: str, **extra) -> None:
        cfg = {
            "name": name,
            "unique_id": f"prefare_{key}",
            "state_topic": f"{BASE}/{key}/state",
            "json_attributes_topic": f"{BASE}/{key}/attributes",
            "availability_topic": f"{BASE}/availability",
            "device": self.device,
            **extra,
        }
        self._pub(f"{PREFIX}/sensor/prefare_{key}/config", cfg)

    def _announce(self) -> None:
        self._sensor("status", "Status", icon="mdi:food-variant", entity_category="diagnostic")
        self._sensor("last_update", "Last update", device_class="timestamp", entity_category="diagnostic")
        self._sensor("next_cutoff", "Next cutoff", device_class="timestamp", icon="mdi:clock-alert-outline")
        self._sensor("last_email", "Last Prefare email", icon="mdi:email-outline")
        for n in range(1, SLOTS + 1):
            self._sensor(f"week_{n}", f"Week {n}", device_class="date", icon="mdi:truck-delivery-outline")
        self._sensor("next_delivery", "Next delivery", device_class="date", icon="mdi:truck-delivery",
                     default_entity_id="sensor.prefare_next_delivery")
        # NurtureLife, read from the same inbox; its own device so it doesn't look like Prefare.
        self._pub(f"{PREFIX}/sensor/nurturelife_next_delivery/config", {
            "name": "Next delivery",
            "unique_id": "nurturelife_next_delivery",
            "default_entity_id": "sensor.nurturelife_next_delivery",
            "state_topic": "nurturelife/next_delivery/state",
            "json_attributes_topic": "nurturelife/next_delivery/attributes",
            "availability_topic": f"{BASE}/availability",
            "device_class": "date",
            "icon": "mdi:package-variant-closed",
            "device": {"identifiers": ["nurturelife_via_prefare_bridge"], "name": "NurtureLife",
                       "manufacturer": "NurtureLife (via Prefare Bridge)", "model": "Email reader",
                       "sw_version": self.version},
        })

    # ---------- state ----------

    def publish_status(self, state: str, attrs: dict) -> None:
        self._pub(f"{BASE}/status/state", state)
        self._pub(f"{BASE}/status/attributes", attrs)

    def publish_data(self, data: dict) -> None:
        weeks = data.get("weeks", [])
        self._pub(f"{BASE}/last_update/state", data.get("fetched_at"))
        self._pub(f"{BASE}/last_update/attributes", {})

        upcoming = [w for w in weeks if w.get("open") and w.get("cutoff")]
        nxt = min(upcoming, key=lambda w: w["cutoff"]) if upcoming else None
        self._pub(f"{BASE}/next_cutoff/state", nxt["cutoff"] if nxt else "None")
        self._pub(f"{BASE}/next_cutoff/attributes", {
            "menu_id": nxt and nxt["menu_id"],
            "delivery_date": nxt and nxt["delivery_date"],
            "meal_count": nxt and nxt["meal_count"],
            "url": nxt and nxt["url"],
        })

        for n in range(1, SLOTS + 1):
            w = weeks[n - 1] if n <= len(weeks) else None
            self._pub(f"{BASE}/week_{n}/state", (w and w.get("delivery_date")) or "None")
            if not w:
                self._pub(f"{BASE}/week_{n}/attributes", {"menu_id": None})
                continue
            attrs = {k: v for k, v in w.items() if k not in ("menu", "warnings")}
            # Keep attributes small: the full menu is slimmed to what a picker needs.
            attrs["menu"] = [
                {k: i.get(k) for k in ("name", "section", "price", "unit", "servings_label",
                                       "tags", "in_order", "qty", "favorite", "image")}
                for i in w.get("menu", [])
            ]
            self._pub(f"{BASE}/week_{n}/attributes", attrs)

    def publish_next_delivery(self, w: dict | None) -> None:
        """Soonest delivery still to come, including a week whose menu has already closed."""
        self._pub(f"{BASE}/next_delivery/state", (w and w.get("delivery_date")) or "None")
        self._pub(f"{BASE}/next_delivery/attributes", w or {"menu_id": None})

    def publish_email(self, e: dict) -> None:
        self._pub(f"{BASE}/last_email/state", (e.get("subject") or "")[:250] or "None")
        self._pub(f"{BASE}/last_email/attributes",
                  {k: e.get(k) for k in ("received", "kind", "problem", "delivery_label", "excerpt")})

    def publish_problem(self, e: dict) -> None:
        """A Prefare email that sounds like a delay or problem (not retained)."""
        self._pub(f"{BASE}/email/problem",
                  {k: e.get(k) for k in ("subject", "received", "excerpt", "matched")}, retain=False)

    def publish_nurturelife(self, info: dict) -> None:
        self._pub("nurturelife/next_delivery/state", info.get("delivery_date") or "None")
        self._pub("nurturelife/next_delivery/attributes",
                  {k: info.get(k) for k in ("edit_by", "subject", "received")})

    def publish_kingsoopers_order(self, o: dict) -> None:
        """A King Soopers order confirmation (retained; HA ignores repeats by order number)."""
        self._pub("kingsoopers/order", o, retain=True)

    def close(self) -> None:
        self._pub(f"{BASE}/availability", "offline")
        self.client.loop_stop()
        self.client.disconnect()
