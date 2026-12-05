"""Reads Prefare's emails (forwarded to a Gmail inbox) over IMAP.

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
