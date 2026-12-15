"""L2-ROUTES-12 route tests: farming F3 work orders (EXP-P2-51).

Builds a local app mounting ONLY the mechanics router at
``/api/v1/game-engine/mechanics`` (the shared conftest mounts the
terraforge router; this module shadows the ``app``/``client`` fixtures
locally — the test_traversal_wrap_routes pattern). Flag-on comes from
the conftest autouse fixture (``GAME_ENGINE_ENABLED=1``).

Rows (verified verbatim as-read in
``mechanics/farming/service_api.py``, EXP-P2-51): 2 methods on the
existing ``farming`` segment — ``advance-work-order`` /
``tick-work-orders`` over ``FarmingMechanicsService``, bound to
``AdvanceWorkOrderRequest`` / ``TickWorkOrdersRequest``. The router
loop convention as-read is ``/<segment>/<method_name with "-" for "_">``
(no segment in ``_ROUTE_TABLE`` carries a ``/``), so the work-order
resource words land in the method half: ``/farming/advance-work-order``,
not a ``/farming/work-orders/advance`` sub-segment — matching the
EXP-P2-51 proposed follow-up path
``POST /api/v1/game-engine/mechanics/farming/{advance-work-order,tick-work-orders}``.
Live imported count measured 2026-12-15: 250 routes total
(248 before this slice + 2), pinned in ``test_mechanics_routes``.

Collision audit (as-read): the pre-existing farming rows already
occupy ``/farming/tick-day`` / ``harvest`` / ``growth-factor``; the 2
new kebab paths are disjoint from them. No path collisions; no
duplicate routes registered.

Singleton decision (evidence-based): ``farming`` stays per-request
and deliberately does NOT join ``_STATEFUL_SEGMENTS``.
``FarmingMechanicsService`` defines no ``__init__`` and no method
assigns instance state (only the static ``_run`` logging helper uses
``self``); ``tick_day``/``harvest`` build a fresh ``FarmSim`` per call
and the work-order methods deep-copy the caller's order/plot/crops
dicts, build their ``FarmSim`` inside the once-at-completion effect,
and return fresh order/plot dicts — the caller threads the returned
dicts between POSTs (proven by the continuity tests below, each POST
a fresh service instance).
"""

from __future__ import annotations

import copy
from collections.abc import Generator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

BASE = "/api/v1/game-engine/mechanics"
NEW_PATHS = (
    "/farming/advance-work-order",
    "/farming/tick-work-orders",
)
# Pre-existing farming paths the new rows must not shadow.
EXISTING_FARMING_PATHS = (
    "/farming/tick-day",
    "/farming/harvest",
    "/farming/growth-factor",
)


def _crop_dict() -> dict:
    # Same hand-derived crop as the EXP-P2-51 service suite (_crop):
    # base_yield 100, no nutrient draw / daily water. Bands as JSON lists.
    return {
        "id": "wheat",
        "growth_days": 10,
        "base_yield": 100.0,
        "moisture_band": [0.2, 0.8],
        "temp_band": [10.0, 30.0],
        "light_need": 0.8,
        "nutrient_draw": 0.0,
        "nutrient_need": 0.5,
        "water_per_day": 0.0,
        "family": "cereal",
    }


def _ready_plot_dict(**over) -> dict:
    # PlotState.to_dict()-shaped partial (defaults fill the rest):
    # ready wheat at progress 1.0 (the EXP-P2-51 _ready_plot_dict).
    plot = {
        "crop_id": "wheat",
        "progress": 1.0,
        "moisture": 0.5,
        "nutrient": 0.5,
        "pest_load": 0.4,
    }
    plot.update(over)
    return plot


def _order(order_id="o1", plot_id="p1", task="harvest", duration=1.0, **over) -> dict:
    # Canonical WorkOrder dict (make_work_order shape, spec §1.3).
    order = {
        "order_id": order_id,
        "plot_id": plot_id,
        "task": task,
        "duration": duration,
        "progress": 0.0,
        "status": "queued",
        "assignee_agent_id": None,
    }
    order.update(over)
    return order


@pytest.fixture()
def app() -> FastAPI:
    from app.modules.game_engine.routes.mechanics_router import router

    application = FastAPI()
    application.include_router(router, prefix=BASE)
    return application


