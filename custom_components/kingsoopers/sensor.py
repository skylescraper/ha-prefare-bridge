"""Sensors: weekly draft status and next King Soopers delivery."""

from __future__ import annotations

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_time_change
from homeassistant.util import dt as dt_util

from .const import CONF_LOCATION_NAME, DOMAIN, SIGNAL_UPDATE
from .manager import GroceryManager


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, add: AddEntitiesCallback) -> None:
    mgr: GroceryManager = entry.runtime_data
    add([DraftSensor(entry, mgr), NextDeliverySensor(entry, mgr)])


class _Base(SensorEntity):
    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, entry: ConfigEntry, mgr: GroceryManager) -> None:
        self._entry = entry
        self._mgr = mgr
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name="King Soopers",
            manufacturer="Kroger",
            model=entry.data.get(CONF_LOCATION_NAME, "King Soopers"),
        )

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(self.hass, f"{SIGNAL_UPDATE}_{self._entry.entry_id}", self._update)
        )
        self.async_on_remove(
            async_track_time_change(self.hass, self._midnight, hour=0, minute=0, second=30)
        )

    @callback
    def _midnight(self, _now) -> None:
        self.async_write_ha_state()

    @callback
    def _update(self) -> None:
        self.async_write_ha_state()


class DraftSensor(_Base):
    _attr_name = "Grocery draft"
    _attr_icon = "mdi:cart-variant"

    def __init__(self, entry, mgr) -> None:
        super().__init__(entry, mgr)
        self._attr_unique_id = f"{entry.entry_id}_draft"

    @property
    def native_value(self) -> str:
        return self._mgr.summary()["status"]

    @property
    def extra_state_attributes(self) -> dict:
        s = self._mgr.summary()
        lp = self._mgr.data.get("last_push") or {}
        return {
            **s,
            "last_push_at": lp.get("at"),
            "last_push_confirmed": lp.get("confirmed"),
        }


class NextDeliverySensor(_Base):
    _attr_name = "Next delivery"
    _attr_icon = "mdi:truck-delivery"
    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(self, entry, mgr) -> None:
        super().__init__(entry, mgr)
        self._attr_unique_id = f"{entry.entry_id}_next_delivery"

    def _order(self) -> dict | None:
        o = self._mgr.data.get("next_delivery")
        if not o or not o.get("delivery_start"):
            return None
        end = dt_util.parse_datetime(o.get("delivery_end") or o["delivery_start"])
        # drop it the day after delivery
        if end and dt_util.as_local(end).date() < dt_util.now().date():
            return None
        return o

    @property
    def native_value(self):
        o = self._order()
        return dt_util.parse_datetime(o["delivery_start"]) if o else None

    @property
    def extra_state_attributes(self) -> dict:
        o = self._order() or {}
        return {
            "delivery_end": o.get("delivery_end"),
            "order_number": o.get("order_number"),
            "total": o.get("total"),
            "item_count": o.get("item_count"),
        }
