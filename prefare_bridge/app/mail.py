"""Reads Prefare's (and NurtureLife's) emails, forwarded to a Gmail inbox, over IMAP.

Read-only: messages are fetched with BODY.PEEK so they stay unread, and nothing
is moved, labelled or deleted. Seen messages are remembered by Message-ID.
"""

from __future__ import annotations

import email
import imaplib
import logging
import re
from datetime import datetime, timedelta
from email.policy import default as default_policy
from email.utils import parsedate_to_datetime
from html import unescape

log = logging.getLogger("mail")

SENDER = "prefaremeals.com"
UPDATED_RE = re.compile(r"order updated for\s+(.+)$", re.I)

# Words that suggest something went wrong with an order. Only checked on emails
# that aren't routine "order updated" notices, and only above Prefare's footer.
PROBLEM_RE = re.compile(
    r"\b(delay(?:ed|s)?|late|running behind|reschedul\w*|postpone\w*|cancel(?:l?ed|lation)?|"
    r"problem|issue|unable|could not|couldn'?t|missing|out of stock|sold out|substitut\w*|"
    r"refund\w*|apolog\w*|sorry|weather|storm|snow|damaged|spoil\w*|recall\w*)\b",
    re.I,
)
FOOTER_MARKERS = ("ANY QUESTIONS AT ALL", "DELIVERING TO", "You received this because")


def _text(msg) -> str:
    part = msg.get_body(preferencelist=("plain", "html"))
    if part is None:
        return ""
    body = part.get_content()
    if part.get_content_type() == "text/html":
        body = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", body, flags=re.S | re.I)
        body = unescape(re.sub(r"<[^>]+>", " ", body))
    return re.sub(r"[ \t​﻿ ]+", " ", body).strip()


def _main_part(body: str) -> str:
    """The email minus Prefare's standard footer (address, contact boilerplate)."""
    cut = len(body)
    for marker in FOOTER_MARKERS:
        i = body.find(marker)
        if i != -1:
            cut = min(cut, i)
    return body[:cut].strip()


def classify(subject: str, body: str) -> dict:
    main = _main_part(body)
    m = UPDATED_RE.search(subject or "")
    if m:
        return {"kind": "order_updated", "delivery_label": m.group(1).strip(), "problem": False}
    hit = PROBLEM_RE.search(f"{subject}\n{main}")
    return {"kind": "problem" if hit else "other", "delivery_label": None,
            "problem": bool(hit), "matched": hit.group(0) if hit else None}


def fetch_new(user: str, password: str, seen: set[str], days: int = 30) -> list[dict]:
    """Return Prefare emails not in `seen` (oldest first)."""
    since = (datetime.now() - timedelta(days=days)).strftime("%d-%b-%Y")
    out = []
    with imaplib.IMAP4_SSL("imap.gmail.com", 993, timeout=30) as imap:
        imap.login(user, password)
        # All Mail, so it still works if someone archives the messages.
        status, _ = imap.select('"[Gmail]/All Mail"', readonly=True)
        if status != "OK":
            imap.select("INBOX", readonly=True)
        status, data = imap.search(None, f'(FROM "{SENDER}" SINCE {since})')
        if status != "OK":
            return out
        for num in data[0].split():
            status, parts = imap.fetch(num, "(BODY.PEEK[])")
            if status != "OK" or not parts or not isinstance(parts[0], tuple):
                continue
            msg = email.message_from_bytes(parts[0][1], policy=default_policy)
            mid = (msg.get("Message-ID") or f"num-{num.decode()}").strip()
            if mid in seen:
                continue
            subject = str(msg.get("Subject") or "").strip()
            body = _text(msg)
            try:
                received = parsedate_to_datetime(msg.get("Date")).isoformat()
            except Exception:
                received = None
            info = classify(subject, body)
            out.append({
                "message_id": mid,
                "subject": subject[:250],
                "received": received,
                # Short excerpt from above the footer (no address/phone).
                "excerpt": _main_part(body)[:400],
                **info,
            })
    out.sort(key=lambda e: e.get("received") or "")
    return out


# ---------- NurtureLife (kids' meal delivery) ----------
# Only the delivery date (and the order-change deadline) is read. Example text, from
# "Please Review Your Upcoming Order":
#   "...preparing your order for delivery on *Wednesday, December 16*. ..."
#   "Please make any changes to your order by *11:59pm on Thursday, December 10."

