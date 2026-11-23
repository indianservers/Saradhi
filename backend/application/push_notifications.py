"""Durable, per-device push queue. Provider acceptance is not proof of device display."""

import hashlib
from datetime import timedelta
from uuid import uuid4

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import and_, exists, or_, select, update
from sqlalchemy.dialects.postgresql import insert

from backend.application.common import now
from backend.integrations.push.fcm import PushFailure
from backend.persistence import models as m
from backend.persistence.foundations import FOUNDATION_MODELS as F


def cipher(settings):
    return Fernet(settings.push_token_encryption_key.get_secret_value().encode())


async def register_device(db, user_id, body, settings):
    digest = hashlib.sha256(body.token.encode()).hexdigest()
    # One active token per installation; rotating a token disables its previous registration.
    await db.execute(
        update(m.PushDevice)
        .where(
            m.PushDevice.installation_id == body.installation_id, m.PushDevice.token_hash != digest
        )
        .values(enabled=False)
    )
    statement = insert(m.PushDevice).values(
        id=uuid4(),
        user_id=user_id,
        installation_id=body.installation_id,
        token_hash=digest,
        encrypted_token=cipher(settings).encrypt(body.token.encode()).decode(),
        platform=body.platform,
        enabled=True,
    )
    statement = statement.on_conflict_do_update(
        index_elements=[m.PushDevice.token_hash],
        set_={
            "user_id": user_id,
            "installation_id": body.installation_id,
            "encrypted_token": statement.excluded.encrypted_token,
            "platform": body.platform,
            "enabled": True,
            "updated_at": now(),
        },
    ).returning(m.PushDevice.id)
    return await db.scalar(statement)


async def enqueue(db, limit=100):
    N = F["operations.notification_jobs"]
    pairs = (
        await db.execute(
            select(N.id, m.PushDevice.id)
            .join(m.PushDevice, m.PushDevice.user_id == N.user_id)
            .where(
                N.channel == "in_app",
                N.status == "available",
                N.available_at <= now(),
                N.read_at.is_(None),
                m.PushDevice.enabled.is_(True),
                N.created_at >= m.PushDevice.created_at,
                N.created_at > now() - timedelta(days=1),
                ~exists(
                    select(m.PushDispatch.id).where(
                        m.PushDispatch.notification_id == N.id,
                        m.PushDispatch.device_id == m.PushDevice.id,
                    )
                ),
            )
            .order_by(N.created_at, N.id)
            .limit(limit)
        )
    ).all()
    for notification_id, device_id in pairs:
        await db.execute(
            insert(m.PushDispatch)
            .values(
                id=uuid4(),
                notification_id=notification_id,
                device_id=device_id,
                status="pending",
                attempts=0,
                available_at=now(),
            )
            .on_conflict_do_nothing(index_elements=["notification_id", "device_id"])
        )
    return len(pairs)


async def dispatch(sessions, sender, settings, limit=20):
    if not settings.push_enabled:
        return {"status": "disabled", "accepted": 0}
    async with sessions.begin() as db:
        await enqueue(db)
    accepted = 0
    for _ in range(limit):
        lease = uuid4()
        async with sessions.begin() as db:
            delivery = await db.scalar(
                select(m.PushDispatch)
                .where(
                    m.PushDispatch.available_at <= now(),
                    or_(
                        m.PushDispatch.status.in_(["pending", "retry"]),
                        and_(
                            m.PushDispatch.status == "sending",
                            m.PushDispatch.lease_expires_at <= now(),
                        ),
                    ),
                )
                .order_by(m.PushDispatch.available_at, m.PushDispatch.id)
                .with_for_update(skip_locked=True)
                .limit(1)
            )
            if delivery is None:
                break
            if delivery.attempts >= 5:
                delivery.status = "failed"
                delivery.last_error_code = "attempts_exhausted"
                continue
            device = await db.get(m.PushDevice, delivery.device_id)
            notification = await db.get(F["operations.notification_jobs"], delivery.notification_id)
            if (
                not device.enabled
                or device.user_id != notification.user_id
                or notification.read_at is not None
                or notification.created_at < now() - timedelta(days=1)
            ):
                delivery.status = "skipped"
                continue
            delivery.status, delivery.lease_id = "sending", lease
            delivery.lease_expires_at = now() + timedelta(seconds=60)
            delivery.attempts += 1
            delivery_id, device_id = delivery.id, device.id
            attempts = delivery.attempts
            encrypted = device.encrypted_token
        # The claim is committed before network I/O. A crashed worker's lease is reclaimable.
        failure, reference = None, None
        try:
            token = cipher(settings).decrypt(encrypted.encode()).decode()
            reference = await sender.send(token, notification)
        except InvalidToken:
            failure = PushFailure("token_decryption")
        except PushFailure as exc:
            failure = exc
        async with sessions.begin() as db:
            current = await db.scalar(
                select(m.PushDispatch)
                .where(m.PushDispatch.id == delivery_id, m.PushDispatch.lease_id == lease)
                .with_for_update()
            )
            if current is None:
                continue
            current.lease_id = current.lease_expires_at = None
            if failure is None:
                current.status, current.provider_reference = "accepted", reference
                current.last_error_code = None
                accepted += 1
            else:
                current.last_error_code = failure.code
                current.status = "retry" if failure.retryable and attempts < 5 else "failed"
                current.available_at = now() + timedelta(seconds=min(900, 15 * 2**attempts))
                if failure.invalid_token:
                    await db.execute(
                        update(m.PushDevice)
                        .where(
                            m.PushDevice.id == device_id, m.PushDevice.encrypted_token == encrypted
                        )
                        .values(enabled=False)
                    )
    return {"status": "enabled", "accepted": accepted}
