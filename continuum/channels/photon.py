"""Photon Socket.IO ingestion and idempotent outbound messages."""

from __future__ import annotations

import asyncio
import time
from datetime import datetime
import json
from contextlib import suppress
from typing import Any
from urllib.parse import quote

import httpx

from .. import front
from ..config import get_settings
from ..ledger import get_ledger

API_BASE = "https://api.photon.codes"
API_VERSION = "2026-07-01"


_STARTED_AT = time.time()


def norm_handle(value: str) -> str:
    """Compare handles across formats: '+1 (415) 555-0199', '14155550199', 'whatsapp:+14155550199'."""
    value = (value or "").strip().lower().removeprefix("whatsapp:").removeprefix("tel:")
    if "@" in value:
        return value
    digits = "".join(ch for ch in value if ch.isdigit())
    return digits[-10:] if len(digits) >= 10 else digits


def is_owner_handle(value: str) -> bool:
    return norm_handle(value) in {norm_handle(h) for h in get_settings().owner_handles if h.strip()}


def _mapping(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


class PhotonChannel:
    def __init__(self) -> None:
        self._socket = None
        self._connection: asyncio.Task | None = None
        self._delivery_lock: asyncio.Lock | None = None

    async def start(self) -> None:
        settings = get_settings()
        if not settings.photon_enabled or self._connection is not None:
            return
        import socketio

        socket = socketio.AsyncClient(reconnection=True, reconnection_attempts=0)
        self._socket = socket
        self._delivery_lock = asyncio.Lock()

        @socket.event
        async def connect() -> None:
            cursor = int(get_ledger().kv_get("photon_seq", "0"))
            # Photon requires an acknowledgement callback on subscribe, or it drops the subscription.
            ack = await socket.call("subscribe", {"startSeq": cursor + 1, "apiVersion": API_VERSION}, timeout=15)
            print(f"photon subscribed ok={bool((ack or {}).get('ok'))} startSeq={cursor + 1}", flush=True)

        socket.on("delivery", self.handle_delivery)

        async def connect_and_listen() -> None:
            try:
                await socket.connect(
                    API_BASE,
                    socketio_path=f"/v1/projects/{settings.photon_project_id}/events/ws",
                    transports=["websocket"],
                    headers={"Authorization": f"Bearer {settings.photon_api_key}"},
                    retry=True,
                    wait_timeout=10,
                )
                await socket.wait()
            except Exception as exc:  # noqa: BLE001
                front.warn_unavailable("Photon listener", type(exc).__name__)

        self._connection = asyncio.create_task(connect_and_listen(), name="continuum-photon")

    async def stop(self) -> None:
        socket, task = self._socket, self._connection
        self._socket, self._connection, self._delivery_lock = None, None, None
        try:
            if socket is not None:
                await socket.shutdown()
        finally:
            if task is not None:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task

    async def handle_delivery(self, event: dict, metadata: dict) -> None:
        if self._delivery_lock is None:
            self._delivery_lock = asyncio.Lock()
        async with self._delivery_lock:
            ledger = get_ledger()
            seq = _mapping(metadata).get("seq")
            if type(seq) is not int or seq <= int(ledger.kv_get("photon_seq", "0")):
                return
            stamp = _mapping(event).get("timestamp")
            try:
                sent_at = datetime.fromisoformat(str(stamp).replace("Z", "+00:00")).timestamp()
            except ValueError:
                sent_at = time.time()
            if sent_at < _STARTED_AT - 120:  # history replayed on a fresh cursor: never answer old texts
                ledger.kv_set("photon_seq", str(seq))
                return
            print(f"photon delivery seq={seq} type={_mapping(event).get('type')}", flush=True)
            if _mapping(event).get("type") == "message.received":
                message = _mapping(_mapping(event.get("data")).get("object"))
                sent_by = _mapping(message.get("sentBy"))
                received_by = _mapping(message.get("receivedBy"))
                content = _mapping(message.get("content"))
                space = message.get("spaceId") or _mapping(message.get("space")).get("id")
                text = content.get("text") if content.get("type") == "text" else None
                if isinstance(space, str) and space and isinstance(text, str) and text.strip():
                    author = sent_by.get("handle")
                    author = author if isinstance(author, str) else ""
                    message_id = message.get("id")
                    external_ref = message_id or event.get("id") or f"photon-delivery:{seq}"
                    reply_meta = {}
                    if isinstance(received_by.get("id"), str) and received_by["id"]:
                        reply_meta["sender_id"] = received_by["id"]
                    if isinstance(message_id, str) and message_id:
                        reply_meta["parent_message_id"] = message_id
                    if get_settings().continuum_vertical == "travel":
                        from ..travel import connector

                        connector.remember_space(author, space, reply_meta)
                        from ..travel.join import is_joined

                        primary = is_owner_handle(author)
                        owner = primary or is_joined(author)
                        print(f"photon message from ...{norm_handle(author)[-4:]} owner={owner} primary={primary}", flush=True)
                        if owner:
                            await connector.owner_message(f"photon:{space}", text, external_ref=str(external_ref),
                                                          primary=primary)
                        else:
                            await connector.contact_message(author, text, external_ref=str(external_ref))
                        ledger.kv_set("photon_seq", str(seq))
                        return
                    await front.handle_inbound(
                        channel="photon",
                        thread_id=f"photon:{space}",
                        author=author or "unknown",
                        text=text,
                        is_owner=author in get_settings().owner_handles,
                        external_ref=str(external_ref),
                        reply_meta=reply_meta,
                    )
            ledger.kv_set("photon_seq", str(seq))

    async def send(self, space_id: str, text: str, idempotency_key: str) -> None:
        settings = get_settings()
        if not settings.photon_enabled:
            return
        route = json.loads(get_ledger().kv_get(f"photon_reply:photon:{space_id}", "{}"))
        if not route.get("sender_id"):
            front.warn_unavailable("Photon outbound binding", "MissingSender")
            return
        payload = {
            "spaceId": space_id,
            "senderId": route["sender_id"],
            "content": {"type": "text", "format": "plain", "text": text},
        }
        if route.get("parent_message_id"):
            payload["parentMessageId"] = route["parent_message_id"]
        headers = {"Authorization": f"Bearer {settings.photon_api_key}", "Photon-Version": API_VERSION}
        try:
            from photon_api import ApiError, AsyncPhoton
            from photon_api.rpc_generated import SendMessageInput
        except ImportError as exc:
            front.warn_unavailable("Photon SDK", type(exc).__name__)
        else:
            try:
                request = SendMessageInput.model_validate(
                    {
                        "path": {"id": settings.photon_project_id},
                        "body": payload,
                        "headers": {"Idempotency-Key": idempotency_key},
                    }
                )
                async with AsyncPhoton(base_url=API_BASE, headers=headers) as client:
                    await client.projects.send_message(request)
                return
            except ApiError as exc:
                if 400 <= exc.status < 500 and exc.status not in (408, 429):
                    raise
                front.warn_unavailable("Photon SDK transport", type(exc).__name__)
            except Exception as exc:  # noqa: BLE001
                front.warn_unavailable("Photon SDK", type(exc).__name__)

        headers["Idempotency-Key"] = idempotency_key
        project_id = quote(settings.photon_project_id, safe="")
        async with httpx.AsyncClient(timeout=25) as client:
            response = await client.post(
                f"{API_BASE}/v1/projects/{project_id}/messages", headers=headers, json=payload
            )
            response.raise_for_status()


_channel = PhotonChannel()


def get_photon_channel() -> PhotonChannel:
    return _channel