@pytest.fixture()
def client(app: FastAPI) -> Generator[TestClient, None, None]:
    with TestClient(app) as c:
        yield c


def test_farming_work_orders_registered_counts_and_no_collisions(app: FastAPI):
    from app.modules.game_engine.routes.mechanics_router import (
        _STATEFUL_SEGMENTS,
        router,
    )

    post_paths = [r.path for r in router.routes if "POST" in (r.methods or set())]
    paths = set(post_paths)
    # Measured live total (248 pre-slice + 2) and no duplicate registration.
    assert len(post_paths) == 250 == len(router.routes)
    assert len(paths) == len(post_paths)
    for path in NEW_PATHS:
        assert path in paths
    # Segment total: 3 pre-existing tick-day/harvest/growth-factor + 2 work-order rows.
    assert len([p for p in paths if p.startswith("/farming/")]) == 5
    # Collision audit: existing farming paths intact and disjoint.
    for path in EXISTING_FARMING_PATHS:
        assert path in paths
    assert not (set(NEW_PATHS) & set(EXISTING_FARMING_PATHS))
    # Singleton decision: stateless / dict-threaded work orders.
    assert "farming" not in _STATEFUL_SEGMENTS


def test_advance_work_order_threaded_continuity_harvest_once(client):
    # Seeded ready plot + harvest order of duration 2.0: completes in
    # exactly duration/dt = 2 ticks at dt=1.0, effect applied once.
    order = _order(task="harvest", duration=2.0, assignee_agent_id="agent-7")
    # make_work_order with an assignee starts "active"; mirror that shape.
    order["status"] = "active"
    plot = _ready_plot_dict()
    snapshot = copy.deepcopy((order, plot))

    first = client.post(
        f"{BASE}/farming/advance-work-order",
        json={"order": order, "dt": 1.0, "plot": plot, "crops": [_crop_dict()]},
    )
    assert first.status_code == 200
    first_body = first.json()
    assert first_body["status"] == "ok"
    assert first_body["completed"] is False
    assert first_body["order"]["progress"] == 0.5
    assert first_body["order"]["status"] == "active"
    assert first_body["effect"] is None
    assert first_body["events"] == []
    assert first_body["plot"]["crop_id"] == "wheat"
    assert first_body["plot"]["progress"] == 1.0
    assert (order, plot) == snapshot  # caller dicts untouched

    # Thread the RETURNED order/plot (no server state held — farming is
    # per-request): second tick completes and harvests exactly once.
    # No recorded growth ticks -> quality 1.0 -> full base yield 100.0.
    second = client.post(
        f"{BASE}/farming/advance-work-order",
        json={
            "order": first_body["order"],
            "dt": 1.0,
            "plot": first_body["plot"],
            "crops": [_crop_dict()],
        },
    )
    assert second.status_code == 200
    second_body = second.json()
    assert second_body["status"] == "ok"
    assert second_body["completed"] is True
    assert second_body["order"]["progress"] == 1.0
    assert second_body["order"]["status"] == "completed"
    assert second_body["effect"]["task"] == "harvest"
    assert second_body["effect"]["yield_qty"] == 100.0
    assert second_body["effect"]["quality"] == 1.0
    assert second_body["effect"]["crop_id"] == "wheat"
    assert len(second_body["events"]) == 1
    assert second_body["events"][0]["kind"] == "completed"
    assert second_body["events"][0]["order_id"] == "o1"
    assert second_body["events"][0]["effect"] == second_body["effect"]
    # Growth removed exactly once: plot cleared for the next cycle.
    assert second_body["plot"]["crop_id"] is None
    assert second_body["plot"]["progress"] == 0.0

    # A completed order re-advanced returns unchanged with no effect —
    # the harvest never re-applies (and never raises on the cleared plot).
    third = client.post(
        f"{BASE}/farming/advance-work-order",
        json={
            "order": second_body["order"],
            "dt": 1.0,
            "plot": second_body["plot"],
            "crops": [_crop_dict()],
        },
    )
    assert third.status_code == 200
    third_body = third.json()
    assert third_body["completed"] is True
    assert third_body["order"] == second_body["order"]
    assert third_body["events"] == []
    assert third_body["effect"] is None
    assert third_body["plot"]["crop_id"] is None


