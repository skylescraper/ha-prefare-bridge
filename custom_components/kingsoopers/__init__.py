"""King Soopers Groceries: turn a shared shopping list into a King Soopers cart."""

from __future__ import annotations

import logging
from pathlib import Path

import voluptuous as vol

from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import Platform
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
)
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady, HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_entry_oauth2_flow, config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .api import KrogerApi, KrogerApiError
from .const import (
    CONF_BUDGET,
    CONF_LOCATION_ID,
    CONF_TODO_ENTITY,
    DEFAULT_BUDGET,
    DOMAIN,
)
from .manager import GroceryManager

_LOGGER = logging.getLogger(__name__)
PLATFORMS = [Platform.SENSOR]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


CARD_URL = "/kingsoopers_static"


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    _register_services(hass)
    # Serve the review card from this integration (dashboard resource:
    # /kingsoopers_static/kingsoopers-review-card.js).
    await hass.http.async_register_static_paths(
        [StaticPathConfig(CARD_URL, str(Path(__file__).parent / "www"), False)]
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    try:
        implementation = await config_entry_oauth2_flow.async_get_config_entry_implementation(hass, entry)
    except ValueError as err:
        raise ConfigEntryNotReady("Application credentials missing") from err
    session = config_entry_oauth2_flow.OAuth2Session(hass, entry, implementation)
    try:
        await session.async_ensure_token_valid()
    except Exception as err:  # noqa: BLE001
        status = getattr(err, "status", None)
        if status in (400, 401):
            raise ConfigEntryAuthFailed("King Soopers sign-in expired") from err
        raise ConfigEntryNotReady(f"Couldn't refresh King Soopers token: {err}") from err

    opts = {**entry.data, **entry.options}
    mgr = GroceryManager(
        hass,
        entry.entry_id,
        KrogerApi(session),
        opts[CONF_LOCATION_ID],
        opts.get(CONF_TODO_ENTITY, ""),
        float(opts.get(CONF_BUDGET, DEFAULT_BUDGET)),
    )
    await mgr.async_load()
    # Remember the options this entry was loaded with. The OAuth session
    # writes each refreshed token into entry.data, which also fires the
    # update listener; only a real options change should reload the entry.
    mgr.loaded_options = dict(entry.options)
    entry.runtime_data = mgr
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_reload))
    return True


async def _reload(hass: HomeAssistant, entry: ConfigEntry) -> None:
    mgr = getattr(entry, "runtime_data", None)
    if mgr is not None and dict(entry.options) == getattr(mgr, "loaded_options", None):
        # Token refresh (entry.data changed): reloading here would swap in a
        # fresh manager mid-call and throw away whatever that call saves.
        return
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


def _mgr(hass: HomeAssistant) -> GroceryManager:
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.state is ConfigEntryState.LOADED:
            return entry.runtime_data
    raise ServiceValidationError("King Soopers isn't set up or isn't loaded")


def _wrap(func):
    async def handler(call: ServiceCall) -> ServiceResponse:
        mgr = _mgr(call.hass)
        try:
            result = await func(mgr, call.data)
        except KrogerApiError as err:
            raise HomeAssistantError(f"King Soopers API: {err}") from err
        if isinstance(result, list):
            return {"results": result}
        return result
    return handler


def _register_services(hass: HomeAssistant) -> None:
    if hass.services.has_service(DOMAIN, "build_draft"):
        return

    async def build(m, d):
        return await m.build_draft()

    async def get_draft(m, d):
        return m.full_view()

    async def choose(m, d):
        return {"item": await m.choose(
            d["uid"], d.get("product_id"), d.get("quantity"),
            d.get("remember", True), d.get("skip", False), d.get("search_term"),
        )}

    async def search(m, d):
        return await m.search(d["term"])

    async def push(m, d):
        return await m.push_cart(d.get("confirm_over_budget", False))

    async def record(m, d):
        return await m.record_order(
            d.get("order_number"), d.get("delivery_start"), d.get("delivery_end"),
            d.get("total"), d.get("item_count"), d.get("received"),
        )

    async def import_hist(m, d):
        return await m.import_history(d["items"])

    async def forget(m, d):
        return await m.forget(d["phrase"])

    async def memory(m, d):
        return m.memory_view()

    reg = [
        ("build_draft", build, {}, SupportsResponse.OPTIONAL),
        ("get_draft", get_draft, {}, SupportsResponse.ONLY),
        ("choose", choose, {
            vol.Required("uid"): cv.string,
            vol.Optional("product_id"): cv.string,
            vol.Optional("quantity"): vol.All(vol.Coerce(int), vol.Range(min=1, max=24)),
            vol.Optional("remember", default=True): cv.boolean,
            vol.Optional("skip", default=False): cv.boolean,
            vol.Optional("search_term"): cv.string,
        }, SupportsResponse.OPTIONAL),
        ("search", search, {vol.Required("term"): cv.string}, SupportsResponse.ONLY),
        ("push_cart", push, {vol.Optional("confirm_over_budget", default=False): cv.boolean}, SupportsResponse.OPTIONAL),
        ("record_order", record, {
            vol.Optional("order_number"): cv.string,
            vol.Optional("delivery_start"): cv.datetime,
            vol.Optional("delivery_end"): cv.datetime,
            vol.Optional("total"): vol.Coerce(float),
            vol.Optional("item_count"): vol.Coerce(int),
            vol.Optional("received"): cv.datetime,
            vol.Optional("subject"): cv.string,
        }, SupportsResponse.OPTIONAL),
        ("import_history", import_hist, {vol.Required("items"): [dict]}, SupportsResponse.OPTIONAL),
        ("forget", forget, {vol.Required("phrase"): cv.string}, SupportsResponse.OPTIONAL),
        ("get_memory", memory, {}, SupportsResponse.ONLY),
    ]
    for name, func, schema, resp in reg:
        hass.services.async_register(DOMAIN, name, _wrap(func), schema=vol.Schema(schema), supports_response=resp)
