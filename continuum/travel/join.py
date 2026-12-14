"""Join from the website: assign a person's number to the Photon project and tell them which line to text.

Photon's shared lines give every person their OWN agent number and refuse outbound messages until that person
texts it once (opt-in). So the site cannot show one fixed number, and the bot cannot text first: the person texts
"hi" to their assigned line and ZCombinator replies with an intro.
"""

from __future__ import annotations

import json
import re
import time
import uuid
from urllib.parse import quote

import httpx

from ..channels.photon import norm_handle
from ..config import get_settings
from ..ledger import get_ledger

API = "https://api.photon.codes"
_hits: dict[str, list[float]] = {}

INTRO = (
    "Hi! I'm ZCombinator 👋 your travel agent in this chat. One message and a team of agents gets to work: "
    "they research trips, search live sites (flights, hotels, cars, permits), coordinate with friends, and "
    "remember how you like things done. I never book or pay; I send you options and links.\n"
    "Try: \"Find me a hotel in Yosemite Valley for Sat Dec 19, 1 night, under $300\" or "
    "\"Cheapest way from SF to LA next Friday, back Sunday, no red-eyes\"."
)


def e164(raw: str) -> str:
    digits = re.sub(r"\D", "", raw or "")
    if (raw or "").strip().startswith("+") and 8 <= len(digits) <= 15:
        return "+" + digits
    if len(digits) == 10:
        return "+1" + digits
    if len(digits) == 11 and digits.startswith("1"):
        return "+" + digits
    raise ValueError("Enter a phone number with country code, e.g. +1 415 555 0123.")


def is_joined(handle: str) -> bool:
    return bool(get_ledger().kv_get(f"joined:{norm_handle(handle)}"))


def _links(lines: dict[str, str]) -> list[dict[str, str]]:
    out = []
    if lines.get("imessage"):
        out.append({"id": "imessage", "handle": lines["imessage"], "href": f"sms:{lines['imessage']}&body=hi"})
    if lines.get("whatsapp"):
        digits = re.sub(r"\D", "", lines["whatsapp"])
        out.append({"id": "whatsapp", "handle": lines["whatsapp"], "href": f"https://wa.me/{digits}?text=hi"})
    tg = get_settings().continuum_telegram_handle.strip().lstrip("@")
    if tg:
        out.append({"id": "telegram", "handle": "@" + tg, "href": f"https://t.me/{quote(tg)}?start=hello"})
    return out


async def join(raw_phone: str, client: str) -> dict:
    now = time.time()
    recent = [t for t in _hits.get(client, []) if now - t < 600]
    if len(recent) >= 5:
        raise PermissionError("Too many sign-ups from here; try again in a few minutes.")
    _hits[client] = [*recent, now]
    phone = e164(raw_phone)
    s, ledger = get_settings(), get_ledger()
    if not (s.photon_project_id and s.photon_api_key):
        raise LookupError("Messaging is not configured yet.")
    key = norm_handle(phone)
    lines: dict[str, str] = json.loads(ledger.kv_get(f"join_lines:{key}", "{}") or "{}")
    headers = {"Authorization": f"Bearer {s.photon_api_key}", "Photon-Version": "2026-07-01"}
    async with httpx.AsyncClient(timeout=20) as client_http:
        for platform in ("imessage", "whatsapp"):
            resp = await client_http.post(
                f"{API}/v1/projects/{s.photon_project_id}/platforms/{platform}/assignments",
                json={"handle": phone}, headers={**headers, "Idempotency-Key": str(uuid.uuid4())},
            )
            if resp.status_code < 300:
                line = (resp.json() or {}).get("assignedPhoneNumber")
                if line:
                    lines[platform] = line
    ledger.kv_set(f"joined:{key}", "1")
    ledger.kv_set(f"join_lines:{key}", json.dumps(lines))
    if not lines:
        return {"channels": _links({}), "message": "You're already set up. Text \"hi\" to the ZCombinator number "
                "you used before (if it's the wrong one, Photon's auto-reply names the right number)."}
    return {"channels": _links(lines), "message": "Text \"hi\" to start. ZCombinator will reply with an intro."}
