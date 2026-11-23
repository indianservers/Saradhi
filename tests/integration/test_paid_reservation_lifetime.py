from datetime import timedelta
from uuid import UUID

import pytest
from sqlalchemy import select

from backend.application.common import now
from backend.application.maintenance import expire_reservations
from backend.persistence import models as m
from tests.integration.helpers import checkout, post, world


@pytest.mark.parametrize("paid", [False, True])
async def test_checkout_expiry_preserves_paid_stock_but_releases_unpaid_stock(api, paid):
    client, app = api
    state = await world(client, app, 1)
    shop = state["shops"][0]
    _, _, order, _ = await checkout(client, state["customer"], state["shops"])
    if paid:
        intent = await post(
            client,
            "/finance/sandbox/payment-intents",
            {"order_id": order["id"]},
            state["customer"],
        )
        result = await client.post(
            f"/api/v1/finance/sandbox/payments/{intent['id']}/complete",
            headers=state["customer"]["headers"],
        )
        assert result.status_code == 200
    async with app.state.sessions.begin() as db:
        child = await db.scalar(
            select(m.MerchantOrder).where(m.MerchantOrder.order_id == UUID(order["id"]))
        )
        child_id, version = child.id, child.version
        reservation = await db.scalar(
            select(m.Reservation).join(m.OrderItem).where(m.OrderItem.merchant_order_id == child_id)
        )
        reservation.expires_at = now() - timedelta(seconds=1)
        rid = reservation.id
    async with app.state.sessions.begin() as db:
        assert await expire_reservations(db, reservation_id=rid) == (0 if paid else 1)
    result = await client.post(
        f"/api/v1/merchant-orders/{child_id}/transition",
        json={"target": "accepted", "expected_version": version},
        headers=shop["merchant"]["headers"],
    )
    assert result.status_code == (200 if paid else 409)
    async with app.state.sessions() as db:
        stock = await db.get(m.Stock, UUID(shop["stock"]["id"]))
        reservation = await db.get(m.Reservation, rid)
        assert stock.reserved == 0
        assert reservation.status == ("confirmed" if paid else "released")
