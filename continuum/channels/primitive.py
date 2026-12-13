"""Optional signed Primitive inbound events. Email is ingested as data."""

from __future__ import annotations

import hashlib
import hmac
import json
from typing import Any

from ..config import get_settings
from ..front import redact_text
from ..ledger import get_ledger
from ..vertical import load_vertical


def _address(value: Any) -> str:
    if isinstance(value, str):
        return value.strip().casefold()
    if isinstance(value, dict) and isinstance(value.get("address"), str):
        return value["address"].strip().casefold()
    return ""


def ingest_webhook(body: bytes, signature: str | None) -> dict:
    secret = get_settings().primitive_webhook_secret
    if not secret:
        raise LookupError("Primitive is disabled.")
    expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    supplied = (signature or "").removeprefix("sha256=")
    if not hmac.compare_digest(expected.encode(), supplied.encode()):
        raise PermissionError("Invalid webhook signature.")
    event = json.loads(body)
    if not isinstance(event, dict) or not isinstance(event.get("id"), str) or not event["id"]:
        raise ValueError("The webhook requires an event id.")
    data = event.get("data", {})
    if not isinstance(data, dict):
        raise TypeError("The webhook data must be an object.")
    message = data.get("object", data)
    if not isinstance(message, dict):
        raise TypeError("The webhook message must be an object.")

    author = _address(message.get("from")) or "unknown"
    known = {sender.handle.strip().casefold() for sender in load_vertical().known_senders}
    text = message.get("text") or message.get("subject") or ""
    if not isinstance(text, str):
        raise TypeError("The webhook message text must be a string.")
    ledger = get_ledger()
    with ledger.tx():
        record, created = ledger.append_event(
            kind="msg_in",
            channel="email",
            author=author,
            trust="provisional" if author in known else "tainted",
            external_ref=event["id"],
            text=redact_text(text),
            meta={"thread_id": f"email:{author}"},
        )
    return {"ok": True, "event_id": record.id, "duplicate": not created}
