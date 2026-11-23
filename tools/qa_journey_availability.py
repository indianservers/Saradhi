"""Prepare local synthetic availability; never advance orders, payments or approvals."""

import asyncio
import json
import sys
from datetime import time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker

from backend.application.common import add, now
from backend.persistence import models as m
from backend.persistence.foundations import FOUNDATION_MODELS as F
from backend.shared.database import create_database
from backend.shared.settings import get_settings


async def main():
    s = get_settings()
    u = make_url(s.database_url.get_secret_value())
    assert s.app_env == "development" and s.sandbox_payments_enabled
    assert (u.host, u.port, u.database) == ("127.0.0.1", 5433, "quickbuddy_dev")
    e = create_database(s)
    async with async_sessionmaker(e, expire_on_commit=False).begin() as db:
        b = await db.scalar(
            select(m.Branch).where(m.Branch.name == "Northstar Kitchen — Demo City")
        )
        assert b is not None
        instant = now()
        local = instant.astimezone(ZoneInfo("Asia/Kolkata"))
        lead_minutes = int(sys.argv[1]) if len(sys.argv) > 1 else 15
        assert 15 <= lead_minutes <= 120
        start = instant + timedelta(minutes=lead_minutes)
        end = start + timedelta(minutes=60)
        assert start.astimezone(ZoneInfo("Asia/Kolkata")).date() == local.date()
        assert end.astimezone(ZoneInfo("Asia/Kolkata")).date() == local.date(), (
            "Prepare the next local-day slot explicitly."
        )
        Special = F["merchant.merchant_special_hours"]
        specials = (
            await db.scalars(
                select(Special).where(Special.branch_id == b.id, Special.local_date == local.date())
            )
        ).all()
        created_special = None
        if not specials:
            created_special = await add(
                db,
                Special,
                branch_id=b.id,
                local_date=local.date(),
                opens_at=time(0),
                closes_at=time(23, 59),
            )
        else:
            assert any(
                x.opens_at <= start.astimezone(ZoneInfo("Asia/Kolkata")).time()
                and x.closes_at >= end.astimezone(ZoneInfo("Asia/Kolkata")).time()
                for x in specials
            ), "Existing dated hours preserved; do not overwrite."
        future = await add(
            db, m.Window, branch_id=b.id, starts_at=start, ends_at=end, capacity=20, reserved=0
        )
        started = await add(
            db,
            m.Window,
            branch_id=b.id,
            starts_at=instant - timedelta(minutes=5),
            ends_at=instant + timedelta(minutes=10),
            capacity=20,
            reserved=0,
        )
        result = {
            "created_at": str(instant),
            "branch_id": str(b.id),
            "created_special_hours_id": str(created_special.id) if created_special else None,
            "future_window_id": str(future.id),
            "future_starts_at": str(start),
            "future_ends_at": str(end),
            "started_window_id": str(started.id),
            "scope": (
                "Synthetic test availability only; original regular hours and all "
                "order/payment/assignment/compliance states preserved."
            ),
        }
        dest = Path(".local/qa/journeys-20/availability-" + instant.strftime("%H%M%S") + ".json")
        dest.write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(result)
    await e.dispose()


asyncio.run(main())
