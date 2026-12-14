"""Crafting queued-production route tests (TF-CRAFT-01c): thin HTTP transport.

Builds a local app mounting ONLY the mechanics router at
``/api/v1/game-engine/mechanics`` (the shared conftest mounts the
terraforge router; this module shadows the ``app``/``client`` fixtures
locally — the test_mechanics_routes pattern). Flag-on comes from the
conftest autouse fixture (``GAME_ENGINE_ENABLED=1``).

The crafting segment is stateless (TF-CRAFT-01b facade over pure
``expansions2`` functions): the queue dict returned by one POST is
threaded by the caller into the next POST — there is no server-side
queue registry, which is exactly what the enqueue->tick continuity
test pins.
"""

from __future__ import annotations

from collections.abc import Generator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

BASE = "/api/v1/game-engine/mechanics/crafting"

JOB = {
    "job_id": "j1",
    "recipe_id": "iron_sword",
    "qty": 2,
    "station_kind": "forge",
    "priority": 1,
    "enqueued_tick": 0,
    "time_s": 2.0,
}


@pytest.fixture()
def app() -> FastAPI:
    from app.modules.game_engine.routes.mechanics_router import router

    application = FastAPI()
    application.include_router(router, prefix="/api/v1/game-engine/mechanics")
    return application


@pytest.fixture()
def client(app: FastAPI) -> Generator[TestClient, None, None]:
    with TestClient(app) as c:
        yield c


def _enqueue(client, queue, job):
    resp = client.post(f"{BASE}/queue-enqueue", json={"queue": queue, "job": job})
    assert resp.status_code == 200
    return resp.json()


def test_crafting_queue_routes_registered(app: FastAPI):
    from app.modules.game_engine.routes.mechanics_router import router

    paths = {r.path for r in router.routes}
    for suffix in (
        "queue-enqueue",
        "queue-tick",
        "queue-cancel",
        "queue-rush",
        "consume-production",
        "staffing-demand",
        "input-starvation",
    ):
        assert f"/crafting/{suffix}" in paths


def test_enqueue_then_tick_http_continuity(client):
    # Enqueue on an empty queue; the returned queue dict is threaded
    # into the tick call (no server-side state between requests).
    enqueued = _enqueue(client, [], JOB)
    assert enqueued["status"] == "ok"
    assert enqueued["job"]["job_id"] == "j1"
    assert len(enqueued["queue"]) == 1
    assert enqueued["queue"][0]["progress_units"] == pytest.approx(0.0)

    # Tick 1: dt 2.0 / time_s 2.0 => 1.0 progress of 2, still running.
    tick1 = client.post(
        f"{BASE}/queue-tick",
        json={
            "queue": enqueued["queue"],
            "workers_by_station": {"forge": 1},
            "dt": 2.0,
        },
    )
    assert tick1.status_code == 200
    body1 = tick1.json()
    assert body1["status"] == "ok"
    assert body1["completed"] == []
    assert len(body1["queue"]) == 1
    assert body1["queue"][0]["progress_units"] == pytest.approx(1.0)
    assert body1["queue"][0]["status"] == "running"

    # Tick 2 (queue threaded again): reaches qty 2 and completes.
    tick2 = client.post(
        f"{BASE}/queue-tick",
        json={
            "queue": body1["queue"],
            "workers_by_station": {"forge": 1},
            "dt": 2.0,
        },
    )
    assert tick2.status_code == 200
    body2 = tick2.json()
    assert body2["queue"] == []
    assert len(body2["completed"]) == 1
    assert body2["completed"][0]["job_id"] == "j1"
    assert body2["completed"][0]["qty"] == 2
    assert body2["events"] == body2["completed"]


def test_queue_cancel_unstarted_full_refund_and_started_salvage(client):
    # Unstarted job: full remaining qty refunded.
    enqueued = _enqueue(
        client,
        [],
        {"job_id": "j2", "recipe_id": "iron_sword", "qty": 5, "station_kind": "forge"},
    )
    cancelled = client.post(
        f"{BASE}/queue-cancel",
        json={"queue": enqueued["queue"], "job_id": "j2"},
    )
    assert cancelled.status_code == 200
    body = cancelled.json()
    assert body["queue"] == []
    assert body["started"] is False
    assert body["refund_units"] == pytest.approx(5.0)
    assert body["refund_fraction"] == pytest.approx(1.0)
    assert body["remaining_units"] == pytest.approx(5.0)

    # Started job (1.0 of 2.0 done): salvage is foundation-default 0.5
    # of the remaining 1.0 unit.
    started = _enqueue(client, [], JOB)
    ticked = client.post(
        f"{BASE}/queue-tick",
        json={
            "queue": started["queue"],
            "workers_by_station": {"forge": 1},
            "dt": 2.0,
        },
    )
    assert ticked.status_code == 200
    cancelled2 = client.post(
        f"{BASE}/queue-cancel",
        json={"queue": ticked.json()["queue"], "job_id": "j1"},
    )
    assert cancelled2.status_code == 200
    body2 = cancelled2.json()
    assert body2["started"] is True
    assert body2["progress_units"] == pytest.approx(1.0)
    assert body2["remaining_units"] == pytest.approx(1.0)
    assert body2["salvage_units"] == pytest.approx(0.5)
    assert body2["refund_units"] == pytest.approx(0.5)
    assert body2["refund_units"] + body2["progress_units"] == pytest.approx(1.5)


