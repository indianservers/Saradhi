from uuid import UUID

import pytest
from sqlalchemy import select

from backend.persistence import models as m
from tests.integration.helpers import post, world


@pytest.mark.parametrize("quantities", [["1"], ["1", "1"]])
async def test_quote_rejects_unavailable_and_aggregated_duplicate_lines(api, quantities):
    client, app = api
    state = await world(client, app, 1)
    owner, shop = state["customer"], state["shops"][0]
    cart = await post(client, "/carts", None, owner)
    for quantity in quantities:
        await post(client, f"/carts/{cart['id']}/items", {
            "branch_id": shop["branch"]["id"],
            "variant_id": shop["variant"]["id"],
            "quantity": quantity,
            "window_id": shop["window"]["id"],
        }, owner)
    async with app.state.sessions.begin() as db:
        stock = await db.scalar(select(m.Stock).where(
            m.Stock.variant_id == UUID(shop["variant"]["id"])))
        stock.on_hand = len(quantities) - 1
        stock.reserved = 0
    result = await client.post(f"/api/v1/carts/{cart['id']}/quote", headers=owner["headers"])
    assert result.status_code == 409
    assert result.json()["error"]["code"] == "out_of_stock"
    assert "requested quantity" in result.json()["error"]["message"]


async def test_browser_checkout_can_send_idempotency_header(api):
    client, app = api
    origin = app.state.settings.cors_origins[0]
    response = await client.options("/api/v1/orders/confirm", headers={
        "Origin": origin,
        "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "authorization,content-type,idempotency-key",
    })
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == origin
    assert "idempotency-key" in response.headers["access-control-allow-headers"].lower()
