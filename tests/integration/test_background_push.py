"""Real local PostgreSQL push registration, encryption, retries and account isolation."""

from datetime import timedelta
from uuid import UUID, uuid4

from cryptography.fernet import Fernet
from pydantic import SecretStr
from sqlalchemy import select

from backend.application.common import add, now
from backend.application.push_notifications import dispatch
from backend.integrations.push.fcm import PushFailure
from backend.persistence import models as m
from backend.persistence.foundations import FOUNDATION_MODELS as F
from tests.integration.helpers import user


class Sender:
    def __init__(self, failure=None):
        self.calls = []
        self.failure = failure

    async def send(self, token, notification):
        self.calls.append((token, notification.id, notification.category))
        if self.failure:
            raise self.failure
        return "projects/quickbuddy-tests/messages/synthetic-accepted"


def enable_push(app):
    app.state.settings = app.state.settings.model_copy(
        update={
            "push_enabled": True,
            "firebase_project_id": "quickbuddy-tests",
            "firebase_service_account_path": "synthetic-tests-no-provider-file",
            "push_token_encryption_key": SecretStr(Fernet.generate_key().decode()),
        }
    )
    return app.state.settings


async def register(client, customer, installation, token):
    return await client.put(
        "/api/v1/push/devices",
        headers=customer["headers"],
        json={"installation_id": str(installation), "token": token, "platform": "android"},
    )


async def notification(app, customer, category="transactional"):
    async with app.state.sessions.begin() as db:
        row = await add(
            db,
            F["operations.notification_jobs"],
            user_id=UUID(customer["id"]),
            title="Synthetic notification",
            body="Synthetic body",
            category=category,
            channel="in_app",
            status="available",
            available_at=now(),
            created_at=now(),
        )
        return row.id


async def test_push_registration_encrypted_categories_and_logout_isolation(api):
    client, app = api
    customer, other = await user(client, app), await user(client, app)
    installation, token = uuid4(), "synthetic-token-" + uuid4().hex
    disabled = await register(client, customer, installation, token)
    assert disabled.status_code == 503
    settings = enable_push(app)
    registered = await register(client, customer, installation, token)
    assert registered.status_code == 200, registered.text
    async with app.state.sessions.begin() as db:
        device = await db.get(m.PushDevice, UUID(registered.json()["id"]))
        assert token not in device.encrypted_token
        assert (
            Fernet(settings.push_token_encryption_key.get_secret_value().encode())
            .decrypt(device.encrypted_token.encode())
            .decode()
            == token
        )
    ids = [
        await notification(app, customer, category)
        for category in ["offers", "greetings", "transactional"]
    ]
    sender = Sender()
    await dispatch(app.state.sessions, sender, settings)
    assert {nid for _, nid, _ in sender.calls} == set(ids)
    assert {category for _, _, category in sender.calls} == {"offers", "greetings", "transactional"}
    await dispatch(app.state.sessions, sender, settings)
    assert len(sender.calls) == 3
    # Other accounts cannot unregister this customer's device.
    await client.delete(f"/api/v1/push/devices/{installation}", headers=other["headers"])
    async with app.state.sessions.begin() as db:
        assert (await db.get(m.PushDevice, UUID(registered.json()["id"]))).enabled
    await client.delete(f"/api/v1/push/devices/{installation}", headers=customer["headers"])
    await notification(app, customer)
    await dispatch(app.state.sessions, sender, settings)
    assert len(sender.calls) == 3


async def test_retry_and_invalid_tokens_are_persisted(api):
    client, app = api
    customer = await user(client, app)
    settings = enable_push(app)
    registered = await register(client, customer, uuid4(), "synthetic-token-" + uuid4().hex)
    assert registered.status_code == 200, registered.text
    notification_id = await notification(app, customer)
    sender = Sender(PushFailure("provider_network", retryable=True))
    await dispatch(app.state.sessions, sender, settings)
    async with app.state.sessions.begin() as db:
        delivery = await db.scalar(
            select(m.PushDispatch).where(m.PushDispatch.notification_id == notification_id)
        )
        assert delivery.status == "retry" and delivery.attempts == 1
        assert delivery.available_at > now()
        delivery.available_at = now() - timedelta(seconds=1)
    sender.failure = PushFailure("unregistered", invalid_token=True)
    await dispatch(app.state.sessions, sender, settings)
    async with app.state.sessions.begin() as db:
        delivery = await db.scalar(
            select(m.PushDispatch).where(m.PushDispatch.notification_id == notification_id)
        )
        assert delivery.status == "failed" and delivery.attempts == 2
        device = await db.get(m.PushDevice, UUID(registered.json()["id"]))
        assert not device.enabled


async def test_account_switch_and_token_rotation_do_not_send_previous_accounts_messages(api):
    from backend.application.push_notifications import enqueue

    client, app = api
    customer, other = await user(client, app), await user(client, app)
    settings = enable_push(app)
    installation, token = uuid4(), "synthetic-token-" + uuid4().hex
    first = await register(client, customer, installation, token)
    assert first.status_code == 200
    previous_message = await notification(app, customer)
    async with app.state.sessions.begin() as db:
        await enqueue(db)
    # Same installation now belongs to a different signed-in account.
    transferred = await register(client, other, installation, token)
    assert transferred.status_code == 200
    next_message = await notification(app, other)
    sender = Sender()
    await dispatch(app.state.sessions, sender, settings)
    assert previous_message not in {nid for _, nid, _ in sender.calls}
    assert next_message in {nid for _, nid, _ in sender.calls}
    fresh_token = "synthetic-token-" + uuid4().hex
    rotated = await register(client, other, installation, fresh_token)
    assert rotated.status_code == 200
    async with app.state.sessions.begin() as db:
        assert not (await db.get(m.PushDevice, UUID(first.json()["id"]))).enabled
        assert (await db.get(m.PushDevice, UUID(rotated.json()["id"]))).enabled
