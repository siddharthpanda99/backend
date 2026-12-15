"""L2-ROUTES-13 route tests: combat melee sequence simulation (EXP-P2-52).

Builds a local app mounting ONLY the mechanics router at
``/api/v1/game-engine/mechanics`` (the shared conftest mounts the
terraforge router; this module shadows the ``app``/``client`` fixtures
locally — the test_farming_work_order_routes pattern). Flag-on comes
from the conftest autouse fixture (``GAME_ENGINE_ENABLED=1``).

Row (verified verbatim as-read in ``mechanics/combat/service_api.py``,
EXP-P2-52): 1 method on the existing ``combat`` segment —
``melee_sequence_simulation`` over ``CombatMechanicsService``, bound
to ``MeleeSequenceRequest`` (``melee_def`` / ``combo_id`` / ``inputs`` /
``poise_broken_ordinals`` / ``tenant_id`` — every field accepted by the
service signature). The router loop convention as-read is
``/<segment>/<method_name with "-" for "_">``, so the effective path
is ``/combat/melee-sequence-simulation``.
Live imported count measured 2026-12-15: 251 routes total
(250 before this slice + 1), pinned in ``test_mechanics_routes``.

Collision audit (as-read): the pre-existing combat rows occupy the
21 paths in ``EXISTING_COMBAT_PATHS`` (the original 20 plus
``martial-economy-hud`` from L2-ROUTES-05); the new kebab path is
disjoint from all of them. No path collisions; no duplicate routes
registered.

Singleton decision (evidence-based, reusing the L2-ROUTES-03/05
verdict): ``combat`` stays per-request and deliberately does NOT
join ``_STATEFUL_SEGMENTS``. ``CombatMechanicsService`` defines no
``__init__`` and no method assigns instance state (only the static
``_run`` logging helper uses ``self``); ``melee_sequence_simulation``
does not differ in any state respect — it resolves the combo fresh
per call (catalogue id or caller ``melee_def`` dict) and plays the
caller's timestamped press rows through the pure simulation,
returning the executed-step timeline / dropped presses fresh. The
continuity test pins this: each POST is a fresh service instance,
so an identical repeat returns an identical body and a later
opener-only POST carries no chained state over from an earlier one.
"""

from __future__ import annotations

import copy
from collections.abc import Generator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

BASE = "/api/v1/game-engine/mechanics"
NEW_PATH = "/combat/melee-sequence-simulation"
# Pre-existing combat paths the new row must not shadow (20 original
# rows + martial-economy-hud, L2-ROUTES-05).
EXISTING_COMBAT_PATHS = (
    "/combat/resolve-weapon-hit",
    "/combat/resolve-martial-hit",
    "/combat/decode-sequence",
    "/combat/finish-transition",
    "/combat/apply-gore-damage",
    "/combat/evaluate-brutality",
    "/combat/evaluate-brutalities",
    "/combat/brutality-gate",
    "/combat/finisher-gore-gate",
    "/combat/finisher-cosmetic-pack",
    "/combat/gated-finish-check",
    "/combat/fatal-blow-spend-result",
    "/combat/fatal-blow-gain",
    "/combat/fatal-blow-try-spend",
    "/combat/tag-call-assist",
    "/combat/tag-resolve-tag",
    "/combat/tag-assist-cooldown-remaining",
    "/combat/input-buffer-push",
    "/combat/input-buffer-drain",
    "/combat/input-buffer-flush",
    "/combat/martial-economy-hud",
)

