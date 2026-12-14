"""INT-3h vehicles mechanics routes: create/step/apply-damage facade.

Builds a minimal app mounting ONLY the mechanics router at
``/api/v1/game-engine/mechanics`` (the shared conftest mounts the
terraforge router; this module shadows the ``app``/``client`` fixtures
locally — the ``test_mechanics_routes`` pattern). Flag-on comes from
the conftest autouse fixture (``GAME_ENGINE_ENABLED=1``).

The load-bearing test is continuity: ``FixedStepVehicle`` is
instance-stateful, so the router holds ``vehicles`` in
``_STATEFUL_SEGMENTS`` (module-level singleton, INT-3g discipline) —
a ``step_vehicle`` after ``create_vehicle`` across two HTTP calls
must find the created vehicle, and a second step must continue from
the first step's state. Vehicle *customization* routes are untouched
and stay on ``customization_router`` (regression-run separately).
"""

from __future__ import annotations

import uuid
from collections.abc import Generator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

BASE = "/api/v1/game-engine/mechanics"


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


def _vid() -> str:
    return f"int3h-veh-{uuid.uuid4().hex[:8]}"


def test_vehicles_routes_registered_count_152(app: FastAPI):
    from app.modules.game_engine.routes.mechanics_router import _ROUTE_TABLE, router

    post_routes = [r for r in router.routes if "POST" in (r.methods or set())]
    # Actual count asserted from the imported router: 149 pre-INT-3h
    # (+3 vehicles rows = create-vehicle / step-vehicle / apply-damage).
    assert len(_ROUTE_TABLE) == 152
    assert len(post_routes) == 152
    assert len(router.routes) == 152
    paths = {r.path for r in router.routes}
    for path in (
        "/vehicles/create-vehicle",
        "/vehicles/step-vehicle",
        "/vehicles/apply-damage",
    ):
        assert path in paths


def test_create_then_step_continues_state_across_http_calls(client):
    vid = _vid()
    created = client.post(
        f"{BASE}/vehicles/create-vehicle",
        json={"vehicle_id": vid, "handling": "simcade"},
    )
    assert created.status_code == 200
    body = created.json()
    assert body["status"] == "ok" and body["vehicle_id"] == vid
    assert body["state"]["x"] == 0.0 and body["state"]["speed"] == 0.0

    # Key continuity proof: a per-request service instance would have
    # no registry entry for vid and would 400 here.
    first = client.post(
        f"{BASE}/vehicles/step-vehicle",
        json={"vehicle_id": vid, "dt": 0.5, "inputs": {"throttle": 1.0}},
    )
    assert first.status_code == 200
    state1 = first.json()["state"]
    assert state1["speed"] > 0.0
    assert state1["x"] > 0.0
    assert state1["telemetry"]["speed_mps"] == pytest.approx(state1["speed"])

    # Second step continues from the first step's state on the same
    # instance (pose/speed keep advancing; a fresh instance at the
    # origin would restart from x=0/speed=0).
    second = client.post(
        f"{BASE}/vehicles/step-vehicle",
        json={"vehicle_id": vid, "dt": 0.5, "inputs": {"throttle": 1.0}},
    )
    assert second.status_code == 200
    state2 = second.json()["state"]
    assert state2["x"] > state1["x"]
    assert state2["speed"] > 0.0

    # Duplicate create is refused, never silently replacing state.
    dupe = client.post(f"{BASE}/vehicles/create-vehicle", json={"vehicle_id": vid})
    assert dupe.status_code == 400

    # A vehicle that was never created still gets the typed 400 — the
    # singleton genuinely holds state rather than fabricating vehicles.
    ghost = client.post(
        f"{BASE}/vehicles/step-vehicle",
        json={"vehicle_id": f"{vid}-ghost", "dt": 0.1, "inputs": {"throttle": 1.0}},
    )
    assert ghost.status_code == 400


def test_apply_damage_zone_then_step_unaffected_shape(client):
    vid = _vid()
    created = client.post(f"{BASE}/vehicles/create-vehicle", json={"vehicle_id": vid})
    assert created.status_code == 200

    # 5000 N s at impulse_per_hp=500 -> 10 hp off the 60 hp front zone.
    damaged = client.post(
        f"{BASE}/vehicles/apply-damage",
        json={"vehicle_id": vid, "zone_id": "front", "impulse": 5000.0},
    )
    assert damaged.status_code == 200
    body = damaged.json()
    assert body["damage"]["zone_id"] == "front"
    assert body["damage"]["hp_before"] == pytest.approx(60.0)
    assert body["damage"]["hp_after"] == pytest.approx(50.0)
    assert body["damage"]["vehicle_destroyed"] is False
    # Front damage bends steering geometry (foundation rule).
    assert body["mechanical_state"]["steering_multiplier"] < 1.0

    # The damage model is attached to the controller: stepping after
    # damage still works and reports the reduced steering multiplier.
    stepped = client.post(
        f"{BASE}/vehicles/step-vehicle",
        json={"vehicle_id": vid, "dt": 0.25, "inputs": {"throttle": 1.0}},
    )
    assert stepped.status_code == 200
    assert stepped.json()["state"]["speed"] > 0.0
    assert stepped.json()["state"]["telemetry"]["steering_multiplier"] < 1.0

    unknown_zone = client.post(
        f"{BASE}/vehicles/apply-damage",
        json={"vehicle_id": vid, "zone_id": "warp_drive", "impulse": 100.0},
    )
    assert unknown_zone.status_code == 400


def test_vehicles_flag_off_503(client, monkeypatch):
    monkeypatch.setenv("GAME_ENGINE_ENABLED", "0")
    resp = client.post(f"{BASE}/vehicles/create-vehicle", json={"vehicle_id": _vid()})
    assert resp.status_code == 503
    assert "disabled" in resp.json()["detail"]["error"].lower()