def test_queue_rush_moves_to_front_and_reports_penalty(client):
    queue = _enqueue(client, [], JOB)["queue"]
    queue = _enqueue(
        client,
        queue,
        {
            "job_id": "j2",
            "recipe_id": "iron_sword",
            "qty": 1,
            "station_kind": "forge",
            "priority": 0,
            "enqueued_tick": 1,
        },
    )["queue"]

    resp = client.post(
        f"{BASE}/queue-rush",
        json={
            "queue": queue,
            "job_id": "j2",
            "cost": 10.0,
            "penalty_mode": "percentage",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["moved_to_front"] is True
    assert body["queue"][0]["job_id"] == "j2"
    assert body["queue"][0]["rushed"] is True
    # Penalty is reported only (foundation default fraction 0.25 of cost).
    assert body["penalty"] == pytest.approx(2.5)
    assert body["penalty_mode"] == "percentage"
    assert body["penalty_reported_only"] is True


def test_consume_production_overflow_event(client):
    resp = client.post(
        f"{BASE}/consume-production",
        json={
            "stores": {"iron_ingot": {"qty": 9, "capacity": 10}},
            "completed_jobs": [{"job_id": "j1", "recipe_id": "iron_sword", "qty": 2}],
            "recipe_outputs": {"iron_sword": {"iron_ingot": 3}},
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    # Produced 3.0 x 2 units = 6.0; only 1.0 fits under the cap of 10.
    assert body["stores"]["iron_ingot"]["qty"] == pytest.approx(10.0)
    assert body["applied"][0]["qty_produced"] == pytest.approx(6.0)
    assert body["applied"][0]["qty_accepted"] == pytest.approx(1.0)
    assert body["applied"][0]["qty_overflow"] == pytest.approx(5.0)
    assert len(body["overflow_events"]) == 1
    assert body["overflow_events"][0]["kind"] == "overflow"
    assert body["overflow_events"][0]["resource"] == "iron_ingot"
    assert body["overflow_events"][0]["qty_overflow"] == pytest.approx(5.0)


def test_staffing_demand_counts_per_station(client):
    queue = [
        {"job_id": "a", "recipe_id": "iron_sword", "qty": 1, "station_kind": "forge"},
        {"job_id": "b", "recipe_id": "iron_sword", "qty": 1, "station_kind": "forge"},
        {
            "job_id": "c",
            "recipe_id": "grill_gull_meat",
            "qty": 1,
            "station_kind": "kiln",
        },
    ]
    resp = client.post(f"{BASE}/staffing-demand", json={"queue": queue})
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["demand"] == {"forge": 2, "kiln": 1}


def test_input_starvation_blocked_list(client):
    queue = [
        {"job_id": "j9", "recipe_id": "iron_sword", "qty": 3, "station_kind": "forge"},
        {
            "job_id": "j10",
            "recipe_id": "grill_gull_meat",
            "qty": 1,
            "station_kind": "kiln",
        },
    ]
    resp = client.post(
        f"{BASE}/input-starvation",
        json={
            "queue": queue,
            "stores": {"iron_ore": {"qty": 1}, "gull_meat": {"qty": 5}},
            "recipes": {
                "iron_sword": {"inputs": {"iron_ore": 2}},
                "grill_gull_meat": {"inputs": {"gull_meat": 1}},
            },
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    # Only the shortfall job is listed; the sufficiently-supplied job
    # (j10) is omitted from the blocked list.
    assert body["blocked_count"] == 1
    assert len(body["blocked"]) == 1
    blocked = body["blocked"][0]
    assert blocked["job_id"] == "j9"
    assert blocked["blocked"] is True
    reason = blocked["reasons"][0]
    assert reason["reason"] == "insufficient_input"
    assert reason["item"] == "iron_ore"
    assert reason["required"] == pytest.approx(6.0)
    assert reason["available"] == pytest.approx(1.0)
    assert reason["shortfall"] == pytest.approx(5.0)


def test_flag_off_503(client, monkeypatch):
    monkeypatch.setenv("GAME_ENGINE_ENABLED", "0")
    resp = client.post(f"{BASE}/queue-enqueue", json={"queue": [], "job": JOB})
    assert resp.status_code == 503
    assert "disabled" in resp.json()["detail"]["error"].lower()


def test_bad_job_shape_400_typed_field(client):
    # Job dict missing recipe_id / qty / station_kind.
    resp = client.post(
        f"{BASE}/queue-enqueue",
        json={"queue": [], "job": {"job_id": "bad"}},
    )
    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert detail["details"]["field"] == "job"
    assert detail["details"]["foundation_error"]
