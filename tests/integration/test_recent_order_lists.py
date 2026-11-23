from datetime import timedelta
from uuid import UUID

from sqlalchemy import select

from backend.application.common import now
from backend.persistence import models as m
from tests.integration.helpers import checkout, user, world


async def test_recent_orders_paginate_without_losing_old_orders_or_crossing_owners(api):
    client, app = api
    state = await world(client, app, 1)
    created = []
    instant = now()
    for index in range(3):
        _, _, order, _ = await checkout(client, state["customer"], state["shops"])
        created.append(order["id"])
        async with app.state.sessions.begin() as db:
            parent = await db.get(m.Order, UUID(order["id"]))
            parent.created_at = instant - timedelta(minutes=3 - index)
            child = await db.scalar(
                select(m.MerchantOrder).where(m.MerchantOrder.order_id == parent.id)
            )
            child.created_at = parent.created_at
    first = await client.get("/api/v1/orders?limit=2", headers=state["customer"]["headers"])
    assert first.status_code == 200
    assert [o["id"] for o in first.json()["items"]] == created[:0:-1]
    cursor = first.json()["next_cursor"]
    second = await client.get(
        "/api/v1/orders",
        params={"limit": 2, "cursor": cursor},
        headers=state["customer"]["headers"],
    )
    assert [o["id"] for o in second.json()["items"]] == created[:1]
    assert second.json()["next_cursor"] is None
    outsider = await user(client, app)
    denied = await client.get(
        "/api/v1/orders", params={"cursor": cursor}, headers=outsider["headers"]
    )
    assert denied.status_code == 422
    shop = state["shops"][0]
    queue = await client.get(
        f"/api/v1/merchant/branches/{shop['branch']['id']}/orders?limit=2",
        headers=shop["merchant"]["headers"],
    )
    assert queue.status_code == 200
    assert [o["order_id"] for o in queue.json()["items"]] == created[:0:-1]
