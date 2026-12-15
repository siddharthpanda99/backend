"""L2-ROUTES-11 route tests: traversal wrap-point rope shortening.

Builds a local app mounting ONLY the mechanics router at
``/api/v1/game-engine/mechanics`` (the shared conftest mounts the
terraforge router; this module shadows the ``app``/``client`` fixtures
locally — the test_l2_routes08 pattern). Flag-on comes from the
conftest autouse fixture (``GAME_ENGINE_ENABLED=1``).

Rows (verified verbatim as-read in
``mechanics/traversal/service_api.py``, L2-EXPOSE-06): 6 methods on
the existing ``traversal`` segment — ``wrap-rope`` /
``step-wrapped-swing`` / ``unwrap-rope`` / ``effective-rope`` /
``rope-path`` / ``validate-wrap`` over
``expansions2`` (EXP-TRAV-04), bound to ``WrapRopeRequest`` /
``StepWrappedSwingRequest`` / ``UnwrapRopeRequest`` /
``EffectiveRopeRequest`` / ``RopePathRequest`` /
``ValidateWrapRequest``. Live imported count measured 2026-12-15:
248 routes total (242 before this slice + 6), pinned in
``test_mechanics_routes``.

Collision audit (as-read): the pre-existing traversal rows already
occupy ``/traversal/step-swing`` / ``stamina-op`` / ``climb-step`` /
``glide-step``; the 6 new kebab paths are disjoint from them
(``step-wrapped-swing`` does not shadow ``step-swing``). No path
collisions; no duplicate routes registered.

Singleton decision (evidence-based): ``traversal`` stays per-request
and deliberately does NOT join ``_STATEFUL_SEGMENTS``.
``TraversalMechanicsService`` defines no ``__init__`` and no method
assigns instance state (only the static ``_run`` logging helper uses
``self``); rope state is a plain dict threaded by the caller between
POSTs — ``wrap_rope`` / ``step_wrapped_swing`` return the new state
to feed back next tick and ``unwrap_rope`` restores the anchor/total.
"""

from __future__ import annotations

import copy
from collections.abc import Generator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

BASE = "/api/v1/game-engine/mechanics"
NEW_PATHS = (
    "/traversal/wrap-rope",
    "/traversal/step-wrapped-swing",
    "/traversal/unwrap-rope",
    "/traversal/effective-rope",
    "/traversal/rope-path",
    "/traversal/validate-wrap",
)
# Pre-existing traversal paths the new rows must not shadow.
EXISTING_TRAVERSAL_PATHS = (
    "/traversal/step-swing",
    "/traversal/stamina-op",
    "/traversal/climb-step",
    "/traversal/glide-step",
)


def _axis_state() -> dict:
    # A=(0,10,0) body B=(0,0,0), rope 12 (slack straight-line); corner
    # (0,5,0) splits it 5 + 7 (same hand anchor as the L2-EXPOSE-06
    # service suite).
    return {
        "state": "SWING",
        "pos": [0.0, 0.0, 0.0],
        "velocity": [5.0, 0.0, 0.0],
        "anchor": [0.0, 10.0, 0.0],
        "rope_len": 12.0,
    }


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


def test_traversal_wrap_registered_counts_and_no_collisions(app: FastAPI):
    from app.modules.game_engine.routes.mechanics_router import (
        _STATEFUL_SEGMENTS,
        router,
    )

    post_paths = [r.path for r in router.routes if "POST" in (r.methods or set())]
    paths = set(post_paths)
    # Measured live total (242 pre-slice + 6) and no duplicate registration.
    assert len(post_paths) == 248 == len(router.routes)
    assert len(paths) == len(post_paths)
    for path in NEW_PATHS:
        assert path in paths
    # Segment total: 4 pre-existing swing/stamina/climb/glide + 6 wrap rows.
    assert len([p for p in paths if p.startswith("/traversal/")]) == 10
    # Collision audit: existing traversal paths intact and disjoint.
    for path in EXISTING_TRAVERSAL_PATHS:
        assert path in paths
    assert not (set(NEW_PATHS) & set(EXISTING_TRAVERSAL_PATHS))
    # Singleton decision: stateless / dict-threaded rope state.
    assert "traversal" not in _STATEFUL_SEGMENTS


