"""Local QA catalog only: never create/advance orders, payments or approvals."""

import asyncio
import json
from datetime import timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker

from backend.application.common import add, now
from backend.persistence import foundations  # noqa: F401 - register referenced tables
from backend.persistence import models as m
from backend.shared.database import create_database
from backend.shared.settings import get_settings


async def main():
    s = get_settings()
    u = make_url(s.database_url.get_secret_value())
    assert s.app_env == "development" and s.sandbox_payments_enabled
    assert (u.host, u.port, u.database) == ("127.0.0.1", 5433, "quickbuddy_dev")
    e = create_database(s)
    result = []
    async with async_sessionmaker(e, expire_on_commit=False).begin() as db:
        b = await db.scalar(
            select(m.Branch).where(m.Branch.name == "Northstar Kitchen — Demo City")
        )
        cat = await db.scalar(select(m.Category).where(m.Category.name == "Demo Food"))
        assert b and cat
        fixtures = [
            ("QA Biryani", "Regular", "150", 20),
            ("QA Coffee", "Small", "40", 20),
            ("QA Coffee", "Large", "60", 20),
            ("QA Family Meal", "Four portions with sides", "499", 10),
            ("QA Pizza", "Regular", "200", 10),
            ("QA Pastry", "Last item", "70", 1),
            ("QA Burger", "Regular", "100", 10),
            ("QA Snack", "Regular", "45", 20),
            ("QA Office Lunch", "One packed lunch", "120", 50),
        ]
        for name, variant, price, qty in fixtures:
            p = await db.scalar(
                select(m.Product).where(
                    m.Product.organization_id == b.organization_id, m.Product.name == name
                )
            )
            if p is None:
                p = await add(
                    db,
                    m.Product,
                    organization_id=b.organization_id,
                    category_id=cat.id,
                    name=name,
                    unit="each",
                    active=True,
                )
            v = await db.scalar(
                select(m.Variant).where(m.Variant.product_id == p.id, m.Variant.name == variant)
            )
            if v is None:
                v = await add(
                    db,
                    m.Variant,
                    product_id=p.id,
                    name=variant,
                    sku="QA20-" + name[3:].replace(" ", "-") + "-" + variant.replace(" ", "-"),
                )
                await add(
                    db,
                    m.Price,
                    branch_id=b.id,
                    variant_id=v.id,
                    currency="INR",
                    amount=price,
                    starts_at=now() - timedelta(minutes=1),
                )
                await add(db, m.Stock, branch_id=b.id, variant_id=v.id, on_hand=qty, reserved=0)
            result.append(
                {
                    "name": name,
                    "variant": variant,
                    "variant_id": str(v.id),
                    "branch_id": str(b.id),
                    "price": price,
                    "initial_stock": qty,
                }
            )
    Path(".local/qa/journeys-20/catalog-fixtures.json").write_text(
        json.dumps(result, indent=2), encoding="utf-8"
    )
    await e.dispose()
    print("Prepared 9 catalog variants; no workflow or compliance state changed.")


asyncio.run(main())
