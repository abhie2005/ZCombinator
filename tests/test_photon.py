import sys

import pytest

from continuum import front, llm
from continuum.channels import photon
from continuum.config import Settings
from continuum.ledger import Ledger, set_ledger
from continuum.models import RouterOutput


@pytest.fixture
def photon_data(monkeypatch):
    settings = Settings(_env_file=None, continuum_owner_handles="+15550000123")
    ledger = Ledger(":memory:")
    set_ledger(ledger)
    monkeypatch.setattr(front, "get_settings", lambda: settings)
    monkeypatch.setattr(photon, "get_settings", lambda: settings)
    monkeypatch.setitem(sys.modules, "continuum.memory", None)
    yield ledger, photon.get_photon_channel()
    set_ledger(None)
    ledger.close()


def delivery(handle, event_id):
    return {
        "id": event_id,
        "type": "message.received",
        "data": {
            "object": {
                "id": f"msg_{event_id}",
                "spaceId": "space-demo",
                "sentBy": {"handle": handle},
                "receivedBy": {"id": "agent-demo"},
                "content": {"type": "text", "format": "plain", "text": "Check permits"},
            }
        },
    }


async def test_owner_photon_creates_task_and_replies_non_owner_is_tainted(photon_data, monkeypatch):
    ledger, channel = photon_data
    sent = []

    async def route(*_, **__):
        return RouterOutput(intent="new_task")

    async def send(space_id, text, idempotency_key):
        sent.append((space_id, text, idempotency_key))

    monkeypatch.setattr(llm, "structured", route)
    monkeypatch.setattr(channel, "send", send)
    await channel.handle_delivery(delivery("+15550000123", "first"), {"seq": 1})
    await channel.handle_delivery(delivery("+15550000123", "first"), {"seq": 1})
    await channel.handle_delivery(delivery("+15550000999", "second"), {"seq": 2})

    assert ledger.kv_get("photon_seq") == "2"
    assert len(ledger.list_tasks(thread_id="photon:space-demo")) == 1
    first, reply, second = ledger.thread_messages("photon:space-demo")
    assert [first.trust, second.trust] == ["trusted", "tainted"]
    assert len(sent) == 1
    assert sent[0] == ("space-demo", reply.text, reply.id)


async def test_photon_without_project_id_stays_disabled(photon_data):
    _, channel = photon_data
    await channel.start()
    await channel.stop()


async def test_sdk_sends_the_event_id_and_version_headers(photon_data, monkeypatch):
    import json

    import httpx
    import photon_api

    ledger, channel = photon_data
    ledger.kv_set(
        "photon_reply:photon:space-demo", '{"sender_id":"agent-demo","parent_message_id":"parent-demo"}'
    )
    settings = Settings(_env_file=None, photon_api_key="testing-only", photon_project_id="project-demo")
    monkeypatch.setattr(photon, "get_settings", lambda: settings)
    messages = []
    sdk = photon_api.AsyncPhoton

    def reply(request):
        body = json.loads(request.content)
        messages.append((request, body))
        sent = {
            "id": "message-demo",
            "projectId": "project-demo",
            "platform": "imessage",
            "status": "dispatched",
            "createdAt": "2026-12-13T21:00:00Z",
            "updatedAt": "2026-12-13T21:00:00Z",
            "deletedAt": None,
            "metadata": {},
            "content": body["content"],
            "timestamps": {"dispatchedAt": "2026-12-13T21:00:00Z"},
            "sentBy": {
                "id": body["senderId"],
                "projectId": "project-demo",
                "platform": "imessage",
                "kind": "agent",
                "handle": "+15550000005",
                "metadata": {},
                "details": {},
            },
            "space": {
                "id": body["spaceId"],
                "projectId": "project-demo",
                "platform": "imessage",
                "kind": "direct",
                "participantIds": [],
                "metadata": {},
                "details": {},
            },
        }
        return httpx.Response(202, json=sent)

    async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as http_client:
        monkeypatch.setattr(photon_api, "AsyncPhoton", lambda **kwargs: sdk(client=http_client, **kwargs))
        await channel.send("space-demo", "The permit was verified.", "e_reporting_event")

    [(request, body)] = messages
    assert request.method == "POST"
    assert request.url.path == "/v1/projects/project-demo/messages"
    assert request.headers["Photon-Version"] == "2026-07-01"
    assert request.headers["Idempotency-Key"] == "e_reporting_event"
    assert body == {
        "spaceId": "space-demo",
        "senderId": "agent-demo",
        "parentMessageId": "parent-demo",
        "content": {"type": "text", "format": "plain", "text": "The permit was verified."},
    }
