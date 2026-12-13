"""Grocery list -> King Soopers cart logic, and the memory of what phrases mean."""

from __future__ import annotations

from datetime import datetime
import logging
import re
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .api import KrogerApi, KrogerApiError
from .const import (
    ADDABLE,
    DOMAIN,
    EVENT_CART_PUSHED,
    EVENT_DRAFT_BUILT,
    EVENT_ORDER_RECORDED,
    SIGNAL_UPDATE,
    ST_BLOCKED,
    ST_GUESS,
    ST_NOT_FOUND,
    ST_OK,
    ST_QUESTION,
    ST_REMOVED,
    ST_SKIP,
    STORAGE_VERSION,
)

_LOGGER = logging.getLogger(__name__)

SALE_DIFF = 0.15  # another brand this much cheaper (same size) -> ask
MAX_CHOICES = 5

_QTY_PATTERNS = (
    re.compile(r"^\s*(\d{1,2})\s*[x\u00d7]?\s+(.+)$", re.I),  # "2 milk", "2x milk"
    re.compile(r"^(.+?)\s*[x\u00d7]\s*(\d{1,2})\s*$", re.I),  # "milk x2"
    re.compile(r"^(.+?)\s*\((\d{1,2})\)\s*$"),  # "milk (2)"
)
_WORD = re.compile(r"[a-z0-9]+")
_STOP = {"the", "a", "an", "of", "and", "for", "with", "oz", "ct", "lb", "fl", "pk", "pack"}
# Words people put on a list that don't describe the product itself ("good cheese").
_FILLER = {"good", "nice", "best", "usual", "regular", "normal", "some", "more", "big", "small",
           "fresh", "kid", "kids", "cheap", "favorite", "our", "my", "new", "another", "extra"}


def split_quantity(text: str) -> tuple[str, int]:
    t = text.strip()
    m = _QTY_PATTERNS[0].match(t)
    if m:
        return m.group(2).strip(), int(m.group(1))
    for pat in _QTY_PATTERNS[1:]:
        m = pat.match(t)
        if m:
            return m.group(1).strip(), int(m.group(2))
    return t, 1


def phrase_key(text: str) -> str:
    return " ".join(_WORD.findall(text.lower()))


def tokens(text: str) -> set[str]:
    out = set()
    for w in _WORD.findall(text.lower()):
        if w in _STOP or w.isdigit():
            continue
        out.add(w[:-1] if len(w) > 3 and w.endswith("s") else w)
    return out


def overlap(a: str, b: str) -> float:
    ta, tb = tokens(a) - _FILLER, tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta)


def unit_price(p: dict) -> float | None:
    return p.get("price")


def choice_view(p: dict, source: str) -> dict:
    return {
        "product_id": p["product_id"],
        "upc": p["upc"],
        "description": p["description"],
        "brand": p["brand"],
        "size": p["size"],
        "price": p["price"],
        "regular_price": p.get("regular_price"),
        "on_sale": p.get("on_sale", False),
        "available": p.get("available", True),
        "image": p.get("image"),
        "source": source,  # usual / history / search
    }


