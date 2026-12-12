"""Application credentials for the Kroger (King Soopers) API.

Kroger's token endpoint wants the client id/secret as HTTP Basic auth,
so the token request is overridden.
"""

from __future__ import annotations

import logging
from typing import Any, cast

import aiohttp

from homeassistant.components.application_credentials import (
    AuthImplementation,
    AuthorizationServer,
    ClientCredential,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import OAUTH2_AUTHORIZE, OAUTH2_TOKEN, SCOPES

_LOGGER = logging.getLogger(__name__)


class KrogerAuthImplementation(AuthImplementation):
    """OAuth2 implementation using Basic auth on the token endpoint."""

    @property
    def extra_authorize_data(self) -> dict[str, Any]:
        return {"scope": SCOPES}

    async def _token_request(self, data: dict) -> dict:
        session = async_get_clientsession(self.hass)
        resp = await session.post(
            self.token_url,
            data=data,
            auth=aiohttp.BasicAuth(self.client_id.strip(), self.client_secret.strip()),
            headers={"Accept": "application/json"},
        )
        if resp.status >= 400:
            # Kroger's error body names the reason (e.g. invalid_client); it never contains the secret.
            body = (await resp.text())[:300]
            _LOGGER.error(
                "Kroger token request failed: HTTP %s %s (grant %s, client id ...%s)",
                resp.status, body, data.get("grant_type"), self.client_id.strip()[-4:],
            )
        resp.raise_for_status()
        return cast(dict, await resp.json())


async def async_get_auth_implementation(
    hass: HomeAssistant, auth_domain: str, credential: ClientCredential
) -> KrogerAuthImplementation:
    return KrogerAuthImplementation(
        hass,
        auth_domain,
        credential,
        AuthorizationServer(authorize_url=OAUTH2_AUTHORIZE, token_url=OAUTH2_TOKEN),
    )


async def async_get_description_placeholders(hass: HomeAssistant) -> dict[str, str]:
    return {
        "developer_url": "https://developer.kroger.com",
        "redirect_url": "https://my.home-assistant.io/redirect/oauth",
    }
