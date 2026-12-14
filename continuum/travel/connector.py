"""The one seam between chat channels and the travel brain (CONTINUUM_VERTICAL=travel).

Inbound (a channel calls these):
    await owner_message(thread_id, text, external_ref=...)   # the owner texted the agent
    await contact_message(handle, text, external_ref=...)    # anyone else (e.g. the friend) texted the agent
Outbound (the brain calls these; Photon by default):
    send_owner(thread_id, text)          -> reply in the owner's conversation
    send_contact(handle, name, text)     -> text a contact (their Photon space must be known)
`scripts/travel_chat.py` uses the same Brain with terminal senders.
"""

from __future__ import annotations

import json

from ..ledger import get_ledger
from ..models import new_id
from .brain import Brain

_brain: Brain | None = None


def _key(handle: str) -> str:
    from ..channels.photon import norm_handle

    return norm_handle(handle)


def remember_space(handle: str, space_id: str, reply_meta: dict | None) -> None:
    ledger = get_ledger()
    if handle:
        ledger.kv_set(f"photon_space:{_key(handle)}", space_id)
    if reply_meta:
        ledger.kv_set(f"photon_reply:photon:{space_id}", json.dumps(reply_meta))


async def _photon_owner(thread_id: str, text: str) -> None:
    from ..channels.photon import get_photon_channel

    await get_photon_channel().send(thread_id.removeprefix("photon:"), text, new_id("e"))


async def _photon_contact(handle: str, name: str, text: str) -> None:
    from ..channels.photon import get_photon_channel

    space = get_ledger().kv_get(f"photon_space:{_key(handle)}")
    if not space:
        raise LookupError(f"{name} has not texted the agent yet, so there is no conversation to reply in.")
    await get_photon_channel().send(space, text, new_id("e"))


def get_brain() -> Brain:
    global _brain
    if _brain is None:
        _brain = Brain(_photon_owner, _photon_contact, verbose=False)
    return _brain


async def owner_message(thread_id: str, text: str, *, external_ref: str | None = None, primary: bool = True) -> str:
    from .join import INTRO

    ledger = get_ledger()
    if not ledger.kv_get(f"intro:{thread_id}") and not ledger.thread_messages(thread_id, limit=1):
        ledger.kv_set(f"intro:{thread_id}", "1")
        await get_brain().say(thread_id, INTRO)
        if text.strip().lower().strip("!.? ") in {"hi", "hello", "hey", "start", "hii", "yo"}:
            return "intro"
    return await get_brain().on_owner_message(thread_id, text, external_ref=external_ref, primary=primary)


async def contact_message(handle: str, text: str, *, external_ref: str | None = None) -> None:
    await get_brain().on_contact_message(handle, text, external_ref=external_ref)
