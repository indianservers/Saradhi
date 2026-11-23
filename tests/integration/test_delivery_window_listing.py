from datetime import timedelta

from backend.application.common import now
from tests.integration.helpers import post, world


async def test_started_but_unfinished_window_is_not_offered_for_new_checkout(api):
    client, app = api
    state = await world(client, app, 1)
    shop = state["shops"][0]
    path = f"/merchants/branches/{shop['branch']['id']}/windows"
    instant = now()
    started = await post(
        client,
        path,
        body={
            "starts_at": (instant - timedelta(minutes=5)).isoformat(),
            "ends_at": (instant + timedelta(minutes=30)).isoformat(),
            "capacity": 10,
        },
        identity=shop["merchant"],
    )
    future = await post(
        client,
        path,
        body={
            "starts_at": (instant + timedelta(minutes=30)).isoformat(),
            "ends_at": (instant + timedelta(minutes=60)).isoformat(),
            "capacity": 10,
        },
        identity=shop["merchant"],
    )
    response = await client.get("/api/v1" + path, params={"limit": 100})
    assert response.status_code == 200, response.text
    offered = {item["id"] for item in response.json()["items"]}
    assert started["id"] not in offered
    assert future["id"] in offered
