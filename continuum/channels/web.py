"""The owner web thread uses the same inbound route as Photon."""

from __future__ import annotations

from .. import front
from ..ledger import get_ledger

THREAD_ID = "web:owner"


async def receive(text: str) -> dict:
    return await front.handle_inbound(
        channel="web", thread_id=THREAD_ID, author="owner", text=text, is_owner=True
    )


def thread() -> dict:
    ledger = get_ledger()
    return {
        "thread_id": THREAD_ID,
        "messages": [
            {
                "id": event.id,
                "ts": event.ts,
                "direction": "in" if event.kind == "msg_in" else "out",
                "text": event.text,
                "task_id": event.task_id,
                "trust": event.trust,
            }
            for event in ledger.thread_messages(THREAD_ID)
        ],
        "open_question": ledger.open_question_for_thread(THREAD_ID),
    }
