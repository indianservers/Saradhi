"""Prepare synthetic local delivery prerequisites; never advance an order/task."""

import asyncio
import json
from datetime import timedelta
from pathlib import Path

from sqlalchemy import select, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker

from backend.application.common import add, now
from backend.persistence import models as m
from backend.persistence.foundations import FOUNDATION_MODELS as F
from backend.shared.database import create_database
from backend.shared.settings import get_settings


async def main():
    settings = get_settings()
    url = make_url(settings.database_url.get_secret_value())
    assert settings.app_env == "development" and settings.sandbox_payments_enabled
    assert url.host == "127.0.0.1" and url.port == 5433 and url.database == "quickbuddy_dev"
    engine = create_database(settings)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with sessions.begin() as db:
        branch = await db.scalar(
            select(m.Branch).where(m.Branch.name == "Northstar Kitchen — Demo City")
        )
        assert branch is not None
        zone = await db.scalar(
            select(m.Zone).where(
                m.Zone.city_id == branch.city_id, m.Zone.name == "Central Demo Zone"
            )
        )
        area = await db.scalar(
            select(m.ServiceArea).where(
                m.ServiceArea.zone_id == zone.id, m.ServiceArea.name == "QA synthetic Pune polygon"
            )
        )
        if area is None:
            area = await add(
                db,
                m.ServiceArea,
                zone_id=zone.id,
                name="QA synthetic Pune polygon",
                spatial_ready=False,
            )
        await db.execute(
            text(
                    "UPDATE geo.delivery_service_areas SET boundary=ST_Multi(ST_GeomFromText("
                    "'POLYGON((73.84 18.50,73.88 18.50,73.88 18.54,73.84 18.54,73.84 18.50))',"
                    "4326)),spatial_ready=true WHERE id=:id"
            ),
            {"id": area.id},
        )
        categories = (
            await db.scalars(
                select(m.Category).where(m.Category.name.in_(["Demo Food", "Demo Grocery"]))
            )
        ).all()
        for category in categories:
            if not await db.scalar(
                select(m.ZoneCategory.id).where(
                    m.ZoneCategory.zone_id == zone.id, m.ZoneCategory.category_id == category.id
                )
            ):
                await add(
                    db, m.ZoneCategory, zone_id=zone.id, category_id=category.id, enabled=True
                )
            if not await db.scalar(
                select(m.BranchArea.id).where(
                    m.BranchArea.branch_id == branch.id,
                    m.BranchArea.category_id == category.id,
                    m.BranchArea.delivery_method == "courier",
                )
            ):
                await add(
                    db,
                    m.BranchArea,
                    branch_id=branch.id,
                    area_id=area.id,
                    category_id=category.id,
                    delivery_method="courier",
                )
        for model_name, pred, values in [
            (
                "merchant.merchant_fulfillment_capabilities",
                {"branch_id": branch.id, "method": "courier"},
                {"active": True},
            ),
            (
                "geo.zone_delivery_policies",
                {"zone_id": zone.id, "delivery_method": "courier"},
                {"maximum_distance_m": 5000, "active": True},
            ),
            (
                "geo.zone_capacity_settings",
                {"zone_id": zone.id},
                {"maximum_active_tasks": 10, "version": 1},
            ),
        ]:
            model = F[model_name]
            if not await db.scalar(
                select(model.id).where(*(getattr(model, k) == v for k, v in pred.items()))
            ):
                await add(db, model, **pred, **values)
        currency = await db.scalar(select(m.Currency).where(m.Currency.code == "INR"))
        fee = F["finance.fee_rules"]
        if not await db.scalar(select(fee.id).where(fee.name == f"delivery:{branch.id}")):
            await add(
                db,
                fee,
                city_id=branch.city_id,
                currency_id=currency.id,
                name=f"delivery:{branch.id}",
                amount="25.00",
                starts_at=now(),
            )
        email = await db.scalar(
            select(m.Email).where(m.Email.address == "demo.customer@example.test")
        )
        address = await db.scalar(
            select(m.Address).where(
                m.Address.user_id == email.user_id, m.Address.label == "QA Delivery"
            )
        )
        if address is None:
            address = await add(
                db,
                m.Address,
                user_id=email.user_id,
                city_id=branch.city_id,
                label="QA Delivery",
                address_text="Synthetic local test recipient, Demo City",
                latitude="18.5220",
                longitude="73.8583",
            )
        window = await add(
            db,
            m.Window,
            branch_id=branch.id,
            starts_at=now() + timedelta(minutes=30),
            ends_at=now() + timedelta(minutes=90),
            capacity=20,
            reserved=0,
        )
        Path(".secrets/live-delivery-fixture.json").write_text(
            json.dumps(
                {
                    "branch_id": str(branch.id),
                    "address_id": str(address.id),
                    "window_id": str(window.id),
                    "synthetic_gps": True,
                }
            ),
            encoding="utf-8",
        )
    await engine.dispose()
    print(
        "Prepared synthetic polygon, courier capability, capacity, INR25 delivery fee, "
        "near-term window and QA recipient. No order or assignment created or advanced."
    )


asyncio.run(main())