def test_wrap_step_effective_threaded_continuity(client):
    state = _axis_state()
    snapshot = copy.deepcopy(state)

    # Unwrapped baseline: effective pivot is the anchor, total length.
    base_eff = client.post(f"{BASE}/traversal/effective-rope", json={"state": state})
    assert base_eff.status_code == 200
    base_body = base_eff.json()
    assert base_body["status"] == "ok"
    assert base_body["wrapped"] is False
    assert base_body["pivot"] == [0.0, 10.0, 0.0]
    assert base_body["length_m"] == pytest.approx(12.0)
    assert base_body["total_len_m"] == pytest.approx(12.0)

    # Wrap: corner splits the 12 m rope 5 (anchor->corner) + 7 (free).
    wrapped_resp = client.post(
        f"{BASE}/traversal/wrap-rope",
        json={"state": state, "corner": [0.0, 5.0, 0.0]},
    )
    assert wrapped_resp.status_code == 200
    wrapped_body = wrapped_resp.json()
    assert wrapped_body["status"] == "ok"
    wrapped = wrapped_body["state"]
    assert wrapped["wrap_point"] == [0.0, 5.0, 0.0]
    assert wrapped["wrapped_len_m"] == pytest.approx(5.0)
    assert wrapped["effective_len_m"] == pytest.approx(7.0)
    assert wrapped["wrapped_len_m"] + wrapped["effective_len_m"] == pytest.approx(
        wrapped["rope_len"]
    )
    assert wrapped["anchor"] == [0.0, 10.0, 0.0]  # anchor never slides
    assert wrapped["rope_len"] == pytest.approx(12.0)
    assert wrapped["wrap_steps"] == 0
    assert state == snapshot  # caller dict untouched

    # Step threading the RETURNED wrapped state (no server state held):
    # gravity 0 keeps the split; wrap_steps advances to 1.
    stepped_resp = client.post(
        f"{BASE}/traversal/step-wrapped-swing",
        json={"state": wrapped, "dt": 0.05, "params": {"gravity": 0.0}},
    )
    assert stepped_resp.status_code == 200
    stepped_body = stepped_resp.json()
    assert stepped_body["status"] == "ok"
    stepped = stepped_body["state"]
    assert stepped["wrap_point"] == [0.0, 5.0, 0.0]
    assert stepped["wrap_steps"] == 1
    assert stepped["wrapped_len_m"] == pytest.approx(5.0)
    assert stepped["effective_len_m"] == pytest.approx(7.0)
    assert stepped["wrapped_len_m"] + stepped["effective_len_m"] == pytest.approx(
        stepped["rope_len"]
    )

    # Effective threading the RETURNED stepped state: pivot is now the
    # corner and the constraint sees only the 7 m free section.
    eff_resp = client.post(f"{BASE}/traversal/effective-rope", json={"state": stepped})
    assert eff_resp.status_code == 200
    eff_body = eff_resp.json()
    assert eff_body["status"] == "ok"
    assert eff_body["wrapped"] is True
    assert eff_body["pivot"] == [0.0, 5.0, 0.0]
    assert eff_body["length_m"] == pytest.approx(7.0)
    assert eff_body["wrapped_len_m"] == pytest.approx(5.0)
    assert eff_body["wrapped_len_m"] + eff_body["length_m"] == pytest.approx(
        eff_body["total_len_m"]
    )

    # Renderer polyline + audit over the same threaded state.
    path_resp = client.post(f"{BASE}/traversal/rope-path", json={"state": stepped})
    assert path_resp.status_code == 200
    path = path_resp.json()["path"]
    assert path[0] == [0.0, 10.0, 0.0]  # anchor
    assert path[1] == [0.0, 5.0, 0.0]  # corner
    assert path[2] == stepped["pos"]  # body
    assert len(path) == 3

    validate_resp = client.post(
        f"{BASE}/traversal/validate-wrap", json={"state": stepped}
    )
    assert validate_resp.status_code == 200
    validate_body = validate_resp.json()
    assert validate_body["status"] == "ok"
    assert validate_body["ok"] is True
    assert validate_body["wrapped"] is True
    assert validate_body["problems"] == []

    # Unwrap threading the stepped state restores anchor/total exactly.
    unwrapped_resp = client.post(
        f"{BASE}/traversal/unwrap-rope", json={"state": stepped}
    )
    assert unwrapped_resp.status_code == 200
    unwrapped_body = unwrapped_resp.json()
    assert unwrapped_body["status"] == "ok"
    unwrapped = unwrapped_body["state"]
    assert unwrapped["wrap_point"] is None
    assert unwrapped["anchor"] == [0.0, 10.0, 0.0]
    assert unwrapped["rope_len"] == pytest.approx(12.0)
    assert unwrapped["effective_len_m"] == pytest.approx(12.0)

    restored_resp = client.post(
        f"{BASE}/traversal/effective-rope", json={"state": unwrapped}
    )
    assert restored_resp.status_code == 200
    restored = restored_resp.json()
    assert restored["wrapped"] is False
    assert restored["pivot"] == [0.0, 10.0, 0.0]
    assert restored["length_m"] == pytest.approx(12.0)

    # Stateless proof: the wrap is deterministic over a fresh dict, and
    # the pre-wrap snapshot still reads unwrapped through the service.
    again = client.post(
        f"{BASE}/traversal/wrap-rope",
        json={"state": _axis_state(), "corner": [0.0, 5.0, 0.0]},
    )
    assert again.status_code == 200
    assert again.json()["state"] == wrapped