class GroceryManager:
    """Holds memory + the weekly draft for one King Soopers account."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry_id: str,
        api: KrogerApi,
        location_id: str,
        todo_entity: str,
        budget: float,
    ) -> None:
        self.hass = hass
        self.entry_id = entry_id
        self.api = api
        self.location_id = location_id
        self.todo_entity = todo_entity
        self.budget = budget
        self._store: Store = Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry_id}")
        self.data: dict[str, Any] = {}

    # ---------- storage ----------
    async def async_load(self) -> None:
        self.data = await self._store.async_load() or {}
        self.data.setdefault("aliases", {})  # phrase key -> remembered product
        self.data.setdefault("history", {})  # product_id -> purchase stats
        self.data.setdefault("draft", None)
        self.data.setdefault("last_push", None)
        self.data.setdefault("orders", [])
        self.data.setdefault("next_delivery", None)

    async def _save(self) -> None:
        await self._store.async_save(self.data)
        async_dispatcher_send(self.hass, f"{SIGNAL_UPDATE}_{self.entry_id}")

    # ---------- list ----------
    async def _open_items(self) -> list[dict]:
        if not self.hass.states.get(self.todo_entity):
            raise HomeAssistantError(f"To-do list {self.todo_entity} not found")
        resp = await self.hass.services.async_call(
            "todo",
            "get_items",
            {"entity_id": self.todo_entity, "status": ["needs_action"]},
            blocking=True,
            return_response=True,
        )
        return (resp or {}).get(self.todo_entity, {}).get("items", [])

    # ---------- matching ----------
    def _history_candidates(self, phrase: str) -> list[tuple[float, dict]]:
        scored = []
        for pid, h in self.data["history"].items():
            s = overlap(phrase, h.get("description", ""))
            for said in h.get("phrases", []):
                if phrase_key(said) == phrase_key(phrase):
                    s = max(s, 1.5)
            if s >= 1.0:  # every (non-filler) word of the list item is in the product name
                scored.append((s + min(h.get("count", 1), 10) * 0.05, {"product_id": pid, **h}))
        scored.sort(key=lambda x: -x[0])
        return scored

    async def _resolve_history(self, h: dict) -> dict | None:
        pid = h.get("product_id")
        if pid and not str(pid).startswith("name:"):
            p = await self.api.product(pid, self.location_id)
            if p:
                return p
        # Unknown or mistyped UPC: fall back to the product name.
        results = await self.api.search(h.get("description", ""), self.location_id, 3)
        return results[0] if results else None

    async def _match(self, text: str) -> dict:
        phrase, qty = split_quantity(text)
        key = phrase_key(phrase)
        item: dict[str, Any] = {
            "text": text,
            "phrase": phrase,
            "key": key,
            "quantity": qty,
            "status": ST_NOT_FOUND,
            "product": None,
            "choices": [],
            "reason": "",
            "answered": False,
        }
        alias = self.data["aliases"].get(key)

        if alias and alias.get("skip"):
            item["status"] = ST_SKIP
            item["reason"] = "Not bought at King Soopers (remembered)"
            return item

        if alias:
            item["quantity"] = qty * int(alias.get("quantity", 1))
            usual = await self.api.product(alias["product_id"], self.location_id)
            if usual and usual.get("alcohol"):
                item["status"] = ST_BLOCKED
                item["reason"] = "Alcohol is never added"
                return item
            if usual and usual["available"]:
                item["product"] = choice_view(usual, "usual")
                item["status"] = ST_OK
                # sale check: same size, other brand, clearly cheaper -> ask
                others = await self.api.search(alias.get("search_term") or phrase, self.location_id, 15)
                cheaper = [
                    o for o in others
                    if o["product_id"] != usual["product_id"]
                    and o["available"] and not o["alcohol"] and o["on_sale"]
                    and o["size"] and o["size"] == usual["size"]
                    and o["price"] and usual["price"]
                    and o["price"] <= usual["price"] * (1 - SALE_DIFF)
                ]
                if cheaper:
                    best = min(cheaper, key=lambda o: o["price"])
                    item["status"] = ST_QUESTION
                    item["reason"] = (
                        f"{best['brand'] or best['description']} is on sale for ${best['price']:.2f} "
                        f"(usual ${usual['price']:.2f})"
                    )
                    item["choices"] = [choice_view(usual, "usual"), choice_view(best, "search")]
                return item
            # usual not available -> ask with substitutes, best guess first
            subs = await self.api.search(alias.get("search_term") or alias.get("description") or phrase, self.location_id, 15)
            subs = [s for s in subs if s["available"] and not s["alcohol"] and s["product_id"] != alias["product_id"]]
            same_brand = [s for s in subs if alias.get("brand") and s["brand"] == alias.get("brand")]
            ordered = same_brand + [s for s in subs if s not in same_brand]
            item["reason"] = f"Usual ({alias.get('description', 'item')}) isn't available for delivery"
            if ordered:
                item["status"] = ST_QUESTION
                item["choices"] = [choice_view(s, "search") for s in ordered[:MAX_CHOICES]]
                item["product"] = item["choices"][0]
            return item

        # unknown phrase: history first, then search
        choices: list[dict] = []
        seen: set[str] = set()
        for _, h in self._history_candidates(phrase)[:3]:
            try:
                p = await self._resolve_history(h)
            except KrogerApiError:
                p = None
            if p and p["available"] and not p["alcohol"] and p["product_id"] not in seen:
                seen.add(p["product_id"])
                choices.append(choice_view(p, "history"))
        results = await self.api.search(phrase, self.location_id, 12)
        if results and all(r["alcohol"] for r in results[:3]):
            item["status"] = ST_BLOCKED
            item["reason"] = "Looks like alcohol - never added"
            return item
        # Closest wording first (Kroger's own order otherwise); stable sort keeps ties in its order.
        results.sort(key=lambda r: -overlap(phrase, r["description"]))
        close = bool(results) and overlap(phrase, results[0]["description"]) >= 1.0
        for r in results:
            if len(choices) >= MAX_CHOICES:
                break
            if r["available"] and not r["alcohol"] and r["product_id"] not in seen:
                seen.add(r["product_id"])
                choices.append(choice_view(r, "search"))
        item["choices"] = choices
        if choices and choices[0]["source"] == "search" and not close:
            # No product names every word on the list item: don't add it unasked.
            item["reason"] = "No close match at King Soopers - pick one, or mark it Not from King Soopers"
            return item
        if choices:
            item["status"] = ST_GUESS
            item["product"] = choices[0]
            item["reason"] = (
                "Best guess from what you've bought before"
                if choices[0]["source"] == "history"
                else "Best guess from a King Soopers search - first time seeing this"
            )
        else:
            item["reason"] = "Nothing found at your store"
        return item

    # ---------- services ----------
    async def build_draft(self) -> dict:
        items = await self._open_items()
        draft_items = []
        for it in items:
            try:
                d = await self._match(it.get("summary", ""))
            except KrogerApiError as err:
                _LOGGER.warning("Matching %s failed: %s", it.get("summary"), err)
                d = {
                    "text": it.get("summary", ""), "phrase": it.get("summary", ""),
                    "key": phrase_key(it.get("summary", "")), "quantity": 1,
                    "status": ST_NOT_FOUND, "product": None, "choices": [],
                    "reason": "King Soopers search failed", "answered": False,
                }
            d["uid"] = it.get("uid")
            draft_items.append(d)
        self.data["draft"] = {
            "built_at": dt_util.utcnow().isoformat(),
            "status": "draft",
            "items": draft_items,
        }
        await self._save()
        summary = self.summary()
        self.hass.bus.async_fire(EVENT_DRAFT_BUILT, summary)
        return {"summary": summary, "draft": self.data["draft"]}

    def _draft(self) -> dict:
        d = self.data.get("draft")
        if not d:
            raise ServiceValidationError("No grocery draft yet - build one first")
        return d

    def _item(self, uid: str) -> dict:
        for it in self._draft()["items"]:
            if it.get("uid") == uid:
                return it
        raise ServiceValidationError(f"No draft item with uid {uid}")

    async def choose(
        self, uid: str, product_id: str | None, quantity: int | None,
        remember: bool, skip: bool, search_term: str | None,
    ) -> dict:
        it = self._item(uid)
        if skip:
            it.update(status=ST_SKIP, product=None, answered=True, reason="Skipped by you")
            if remember:
                self.data["aliases"][it["key"]] = {
                    "skip": True, "phrase": it["phrase"], "set_at": dt_util.utcnow().isoformat(),
                }
            await self._save()
            return it
        if product_id:
            p = next((c for c in it.get("choices", []) if c["product_id"] == product_id), None)
            if p is None:
                full = await self.api.product(product_id, self.location_id)
                if not full:
                    raise ServiceValidationError("That product isn't sold at your store")
                p = choice_view(full, "search")
            if p.get("alcohol"):
                raise ServiceValidationError("Alcohol is never added")
            it["product"] = p
        if not it.get("product"):
            raise ServiceValidationError("Pick a product first")
        if quantity is not None:
            if quantity <= 0:
                raise ServiceValidationError("Quantity must be at least 1")
            it["quantity"] = int(quantity)
        if product_id or remember:
            it.update(status=ST_OK, answered=True, reason="Confirmed by you")
        if remember:
            p = it["product"]
            _, listed_qty = split_quantity(it["text"])
            self.data["aliases"][it["key"]] = {
                "product_id": p["product_id"],
                "upc": p["upc"],
                "description": p["description"],
                "brand": p["brand"],
                "size": p["size"],
                "quantity": max(1, it["quantity"] // max(1, listed_qty)),
                "phrase": it["phrase"],
                "search_term": search_term or it["phrase"],
                "set_at": dt_util.utcnow().isoformat(),
            }
        await self._save()
        return it

    async def search(self, term: str) -> list[dict]:
        res = await self.api.search(term, self.location_id, 20)
        return [choice_view(r, "search") for r in res if not r["alcohol"]]

    def _addable(self) -> list[dict]:
        return [
            it for it in self._draft()["items"]
            if it["status"] in ADDABLE and it.get("product") and it["product"].get("upc")
        ]

    def estimate(self) -> float:
        if not self.data.get("draft"):
            return 0.0
        return round(
            sum((it["product"].get("price") or 0) * it["quantity"] for it in self._addable()), 2
        )

    async def _sync_with_list(self, draft: dict) -> dict:
        """Re-read the list right before filling the cart.

        Items deleted or checked off since the draft was built are dropped (so
        nothing bought elsewhere gets doubled up); items whose text was edited
        are matched again. Items added after the draft are only reported.
        """
        try:
            open_items = await self._open_items()
        except Exception as err:  # noqa: BLE001
            raise HomeAssistantError(
                f"Couldn't re-check the shopping list before filling the cart: {err}"
            ) from err
        current = {it.get("uid"): it.get("summary", "") for it in open_items if it.get("uid")}
        removed, changed = [], []
        for idx, it in enumerate(draft["items"]):
            if it["status"] == ST_REMOVED:
                continue
            uid = it.get("uid")
            if uid not in current:
                it.update(
                    status=ST_REMOVED, product=None, choices=[],
                    reason="Taken off the list (deleted or checked off) after the draft was built",
                )
                removed.append(it["text"])
            elif phrase_key(current[uid]) != phrase_key(it["text"]):
                try:
                    fresh = await self._match(current[uid])
                except KrogerApiError as err:
                    _LOGGER.warning("Re-matching %s failed: %s", current[uid], err)
                    fresh = {
                        "text": current[uid], "phrase": current[uid], "key": phrase_key(current[uid]),
                        "quantity": 1, "status": ST_NOT_FOUND, "product": None, "choices": [],
                        "reason": "King Soopers search failed", "answered": False,
                    }
                fresh["uid"] = uid
                fresh["reason"] = f"Changed on the list (was \"{it['text']}\"). " + fresh["reason"]
                draft["items"][idx] = fresh
                changed.append(current[uid])
        in_draft = {it.get("uid") for it in draft["items"]}
        new_on_list = [txt for uid, txt in current.items() if uid not in in_draft]
        draft["list_checked_at"] = dt_util.utcnow().isoformat()
        if removed or changed:
            await self._save()
        return {"removed_from_list": removed, "changed_on_list": changed, "new_on_list": new_on_list}

    async def push_cart(self, confirm_over_budget: bool) -> dict:
        draft = self._draft()
        if draft.get("status") == "pushed":
            raise ServiceValidationError("This draft is already in the cart - build a new one first")
        list_check = await self._sync_with_list(draft)
        items = self._addable()
        if not items:
            if list_check["removed_from_list"]:
                raise ServiceValidationError("Nothing to add - the rest was taken off the list")
            raise ServiceValidationError("Nothing to add")
        total = self.estimate()
        if total > self.budget and not confirm_over_budget:
            result = {
                "pushed": False,
                "needs_confirmation": True,
                "estimate": total,
                "budget": self.budget,
                **list_check,
            }
            self.hass.bus.async_fire(EVENT_CART_PUSHED, result)
            return result
        warning = None
        lp = self.data.get("last_push")
        if lp and not lp.get("confirmed"):
            warning = (
                "The last cart HA filled ("
                + dt_util.as_local(dt_util.parse_datetime(lp["at"])).strftime("%a %b %-d")
                + ") never got an order confirmation - those items may still be in the cart."
            )
        # merge duplicates by upc
        merged: dict[str, int] = {}
        for it in items:
            merged[it["product"]["upc"]] = merged.get(it["product"]["upc"], 0) + int(it["quantity"])
        await self.api.add_to_cart([{"upc": u, "quantity": q} for u, q in merged.items()])
        guessed = [it["text"] for it in items if it["status"] in (ST_GUESS, ST_QUESTION) and not it["answered"]]
        self.data["last_push"] = {
            "at": dt_util.utcnow().isoformat(),
            "estimate": total,
            "confirmed": False,
            "items": [
                {
                    "uid": it["uid"], "text": it["text"], "key": it["key"],
                    "quantity": it["quantity"], **{k: it["product"][k] for k in ("product_id", "upc", "description", "brand", "size")},
                }
                for it in items
            ],
        }
        draft["status"] = "pushed"
        draft["pushed_at"] = self.data["last_push"]["at"]
        await self._save()
        result = {
            "pushed": True,
            "estimate": total,
            "budget": self.budget,
            "count": len(items),
            "guessed": guessed,
            "left_out": [
                it["text"] for it in draft["items"] if it not in items and it["status"] != ST_REMOVED
            ],
            "warning": warning,
            **list_check,
        }
        self.hass.bus.async_fire(EVENT_CART_PUSHED, result)
        return result

    async def record_order(
        self, order_number: str | None, delivery_start: datetime | None,
        delivery_end: datetime | None, total: float | None, item_count: int | None,
        received: datetime | None = None,
    ) -> dict:
        if order_number and any(o.get("order_number") == order_number for o in self.data["orders"]):
            return {"recorded": False, "reason": "already recorded"}
        lp = self.data.get("last_push")
        checked = []
        # Only a confirmation that arrived after HA filled the cart is that cart's order.
        after_push = bool(lp) and (
            received is None or received >= dt_util.parse_datetime(lp["at"])
        )
        if lp and not lp.get("confirmed") and after_push:
            lp["confirmed"] = True
            lp["order_number"] = order_number
            now = dt_util.utcnow().isoformat()
            for it in lp["items"]:
                h = self.data["history"].setdefault(
                    it["product_id"], {"description": it["description"], "count": 0, "phrases": []}
                )
                h.update(description=it["description"], brand=it.get("brand"), size=it.get("size"), upc=it["upc"], last=now)
                h["count"] = h.get("count", 0) + 1
                if it["text"] not in h["phrases"]:
                    h["phrases"] = (h["phrases"] + [it["text"]])[-5:]
                try:
                    await self.hass.services.async_call(
                        "todo", "update_item",
                        {"entity_id": self.todo_entity, "item": it["uid"], "status": "completed"},
                        blocking=True,
                    )
                    checked.append(it["text"])
                except Exception as err:  # noqa: BLE001 - item may have been removed already
                    _LOGGER.info("Couldn't check off %s: %s", it["text"], err)
            if self.data.get("draft"):
                self.data["draft"]["status"] = "ordered"
        order = {
            "order_number": order_number,
            "delivery_start": delivery_start.isoformat() if delivery_start else None,
            "delivery_end": delivery_end.isoformat() if delivery_end else None,
            "total": total,
            "item_count": item_count,
            "recorded_at": dt_util.utcnow().isoformat(),
            "from_ha_cart": bool(checked) or bool(lp and lp.get("order_number") == order_number),
        }
        self.data["orders"] = (self.data["orders"] + [order])[-30:]
        nd = self.data.get("next_delivery") or {}
        if delivery_start and (order["delivery_start"] or "") >= (nd.get("delivery_start") or ""):
            self.data["next_delivery"] = order
        await self._save()
        result = {"recorded": True, "checked_off": checked, **order}
        self.hass.bus.async_fire(EVENT_ORDER_RECORDED, result)
        return result

    async def import_history(self, items: list[dict]) -> dict:
        added = 0
        for raw in items:
            desc = (raw.get("description") or "").strip()
            if not desc:
                continue
            pid = raw.get("product_id") or raw.get("upc") or f"name:{phrase_key(desc)}"
            h = self.data["history"].setdefault(str(pid), {"description": desc, "count": 0, "phrases": []})
            h["description"] = desc
            for k in ("brand", "size", "upc"):
                if raw.get(k):
                    h[k] = raw[k]
            h["count"] = h.get("count", 0) + int(raw.get("count") or 1)
            if raw.get("last"):
                h["last"] = raw["last"]
            h["imported"] = True
            added += 1
        await self._save()
        return {"imported": added, "history_size": len(self.data["history"])}

    async def forget(self, phrase: str) -> dict:
        key = phrase_key(split_quantity(phrase)[0])
        removed = self.data["aliases"].pop(key, None) is not None
        await self._save()
        return {"forgot": removed, "key": key}

    # ---------- views ----------
    def summary(self) -> dict:
        d = self.data.get("draft") or {}
        items = d.get("items", [])
        counts: dict[str, int] = {}
        for it in items:
            counts[it["status"]] = counts.get(it["status"], 0) + 1
        return {
            "status": d.get("status", "none"),
            "built_at": d.get("built_at"),
            "pushed_at": d.get("pushed_at"),
            "items": len(items),
            "flagged": sum(1 for it in items if it["status"] in (ST_GUESS, ST_QUESTION, ST_NOT_FOUND) and not it["answered"]),
            "questions": sum(1 for it in items if it["status"] == ST_QUESTION and not it["answered"]),
            "counts": counts,
            "estimate": self.estimate(),
            "budget": self.budget,
            "remembered": len(self.data["aliases"]),
            "history": len(self.data["history"]),
        }

    def full_view(self) -> dict:
        return {
            "summary": self.summary(),
            "draft": self.data.get("draft"),
            "last_push": self.data.get("last_push"),
            "next_delivery": self.data.get("next_delivery"),
            "location_id": self.location_id,
            "todo_entity": self.todo_entity,
        }

    def memory_view(self) -> dict:
        return {"aliases": self.data["aliases"], "history": self.data["history"]}
