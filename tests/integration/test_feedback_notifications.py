"""Verified-purchase feedback and recipient-isolated notification inbox regressions."""

from datetime import timedelta
from uuid import UUID

from sqlalchemy import select

from backend.application.common import add, now
from backend.persistence import models as m
from backend.workers.database_worker import internal_notifications
from tests.integration.helpers import checkout, post, user, world


async def test_feedback_requires_owner_and_delivery_and_is_not_duplicated(api):
    client, app = api
    state = await world(client, app, 1)
    customer = state["customer"]
    outsider = await user(client, app)
    _, _, order, _ = await checkout(client, customer, state["shops"])
    async with app.state.sessions.begin() as db:
        child = await db.scalar(
            select(m.MerchantOrder).where(m.MerchantOrder.order_id == UUID(order["id"]))
        )
        item = await db.scalar(select(m.OrderItem).where(m.OrderItem.merchant_order_id == child.id))
        unit = await db.get(m.FulfillmentUnit, item.fulfillment_unit_id)
        item_id = str(item.id)
        unit_id = unit.id
    review = {"rating": 4, "body": "Good food, arrived warm"}
    url = f"/api/v1/order-items/{item_id}/review"
    assert (await client.post(url, json=review, headers=customer["headers"])).status_code == 409
    async with app.state.sessions.begin() as db:
        unit = await db.get(m.FulfillmentUnit, unit_id)
        unit.status = "delivered"
        pilot = await add(
            db, m.Pilot, user_id=UUID(outsider["id"]), city_id=UUID(state["city"]["id"])
        )
        task = await db.scalar(
            select(m.DeliveryTask).where(m.DeliveryTask.fulfillment_unit_id == unit.id)
        )
        if task is None:
            task = await add(db, m.DeliveryTask, fulfillment_unit_id=unit.id, status="delivered")
        else:
            task.status = "delivered"
        assignment = await add(
            db,
            m.Assignment,
            task_id=task.id,
            pilot_id=pilot.id,
            status="completed",
            expires_at=now(),
        )
        assignment_id = str(assignment.id)
    assert (await client.post(url, json=review, headers=outsider["headers"])).status_code == 403
    first = await client.post(url, json=review, headers=customer["headers"])
    assert first.status_code == 201, first.text
    assert first.json()["body"] == review["body"]
    again = await client.post(url, json=review, headers=customer["headers"])
    assert again.json()["id"] == first.json()["id"]
    assert (
        await client.post(url, json={**review, "rating": 2}, headers=customer["headers"])
    ).status_code == 409
    branch_id = state["shops"][0]["branch"]["id"]
    public = await client.get(
        f"/api/v1/merchants/branches/{branch_id}/reviews", headers=outsider["headers"]
    )
    assert public.status_code == 200, public.text
    assert public.json()["review_count"] == 1
    assert public.json()["items"][0]["verified_purchase"] is True
    delivery_url = f"/api/v1/deliveries/{assignment_id}/review"
    assert (
        await client.post(delivery_url, json=review, headers=outsider["headers"])
    ).status_code == 403
    delivery = await client.post(delivery_url, json=review, headers=customer["headers"])
    assert delivery.status_code == 201, delivery.text
    assert (await client.post(delivery_url, json=review, headers=customer["headers"])).json()[
        "id"
    ] == delivery.json()["id"]
    ratings = await client.get("/api/v1/pilots/me/ratings", headers=outsider["headers"])
    assert ratings.status_code == 200, ratings.text
    assert ratings.json()["review_count"] == 1
    assert float(ratings.json()["average_rating"]) == 4


async def test_notification_categories_unread_and_recipient_isolation(api):
    client, app = api
    admin = await user(client, app, "platform_super_admin")
    customer = await user(client, app)
    other = await user(client, app)
    ids = []
    for category in ("offers", "greetings", "transactional"):
        message = await post(
            client,
            f"/admin/customers/{customer['id']}/notifications",
            {"category": category, "title": "Test message", "body": "A notification"},
            admin,
        )
        ids.append(message["id"])
    response = await client.get(
        "/api/v1/notifications?category=offers&limit=1", headers=customer["headers"]
    )
    assert response.status_code == 200, response.text
    assert response.json()["items"][0]["id"] == ids[0]
    assert response.json()["unread_counts"]["offers"] == 1
    denied = await client.post(f"/api/v1/notifications/{ids[0]}/read", headers=other["headers"])
    assert denied.status_code == 404
    read = await client.post(f"/api/v1/notifications/{ids[0]}/read", headers=customer["headers"])
    assert read.status_code == 200
    response = await client.get(
        "/api/v1/notifications?category=offers", headers=customer["headers"]
    )
    assert response.json()["unread_counts"].get("offers", 0) == 0
    assert response.json()["items"][0]["read_at"] is not None
    assert (
        await client.get("/api/v1/notifications?category=invalid", headers=customer["headers"])
    ).status_code == 422
    unauthorized = await client.post(
        f"/api/v1/admin/customers/{customer['id']}/notifications",
        json={"category": "offers", "title": "Spam", "body": "Unauthorized"},
        headers=other["headers"],
    )
    assert unauthorized.status_code == 403


async def test_order_events_become_transactional_notifications_once(api):
    client, app = api
    state = await world(client, app, 1)
    _, _, order, _ = await checkout(client, state["customer"], state["shops"])
    # Prioritize this fixture over unrelated backlog in the shared append-only test DB.
    async with app.state.sessions.begin() as db:
        event = await db.scalar(
            select(m.Outbox).where(
                m.Outbox.aggregate_id == UUID(order["id"]), m.Outbox.event_type == "order.created"
            )
        )
        event.created_at = now() - timedelta(days=365)
        event.delivered_at = now()  # The Redis relay has already acknowledged this event.
    async with app.state.sessions.begin() as db:
        await internal_notifications(db, limit=1)
    async with app.state.sessions.begin() as db:
        await internal_notifications(db, limit=1)
    inbox = await client.get(
        "/api/v1/notifications?category=transactional&limit=100",
        headers=state["customer"]["headers"],
    )
    assert inbox.status_code == 200, inbox.text
    matching = [
        row for row in inbox.json()["items"] if order["id"].split("-")[0].upper() in row["body"]
    ]
    assert len(matching) == 1
    assert matching[0]["title"] == "Order confirmed"