NL_MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august",
     "september", "october", "november", "december"], start=1)}
_MD = r"(?:[A-Za-z]+day,?\s+)?([A-Za-z]{3,9})\.?\s+(\d{1,2})(?:st|nd|rd|th)?"
NL_DELIVERY_RES = [
    re.compile(r"delivery\s+on\s+[*_]*\s*" + _MD, re.I),
    re.compile(r"(?:arriv\w*|deliver\w*|expected)\s+(?:on|by)\s+[*_]*\s*" + _MD, re.I),
    re.compile(r"(?:delivery|arrival)\s+date:?\s+[*_]*\s*" + _MD, re.I),
]
NL_EDIT_RE = re.compile(r"changes[^.]{0,60}?by\s+[*_]*\s*(\d{1,2})(?::(\d\d))?\s*([ap])\.?m\.?\s+on\s+" + _MD, re.I)


def _nl_date(month: str, day: str, ref: datetime):
    """Month name + day -> date, picking the year closest to the email's date."""
    m = NL_MONTHS.get(month.lower()) or next((v for k, v in NL_MONTHS.items() if k.startswith(month.lower()[:3])), None)
    if not m:
        return None
    try:
        d = datetime(ref.year, m, int(day)).date()
    except ValueError:
        return None
    if (d - ref.date()).days < -200:
        d = d.replace(year=d.year + 1)
    elif (d - ref.date()).days > 200:
        d = d.replace(year=d.year - 1)
    return d


def parse_nurturelife(body: str, received: datetime) -> dict:
    flat = re.sub(r"\s+", " ", body)
    out: dict = {"delivery_date": None, "edit_by": None}
    for rx in NL_DELIVERY_RES:
        m = rx.search(flat)
        if m:
            d = _nl_date(m.group(1), m.group(2), received)
            if d:
                out["delivery_date"] = d.isoformat()
                break
    m = NL_EDIT_RE.search(flat)
    if m:
        d = _nl_date(m.group(4), m.group(5), received)
        if d:
            hour = int(m.group(1)) % 12 + (12 if m.group(3).lower() == "p" else 0)
            out["edit_by"] = datetime(d.year, d.month, d.day, hour, int(m.group(2) or 0)).isoformat()
    return out


def fetch_nurturelife(user: str, password: str, seen: set[str], days: int = 30) -> list[dict]:
    """NurtureLife emails (sent by them, or forwarded by hand) not in `seen`, oldest first."""
    since = (datetime.now() - timedelta(days=days)).strftime("%d-%b-%Y")
    out = []
    with imaplib.IMAP4_SSL("imap.gmail.com", 993, timeout=30) as imap:
        imap.login(user, password)
        status, _ = imap.select('"[Gmail]/All Mail"', readonly=True)
        if status != "OK":
            imap.select("INBOX", readonly=True)
        status, data = imap.search(None, f'(SINCE {since} OR FROM "nurturelife.com" BODY "nurturelife.com")')
        if status != "OK":
            return out
        for num in data[0].split():
            status, parts = imap.fetch(num, "(BODY.PEEK[])")
            if status != "OK" or not parts or not isinstance(parts[0], tuple):
                continue
            msg = email.message_from_bytes(parts[0][1], policy=default_policy)
            mid = (msg.get("Message-ID") or f"num-{num.decode()}").strip()
            if mid in seen:
                continue
            subject = str(msg.get("Subject") or "").strip()
            try:
                received = parsedate_to_datetime(msg.get("Date"))
            except Exception:
                received = datetime.now()
            received = received.replace(tzinfo=None)
            body = _text(msg)
            out.append({"message_id": mid, "subject": subject[:250], "received": received.isoformat(),
                        **parse_nurturelife(body, received)})
    out.sort(key=lambda e: e.get("received") or "")
    return out


# ---------- King Soopers (grocery delivery) order confirmations ----------
# Only the order number, delivery window, item count and total are read; the
# email's address and phone are never kept. Example text ("Order Confirmed, Kyle"):
#   "Your order will be delivered on Nov 27, 2026 between 8:01pm and 9:05pm."
#   "We received your order 1263320460561812704 and it looks good."
#   "NUMBER OF ITEMS: 3"   "Total* $50.10"