# Hand-derived knife anchors (EXP-WPN-04 catalogue, same numbers as
# the EXP-P2-52 service suite): step totals 280/260/420 ms, damage
# 12/14/22, poise 4/5/10, hitstop 8/10/16; step-0 buffer window
# [130, 280), step-1 window relative [110, 260).
_KNIFE_FULL_CHAIN = {
    "combo_id": "knife",
    "inputs": [
        {"at_ms": 0.0},
        {"at_ms": 200.0},
        {"at_ms": 450.0},
        {"at_ms": 900.0},
    ],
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


def test_melee_sequence_registered_counts_and_no_collisions(app: FastAPI):
    from app.modules.game_engine.routes.mechanics_router import (
        _STATEFUL_SEGMENTS,
        router,
    )

    post_paths = [r.path for r in router.routes if "POST" in (r.methods or set())]
    paths = set(post_paths)
    # Measured live total (250 pre-slice + 1) and no duplicate registration.
    assert len(post_paths) == 251 == len(router.routes)
    assert len(paths) == len(post_paths)
    assert NEW_PATH in paths
    # Segment total: 21 pre-existing combat rows + 1 melee-sequence row.
    assert len([p for p in paths if p.startswith("/combat/")]) == 22
    # Collision audit: existing combat paths intact and disjoint.
    for path in EXISTING_COMBAT_PATHS:
        assert path in paths
    assert NEW_PATH not in EXISTING_COMBAT_PATHS
    # Singleton decision: stateless — L2-ROUTES-03/05 verdict reused.
    assert "combat" not in _STATEFUL_SEGMENTS


def test_knife_sequence_continuity_executed_steps_and_drops(client):
    # Presses 0/200/450 chain the full knife string (200 is inside
    # step 0's [130, 280) buffer window -> step 1 starts at its end
    # 280; 450 is inside step 1's absolute [390, 540) window ->
    # step 2 starts at 540); the 900 press lands during the final
    # step with nowhere to chain and drops as combo_complete.
    payload = copy.deepcopy(_KNIFE_FULL_CHAIN)
    snapshot = copy.deepcopy(payload)

    first = client.post(f"{BASE}{NEW_PATH}", json=payload)
    assert first.status_code == 200
    body = first.json()
    assert payload == snapshot  # caller dict untouched
    assert body["status"] == "ok"
    assert body["combo_id"] == "knife"
    steps = body["executed_steps"]
    assert [s["combo_index"] for s in steps] == [0, 1, 2]
    assert [(s["start_ms"], s["end_ms"]) for s in steps] == [
        (0.0, 280.0),
        (280.0, 540.0),
        (540.0, 960.0),
    ]
    assert (steps[0]["active_start_ms"], steps[0]["active_end_ms"]) == (80.0, 140.0)
    assert (steps[1]["active_start_ms"], steps[1]["active_end_ms"]) == (350.0, 410.0)
    assert (steps[2]["active_start_ms"], steps[2]["active_end_ms"]) == (660.0, 740.0)
    assert [s["damage"] for s in steps] == [12.0, 14.0, 22.0]
    assert body["executed_count"] == 3
    assert body["strings_started"] == 1
    assert body["total_damage"] == 48.0
    assert body["total_poise_damage"] == 19.0
    assert body["end_ms"] == 960.0
    assert body["span_ms"] == 960.0
    assert body["armour_spans"] == []
    assert body["dropped_inputs"] == [
        {"at_ms": 900.0, "step_index": 2, "reason": "combo_complete"}
    ]
    assert body["dropped_count"] == 1

    # Stateless continuity: an identical repeat POST (a fresh service
    # instance per request) returns an identical body — no server-side
    # timeline state is held between calls.
    repeat = client.post(f"{BASE}{NEW_PATH}", json=copy.deepcopy(_KNIFE_FULL_CHAIN))
    assert repeat.status_code == 200
    assert repeat.json() == body

    # An opener-only POST after the full chain opens a fresh string
    # and executes exactly one step — nothing chains over from the
    # previous POST.
    opener = client.post(
        f"{BASE}{NEW_PATH}",
        json={"combo_id": "knife", "inputs": [{"at_ms": 0.0}]},
    )
    assert opener.status_code == 200
    opener_body = opener.json()
    assert opener_body["status"] == "ok"
    assert opener_body["executed_count"] == 1
    assert opener_body["strings_started"] == 1
    assert opener_body["total_damage"] == 12.0
    assert opener_body["end_ms"] == 280.0
    assert opener_body["dropped_inputs"] == []


def test_flag_off_503_typed(client, monkeypatch):
    monkeypatch.setenv("GAME_ENGINE_ENABLED", "0")
    resp = client.post(f"{BASE}{NEW_PATH}", json=copy.deepcopy(_KNIFE_FULL_CHAIN))
    assert resp.status_code == 503
    detail = resp.json()["detail"]
    assert detail["error"] == "TerraForge feature GAME_ENGINE_ENABLED is disabled"
    assert detail["details"] == {"flag": "GAME_ENGINE_ENABLED"}


def test_bad_input_400_typed(client):
    # Decreasing press timestamps -> typed 400, field-tagged inputs
    # (foundation ValueError preserved through the service facade).
    decreasing = client.post(
        f"{BASE}{NEW_PATH}",
        json={
            "combo_id": "knife",
            "inputs": [{"at_ms": 100.0}, {"at_ms": 50.0}],
        },
    )
    assert decreasing.status_code == 400
    detail = decreasing.json()["detail"]
    assert "non-decreasing" in detail["error"]
    assert detail["details"]["field"] == "inputs"
    assert detail["details"]["foundation_error"] == "ValueError"

    # Unknown catalogue combo -> typed 400, field-tagged melee_def.
    unknown = client.post(
        f"{BASE}{NEW_PATH}",
        json={"combo_id": "katana", "inputs": [{"at_ms": 0.0}]},
    )
    assert unknown.status_code == 400
    unknown_detail = unknown.json()["detail"]
    assert "katana" in unknown_detail["error"]
    assert unknown_detail["details"]["field"] == "melee_def"
    assert unknown_detail["details"]["foundation_error"] == "ValueError"
