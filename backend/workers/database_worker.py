"""Database-backed reaper and in-app notification handoff.

Due state, idempotency and effects are persisted. No payment/order workflow is scheduled
in process memory. External SMS/email/broker delivery remains unconfigured and is not claimed.
"""

import argparse
import asyncio
import json
from uuid import UUID

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import async_sessionmaker

from backend.application.common import add, now
from backend.application.events import consume
from backend.application.maintenance import expire_reservations, prune_ephemeral
from backend.persistence import models as m
from backend.persistence.foundations import FOUNDATION_MODELS as F
from backend.shared.database import create_database
from backend.shared.settings import get_settings


async def internal_notifications(session, limit=50):
    rows = (
        await session.scalars(
            select(m.Outbox)
            .where(
                m.Outbox.event_type.in_(
                    [
                        "order.created",
                        "order.picked_up",
                        "order.delivered",
                        "order.cancelled",
                        "delivery.failed",
                    ]
                ),
                ~exists(
                    select(m.Inbox.id).where(
                        m.Inbox.event_id == m.Outbox.id,
                        m.Inbox.consumer == "in_app_notifications.v1",
                    )
                ),
                m.Outbox.available_at <= now(),
            )
            .order_by(m.Outbox.created_at, m.Outbox.id)
            .with_for_update(skip_locked=True)
            .limit(limit)
        )
    ).all()
    for event in rows:
        order_id = event.payload.get("order_id")
        order = await session.get(m.Order, UUID(order_id) if order_id else event.aggregate_id)
        if not order:
            continue

        async def handle(db, payload, event=event, order=order):
            await add(
                db,
                F["operations.notification_jobs"],
                user_id=order.user_id,
                event_id=event.id,
                category="transactional",
                title={
                    "order.created": "Order confirmed",
                    "order.picked_up": "Order picked up",
                    "order.delivered": "Delivery completed",
                    "order.cancelled": "Order cancelled",
                    "delivery.failed": "Delivery needs attention",
                }[event.event_type],
                body=f"Order {str(order.id).split('-')[0].upper()}: "
                + {
                    "order.created": "Your order has been placed.",
                    "order.picked_up": "Your delivery partner has collected your order.",
                    "order.delivered": "Your delivery is complete. You can now leave a review.",
                    "order.cancelled": "Your order has been cancelled.",
                    "delivery.failed": (
                        "There was a problem with your delivery. Check your order for details."
                    ),
                }[event.event_type],
                channel="in_app",
                status="available",
                available_at=now(),
            )

        await consume(session, "in_app_notifications.v1", event.id, handle, event.payload)
    return len(rows)


async def tick(sessions, sender=None, settings=None):
    async with sessions.begin() as db:
        from backend.modules.compliance.service import revalidate_active

        await revalidate_active(db)
        expired = await expire_reservations(db)
    async with sessions.begin() as db:
        notifications = await internal_notifications(db)
    async with sessions.begin() as db:
        pruned = await prune_ephemeral(db)
    push = {"status": "disabled", "accepted": 0}
    if settings is not None and settings.push_enabled:
        from backend.application.push_notifications import dispatch

        push = await dispatch(sessions, sender, settings)
    return {
        "expired_reservations": expired,
        "in_app_handoffs": notifications,
        "push": push,
        "pruned": pruned,
    }


async def main(once):
    settings = get_settings()
    if "REPLACE_ME" in settings.database_url.get_secret_value():
        raise SystemExit("Authorized database configuration is required")
    engine = create_database(settings)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    from backend.integrations.push.fcm import FcmSender

    sender = FcmSender(settings) if settings.push_enabled else None
    try:
        while True:
            print(json.dumps(await tick(sessions, sender, settings)))
            if once:
                break
            await asyncio.sleep(5)  # Poll interval only; due state lives in PostgreSQL.
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    asyncio.run(main(parser.parse_args().once))
