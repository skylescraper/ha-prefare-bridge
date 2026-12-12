"""Config flow: King Soopers sign-in (OAuth2), then pick the store and list."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers import config_entry_oauth2_flow, selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import (
    API_BASE,
    CONF_BUDGET,
    CONF_LOCATION_ID,
    CONF_LOCATION_NAME,
    CONF_TODO_ENTITY,
    CONF_ZIP,
    DEFAULT_BUDGET,
    DEFAULT_ZIP,
    DOMAIN,
    SCOPES,
)

_LOGGER = logging.getLogger(__name__)


class OAuth2FlowHandler(config_entry_oauth2_flow.AbstractOAuth2FlowHandler, domain=DOMAIN):
    """Sign in to King Soopers, then choose the store."""

    DOMAIN = DOMAIN
    VERSION = 1

    def __init__(self) -> None:
        super().__init__()
        self._oauth_data: dict[str, Any] = {}
        self._stores: list[dict] = []

    @property
    def logger(self) -> logging.Logger:
        return _LOGGER

    @property
    def extra_authorize_data(self) -> dict[str, Any]:
        return {"scope": SCOPES}

    async def _get(self, path: str, params: dict | None = None) -> dict:
        session = async_get_clientsession(self.hass)
        token = self._oauth_data["token"]["access_token"]
        resp = await session.get(
            f"{API_BASE}{path}", params=params,
            headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
        )
        resp.raise_for_status()
        return await resp.json(content_type=None)

    async def async_oauth_create_entry(self, data: dict[str, Any]) -> ConfigFlowResult:
        self._oauth_data = data
        try:
            prof = await self._get("/identity/profile")
            await self.async_set_unique_id(str(prof["data"]["id"]))
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Couldn't read King Soopers profile: %s", err)
            await self.async_set_unique_id("kingsoopers")
        if self.source == "reauth":
            entry = self._get_reauth_entry()
            return self.async_update_reload_and_abort(entry, data={**entry.data, **data})
        self._abort_if_unique_id_configured()
        return await self.async_step_zip()

    async def async_step_zip(self, user_input: dict | None = None) -> ConfigFlowResult:
        errors = {}
        if user_input is not None:
            try:
                res = await self._get(
                    "/locations",
                    {"filter.zipCode.near": user_input[CONF_ZIP], "filter.limit": "10"},
                )
                self._stores = [
                    {
                        "id": loc["locationId"],
                        "label": f"{loc.get('name', '')} - {loc.get('address', {}).get('addressLine1', '')}",
                        "address": loc.get("address", {}).get("addressLine1", ""),
                    }
                    for loc in res.get("data", [])
                ]
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Store lookup failed: %s", err)
                errors["base"] = "cannot_connect"
            if self._stores:
                return await self.async_step_store()
            errors.setdefault("base", "no_stores")
        return self.async_show_form(
            step_id="zip",
            data_schema=vol.Schema({vol.Required(CONF_ZIP, default=DEFAULT_ZIP): str}),
            errors=errors,
        )

    async def async_step_store(self, user_input: dict | None = None) -> ConfigFlowResult:
        if user_input is not None:
            store = next(s for s in self._stores if s["id"] == user_input[CONF_LOCATION_ID])
            return self.async_create_entry(
                title=f"King Soopers - {store['address']}",
                data={
                    **self._oauth_data,
                    CONF_LOCATION_ID: store["id"],
                    CONF_LOCATION_NAME: store["label"],
                },
                options={
                    CONF_TODO_ENTITY: user_input[CONF_TODO_ENTITY],
                    CONF_BUDGET: user_input[CONF_BUDGET],
                },
            )
        default = next((s["id"] for s in self._stores if "10406" in s["address"]), self._stores[0]["id"])
        return self.async_show_form(
            step_id="store",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_LOCATION_ID, default=default): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=[{"value": s["id"], "label": s["label"]} for s in self._stores],
                            mode=selector.SelectSelectorMode.LIST,
                        )
                    ),
                    vol.Required(CONF_TODO_ENTITY): selector.EntitySelector(
                        selector.EntitySelectorConfig(domain="todo")
                    ),
                    vol.Required(CONF_BUDGET, default=DEFAULT_BUDGET): selector.NumberSelector(
                        selector.NumberSelectorConfig(min=20, max=1000, step=5, unit_of_measurement="$", mode=selector.NumberSelectorMode.BOX)
                    ),
                }
            ),
        )

    async def async_step_reauth(self, entry_data: dict[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict | None = None) -> ConfigFlowResult:
        if user_input is None:
            return self.async_show_form(step_id="reauth_confirm")
        return await self.async_step_user()

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return KSOptionsFlow()


class KSOptionsFlow(OptionsFlow):
    """Change the list or budget later."""

    async def async_step_init(self, user_input: dict | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        o = self.config_entry.options
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_TODO_ENTITY, default=o.get(CONF_TODO_ENTITY)): selector.EntitySelector(
                        selector.EntitySelectorConfig(domain="todo")
                    ),
                    vol.Required(CONF_BUDGET, default=o.get(CONF_BUDGET, DEFAULT_BUDGET)): selector.NumberSelector(
                        selector.NumberSelectorConfig(min=20, max=1000, step=5, unit_of_measurement="$", mode=selector.NumberSelectorMode.BOX)
                    ),
                }
            ),
        )