def test_tick_work_orders_threaded_continuity_effects_once(client):
    # Batch from the EXP-P2-51 suite: water completes at dt=1.0
    # (moisture 0.3 + WORKER_WATER_AMOUNT 0.10 = 0.4), tend (duration
    # 2.0) is still active; threading the returned dicts completes
    # tend (pest 0.4 - 0.05 = 0.35) without re-watering.
    orders = [
        _order("o1", "p1", "water", 1.0),
        _order("o2", "p2", "tend", 2.0),
    ]
    plots = {
        "p1": _ready_plot_dict(moisture=0.3),
        "p2": _ready_plot_dict(pest_load=0.4),
    }

    first = client.post(
        f"{BASE}/farming/tick-work-orders",
        json={"orders": orders, "dt": 1.0, "plots": plots, "crops": [_crop_dict()]},
    )
    assert first.status_code == 200
    first_body = first.json()
    assert first_body["status"] == "ok"
    assert [o["status"] for o in first_body["orders"]] == ["completed", "active"]
    assert first_body["orders"][1]["progress"] == 0.5
    assert [e["order_id"] for e in first_body["events"]] == ["o1"]
    assert first_body["effects"][0] == {
        "task": "water",
        "moisture": pytest.approx(0.4),
    }
    assert first_body["effects"][1] is None
    assert first_body["plots"]["p1"]["moisture"] == pytest.approx(0.4)
    assert first_body["plots"]["p2"]["pest_load"] == 0.4  # tend not complete yet

    second = client.post(
        f"{BASE}/farming/tick-work-orders",
        json={
            "orders": first_body["orders"],
            "dt": 1.0,
            "plots": first_body["plots"],
            "crops": [_crop_dict()],
        },
    )
    assert second.status_code == 200
    second_body = second.json()
    assert second_body["status"] == "ok"
    assert [o["status"] for o in second_body["orders"]] == ["completed", "completed"]
    assert [e["order_id"] for e in second_body["events"]] == ["o2"]
    # Terminal water order: no second effect. Tend applies once.
    assert second_body["effects"][0] is None
    assert second_body["effects"][1]["task"] == "tend"
    assert second_body["effects"][1]["pest_load"] == pytest.approx(0.35)
    assert second_body["plots"]["p1"]["moisture"] == pytest.approx(0.4)
    assert second_body["plots"]["p2"]["pest_load"] == pytest.approx(0.35)


def test_flag_off_503_shape(client, monkeypatch):
    # GAME_MECHANICS_FARMING_ENABLED is parent-chained to the
    # GAME_ENGINE_ENABLED master (as-read in service_api.py): master
    # off -> the farming service raises FeatureDisabledError naming
    # the farming sub-flag -> router 503 {"error", "details": {"flag"}}.
    monkeypatch.setenv("GAME_ENGINE_ENABLED", "0")

    advance = client.post(
        f"{BASE}/farming/advance-work-order",
        json={"order": _order(task="harvest"), "dt": 1.0, "plot": _ready_plot_dict()},
    )
    assert advance.status_code == 503
    advance_detail = advance.json()["detail"]
    assert (
        advance_detail["error"]
        == "TerraForge feature GAME_MECHANICS_FARMING_ENABLED is disabled"
    )
    assert advance_detail["details"] == {"flag": "GAME_MECHANICS_FARMING_ENABLED"}

    tick = client.post(
        f"{BASE}/farming/tick-work-orders",
        json={
            "orders": [_order(task="water")],
            "dt": 1.0,
            "plots": {"p1": _ready_plot_dict()},
        },
    )
    assert tick.status_code == 503
    tick_detail = tick.json()["detail"]
    assert tick_detail["error"] == advance_detail["error"]
    assert tick_detail["details"] == {"flag": "GAME_MECHANICS_FARMING_ENABLED"}


def test_tick_work_orders_unknown_plot_400_typed(client):
    # Every order's plot_id must be present when plots is supplied:
    # typed 400, field "plots", naming the missing plot_id (pure-layer
    # details preserved through the service facade).
    resp = client.post(
        f"{BASE}/farming/tick-work-orders",
        json={
            "orders": [_order("o1", "ghost", "water", 1.0)],
            "dt": 1.0,
            "plots": {"p1": _ready_plot_dict()},
            "crops": [_crop_dict()],
        },
    )
    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert "ghost" in detail["error"]
    assert detail["details"]["field"] == "plots"
    assert detail["details"]["plot_id"] == "ghost"
