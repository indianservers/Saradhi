"""Push transport semantics without contacting Firebase or real devices."""

import json
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest

from backend.integrations.push.fcm import FcmSender, PushFailure, message_payload


@pytest.mark.parametrize("category", ["offers", "greetings", "transactional"])
def test_payload_supports_system_display_and_category_channels(category):
    notification = SimpleNamespace(
        id=uuid4(), title="Title", body="Food " * 1000, category=category
    )
    payload = message_payload("synthetic-token", notification)
    message = payload["message"]
    assert message["notification"]["title"] == "Title"
    assert message["fid"] == "synthetic-token"
    assert message["apns"]["payload"]["aps"]["alert"]["title"] == "Title"
    assert message["android"]["notification"]["channel_id"] == "quickbuddy_" + category
    assert message["apns"]["payload"]["aps"]["thread-id"] == category
    assert message["data"]["category"] == category
    assert len(json.dumps(payload).encode()) < 4096


@pytest.mark.parametrize(
    "status,code,retryable,invalid",
    [
        (404, "UNREGISTERED", False, True),
        (503, "UNAVAILABLE", True, False),
        (403, "SENDER_ID_MISMATCH", False, False),
    ],
)
async def test_provider_failure_classification(monkeypatch, status, code, retryable, invalid):
    sender = FcmSender(
        SimpleNamespace(
            firebase_project_id="quickbuddy-tests", firebase_service_account_path="unused"
        )
    )

    async def bearer(client):
        return "synthetic-bearer"

    monkeypatch.setattr(sender, "_bearer", bearer)
    real_client = httpx.AsyncClient

    def handle(request):
        assert request.url.host == "fcm.googleapis.com"
        return httpx.Response(
            status,
            json={
                "error": {
                    "details": [
                        {
                            "@type": "type.googleapis.com/google.firebase.fcm.v1.FcmError",
                            "errorCode": code,
                        }
                    ]
                }
            },
        )

    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handle), **kwargs),
    )
    with pytest.raises(PushFailure) as error:
        await sender.send(
            "synthetic-token",
            SimpleNamespace(id=uuid4(), title="Title", body="Body", category="transactional"),
        )
    assert error.value.retryable is retryable
    assert error.value.invalid_token is invalid


@pytest.mark.parametrize("text", ["\U0001f600", "\u0c05", "\u4e00"])
def test_unicode_notification_payload_stays_within_provider_limit(text):
    notification = SimpleNamespace(
        id=uuid4(), title=text * 200, body=text * 2000, category="transactional"
    )
    assert len(json.dumps(message_payload("f" * 22, notification)).encode()) < 4096
