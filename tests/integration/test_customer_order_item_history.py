from uuid import UUID, uuid4

from sqlalchemy import select

from backend.persistence import models as m
from tests.integration.helpers import post, user, world


async def test_order_items_keep_original_choices_and_require_order_ownership(api):
    client, app = api
    state = await world(client, app, 1)
    owner, shop = state["customer"], state["shops"][0]
    cart = await post(client, "/carts", None, owner)
    await post(
        client,
        f"/carts/{cart['id']}/items",
        {
            "branch_id": shop["branch"]["id"],
            "variant_id": shop["variant"]["id"],
            "quantity": "2",
            "window_id": shop["window"]["id"],
            "preparation_notes": "Keep separate",
        },
        owner,
    )
    quote = await post(client, f"/carts/{cart['id']}/quote", None, owner)
    order = await post(
        client,
        "/orders/confirm",
        {"quote_id": quote["id"]},
        owner,
        headers={"Idempotency-Key": uuid4().hex},
    )
    async with app.state.sessions.begin() as db:
        variant = await db.get(m.Variant, UUID(shop["variant"]["id"]))
        product = await db.get(m.Product, variant.product_id)
        original_name = product.name
        product.name = "Renamed after checkout"
        price = await db.scalar(select(m.Price).where(m.Price.variant_id == variant.id))
        price.amount = 99
    response = await client.get(f"/api/v1/orders/{order['id']}/items", headers=owner["headers"])
    assert response.status_code == 200
    line = response.json()["items"][0]
    assert line["product_name"] == original_name
    assert line["quantity"] == "2.0000" and line["preparation_notes"] == "Keep separate"
    assert line["unit_price"] == "10.0000" and line["total"] == "20.0000"
    outsider = await user(client, app)
    denied = await client.get(f"/api/v1/orders/{order['id']}/items", headers=outsider["headers"])
    assert denied.status_code == 403
