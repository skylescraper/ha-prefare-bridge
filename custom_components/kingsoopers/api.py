"""Thin async client for the Kroger public API (King Soopers)."""

from __future__ import annotations

import logging
from typing import Any

from aiohttp import ClientResponseError

from homeassistant.helpers import config_entry_oauth2_flow

from .const import (
    ALCOHOL_CATEGORY_WORDS,
    ALCOHOL_DESCRIPTION_WORDS,
    API_BASE,
    NOT_ALCOHOL_HINTS,
)

_LOGGER = logging.getLogger(__name__)


class KrogerApiError(Exception):
    """Raised when the Kroger API returns an error."""


class KrogerApi:
    """Calls the Kroger API with the signed-in shopper's token."""

    def __init__(self, session: config_entry_oauth2_flow.OAuth2Session) -> None:
        self._session = session

    async def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        await self._session.async_ensure_token_valid()
        headers = kwargs.pop("headers", {})
        headers.setdefault("Accept", "application/json")
        resp = await self._session.async_request(
            method, f"{API_BASE}{path}", headers=headers, **kwargs
        )
        if resp.status == 204:
            return None
        text = await resp.text()
        if resp.status >= 400:
            raise KrogerApiError(f"{method} {path} -> HTTP {resp.status}: {text[:300]}")
        if not text:
            return None
        try:
            return await resp.json(content_type=None)
        except ValueError as err:  # pragma: no cover
            raise KrogerApiError(f"Bad JSON from {path}") from err

    async def profile_id(self) -> str:
        data = await self._request("GET", "/identity/profile")
        return str(data["data"]["id"])

    async def locations(self, zip_code: str, limit: int = 10) -> list[dict]:
        data = await self._request(
            "GET",
            "/locations",
            params={"filter.zipCode.near": zip_code, "filter.limit": str(limit)},
        )
        out = []
        for loc in data.get("data", []):
            addr = loc.get("address", {})
            out.append(
                {
                    "location_id": loc.get("locationId"),
                    "chain": loc.get("chain"),
                    "name": loc.get("name"),
                    "address": addr.get("addressLine1", ""),
                    "city": addr.get("city", ""),
                    "zip": addr.get("zipCode", ""),
                }
            )
        return out

    async def search(self, term: str, location_id: str, limit: int = 12) -> list[dict]:
        term = " ".join(term.split()[:8]).strip()
        if len(term) < 3:
            term = f"{term} food" if term else "groceries"
        data = await self._request(
            "GET",
            "/products",
            params={
                "filter.term": term,
                "filter.locationId": location_id,
                "filter.limit": str(min(limit, 50)),
            },
        )
        return [p for p in (slim_product(x) for x in data.get("data", [])) if p]

    async def product(self, product_id: str, location_id: str) -> dict | None:
        try:
            data = await self._request(
                "GET",
                f"/products/{product_id}",
                params={"filter.locationId": location_id},
            )
        except KrogerApiError as err:
            if "HTTP 404" in str(err):
                return None
            raise
        return slim_product(data.get("data", {}))

    async def add_to_cart(self, items: list[dict]) -> None:
        """items: [{upc, quantity}] - added for delivery."""
        body = {
            "items": [
                {"upc": i["upc"], "quantity": int(i["quantity"]), "modality": "DELIVERY"}
                for i in items
            ]
        }
        await self._request("PUT", "/cart/add", json=body)


def is_alcohol(categories: list[str], description: str) -> bool:
    cats = " | ".join(categories).lower()
    desc = f" {description.lower()} "
    if any(h in desc for h in NOT_ALCOHOL_HINTS):
        return False
    if any(w in cats for w in ALCOHOL_CATEGORY_WORDS):
        return True
    return any(w in desc for w in ALCOHOL_DESCRIPTION_WORDS)


def slim_product(p: dict) -> dict | None:
    """Reduce a Kroger product record to what we use."""
    if not p or not p.get("productId"):
        return None
    item = (p.get("items") or [{}])[0]
    price = item.get("price") or {}
    regular = price.get("regular") or 0
    promo = price.get("promo") or 0
    current = promo if promo and promo > 0 else regular
    fulfillment = item.get("fulfillment") or {}
    stock = (item.get("inventory") or {}).get("stockLevel")
    image = None
    for img in p.get("images") or []:
        if img.get("featured") or img.get("perspective") == "front":
            for size in img.get("sizes") or []:
                if size.get("size") in ("medium", "small", "thumbnail"):
                    image = size.get("url")
                    break
            if image:
                break
    categories = p.get("categories") or []
    description = p.get("description") or ""
    return {
        "product_id": p["productId"],
        "upc": p.get("upc") or p["productId"],
        "description": description,
        "brand": p.get("brand") or "",
        "size": item.get("size") or "",
        "price": round(float(current), 2) if current else None,
        "regular_price": round(float(regular), 2) if regular else None,
        "on_sale": bool(promo and regular and promo < regular),
        "delivery": bool(fulfillment.get("delivery", True)),
        "stock": stock,  # HIGH / LOW / TEMPORARILY_OUT_OF_STOCK / None
        "available": bool(fulfillment.get("delivery", True))
        and stock != "TEMPORARILY_OUT_OF_STOCK",
        "image": image,
        "categories": categories,
        "alcohol": is_alcohol(categories, description),
    }