def test_flag_off_503_spots(client, monkeypatch):
    monkeypatch.setenv("GAME_ENGINE_ENABLED", "0")

    wrap = client.post(
        f"{BASE}/traversal/wrap-rope",
        json={"state": _axis_state(), "corner": [0.0, 5.0, 0.0]},
    )
    assert wrap.status_code == 503
    assert "disabled" in wrap.json()["detail"]["error"].lower()

    effective = client.post(
        f"{BASE}/traversal/effective-rope", json={"state": _axis_state()}
    )
    assert effective.status_code == 503
    assert "disabled" in effective.json()["detail"]["error"].lower()


def test_bad_state_400_typed_spots(client):
    # Unwrap of an unwrapped state -> typed 400, field-tagged wrap_point.
    unwrap = client.post(f"{BASE}/traversal/unwrap-rope", json={"state": _axis_state()})
    assert unwrap.status_code == 400
    unwrap_detail = unwrap.json()["detail"]
    assert unwrap_detail["details"]["field"] == "wrap_point"
    assert "not wrapped" in unwrap_detail["error"]

    # Off-segment corner -> typed 400, field-tagged corner, pure details kept.
    corner = client.post(
        f"{BASE}/traversal/wrap-rope",
        json={"state": _axis_state(), "corner": [0.0, 12.0, 0.0]},
    )
    assert corner.status_code == 400
    corner_details = corner.json()["detail"]["details"]
    assert corner_details["field"] == "corner"
    assert corner_details["off_segment_m"] == pytest.approx(2.0)
    assert corner_details["tolerance_m"] == pytest.approx(0.25)

    # Missing dt everywhere (arg / params / state) -> typed 400, field dt.
    wrapped = client.post(
        f"{BASE}/traversal/wrap-rope",
        json={"state": _axis_state(), "corner": [0.0, 5.0, 0.0]},
    )
    assert wrapped.status_code == 200
    step = client.post(
        f"{BASE}/traversal/step-wrapped-swing",
        json={"state": wrapped.json()["state"]},
    )
    assert step.status_code == 400
    step_detail = step.json()["detail"]
    assert step_detail["details"]["field"] == "dt"
    assert "dt" in step_detail["error"]