KS_WINDOW_RE = re.compile(
    r"deliver(?:ed|y)\s+(?:on\s+)?(?:date:?\s+)?(?:[A-Za-z]+day\s*-?\s*)?([A-Za-z]{3,9})\.?\s+(\d{1,2}),?\s+(\d{4})\s+"
    r"between\s+(\d{1,2})(?::(\d\d))?\s*([ap])\.?m\.?\s+and\s+(\d{1,2})(?::(\d\d))?\s*([ap])\.?m", re.I)
KS_ORDER_RE = re.compile(r"received your order\s+#?\s*(\d{6,})", re.I)
KS_ITEMS_RE = re.compile(r"NUMBER OF ITEMS:?\s*(\d+)", re.I)
KS_TOTAL_RE = re.compile(r"\bTotal\*?[^$\d]{0,20}\$\s*([\d,]+\.\d\d)")


def _hm(h: str, m: str | None, ap: str) -> tuple[int, int]:
    return int(h) % 12 + (12 if ap.lower() == "p" else 0), int(m or 0)


def parse_kingsoopers(subject: str, body: str) -> dict | None:
    """Order confirmation -> {order_number, delivery_start, delivery_end, item_count, total} (naive local times)."""
    flat = re.sub(r"\s+", " ", body)
    if "order confirmed" not in (subject or "").lower() and not KS_ORDER_RE.search(flat):
        return None
    out: dict = {"order_number": None, "delivery_start": None, "delivery_end": None,
                 "item_count": None, "total": None}
    m = KS_ORDER_RE.search(flat)
    if m:
        out["order_number"] = m.group(1)
    m = KS_WINDOW_RE.search(flat)
    if m:
        mon = NL_MONTHS.get(m.group(1).lower()) or next(
            (v for k, v in NL_MONTHS.items() if k.startswith(m.group(1).lower()[:3])), None)
        if mon:
            y, d = int(m.group(3)), int(m.group(2))
            sh, sm = _hm(m.group(4), m.group(5), m.group(6))
            eh, em = _hm(m.group(7), m.group(8), m.group(9))
            try:
                out["delivery_start"] = datetime(y, mon, d, sh, sm).isoformat()
                out["delivery_end"] = datetime(y, mon, d, eh, em).isoformat()
            except ValueError:
                pass
    m = KS_ITEMS_RE.search(flat)
    if m:
        out["item_count"] = int(m.group(1))
    m = KS_TOTAL_RE.search(flat)
    if m:
        out["total"] = float(m.group(1).replace(",", ""))
    return out


def fetch_kingsoopers(user: str, password: str, seen: set[str], days: int = 30) -> list[dict]:
    """King Soopers order confirmations (sent by them, or forwarded) not in `seen`, oldest first."""
    since = (datetime.now() - timedelta(days=days)).strftime("%d-%b-%Y")
    out = []
    with imaplib.IMAP4_SSL("imap.gmail.com", 993, timeout=30) as imap:
        imap.login(user, password)
        status, _ = imap.select('"[Gmail]/All Mail"', readonly=True)
        if status != "OK":
            imap.select("INBOX", readonly=True)
        status, data = imap.search(
            None, f'(SINCE {since} OR OR FROM "kingsoopersmail.com" FROM "krogermail.com" BODY "kingsoopersmail.com")')
        if status != "OK":
            return out
        for num in data[0].split():
            status, parts = imap.fetch(num, "(BODY.PEEK[])")
            if status != "OK" or not parts or not isinstance(parts[0], tuple):
                continue
            msg = email.message_from_bytes(parts[0][1], policy=default_policy)
            mid = (msg.get("Message-ID") or f"num-{num.decode()}").strip()
            if mid in seen:
                continue
            subject = str(msg.get("Subject") or "").strip()
            try:
                received = parsedate_to_datetime(msg.get("Date")).isoformat()
            except Exception:
                received = None
            info = parse_kingsoopers(subject, _text(msg))
            out.append({"message_id": mid, "subject": subject[:250], "received": received,
                        "order": info})
    out.sort(key=lambda e: e.get("received") or "")
    return out
