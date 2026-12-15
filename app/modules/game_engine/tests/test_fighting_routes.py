"""Fighting route tests (L2-ROUTES-03): thin HTTP transport.

Builds a local app mounting ONLY the mechanics router at
``/api/v1/game-engine/mechanics`` (the shared conftest mounts the
terraforge router; this module shadows the ``app``/``client`` fixtures
locally — the test_stealth_nemesis_routes pattern). Flag-on comes from
the conftest autouse fixture (``GAME_ENGINE_ENABLED=1``).

Singleton decision (L2-ROUTES-03): ``combat`` is stateless and stays
per-request — ``CombatMechanicsService`` defines no ``__init__`` and no
method assigns instance state (verified as-read — the only ``self`` use
is the static ``_run`` logging helper), so ``combat`` is deliberately
*not* in ``_STATEFUL_SEGMENTS``. The Fatal Blow meter, extended tag
tracker and decoder input buffer are plain dicts rebuilt per call and
threaded by the caller between POSTs, which is exactly what the
continuity tests pin.
"""

from __future__ import annotations

from collections.abc import Generator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

BASE = "/api/v1/game-engine/mechanics"
# Segment naming as-read from the pre-existing combat rows
# (resolve-martial-hit etc.): POST /combat/<method-with-kebab>.
COMBAT_URLS = (
    "evaluate-brutality",
    "evaluate-brutalities",
    "brutality-gate",
    "finisher-gore-gate",
    "finisher-cosmetic-pack",
    "gated-finish-check",
    "fatal-blow-spend-result",
    "fatal-blow-gain",
    "fatal-blow-try-spend",
    "tag-call-assist",
    "tag-resolve-tag",
    "tag-assist-cooldown-remaining",
    "input-buffer-push",
    "input-buffer-drain",
    "input-buffer-flush",
)

_BRUTALITY = {
    "id": "b1",
    "killing_move_id": "kael.lunge_pierce",
    "conditions": [
        {"type": "distance", "value": "sweep"},
        {"type": "min_prior_hits", "value": 3},
        {"type": "final_round", "value": True},
    ],
    "gore_min_level": "low",
}
_CONTEXT = {
    "killing_move_id": "kael.lunge_pierce",
    "dist_m": 2.0,
    "prior_hits": 5,
    "is_final_round": True,
}
_FINISH..._HIGH = {
    "id": "f1",
    "inputs": ["F", "B"],
    "gore_min_level": "high",
    "distance_band": "close",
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


def test_fighting_routes_registered_and_counted(app: FastAPI):
    from app.modules.game_engine.routes.mechanics_router import (
        _STATEFUL_SEGMENTS,
        router,
    )

    paths = {r.path for r in router.routes if "POST" in (r.methods or set())}
    for suffix in COMBAT_URLS:
        assert f"/combat/{suffix}" in paths
    # Segment total: combat 5 pre-existing + 15 L2-ROUTES-03.
    # Full-router count (219) is pinned in test_mechanics_routes.
    assert len([p for p in paths if p.startswith("/combat/")]) == 20
    # Singleton decision: combat is stateless / threaded-dict, per-request.
    assert "combat" not in _STATEFUL_SEGMENTS


def test_fatal_blow_meter_gain_to_try_spend_http_continuity(client):
    # Threaded meter: gain 100 damage at cost 50 -> meter 40, the
    # returned meter_state is threaded into the next POST (no
    # server-side meter state).
    gained = client.post(
        f"{BASE}/combat/fatal-blow-gain",
        json={"meter_state": {"cost": 50.0}, "damage_dealt": 100.0},
    )
    assert gained.status_code == 200
    body = gained.json()
    assert body["status"] == "ok"
    assert body["meter"] == pytest.approx(40.0)
    state = body["meter_state"]
    assert state["meter"] == pytest.approx(40.0)
    assert state["spent_this_match"] is False

    # Refused spend (40 < 50) never spends; state threads unchanged.
    refused = client.post(
        f"{BASE}/combat/fatal-blow-try-spend",
        json={
            "meter_state": state,
            "hp_fraction": 0.1,
            "gore_settings": "high",
        },
    )
    assert refused.status_code == 200
    refused_body = refused.json()
    assert refused_body["result"]["reason"] == "insufficient_meter"
    assert refused_body["result"]["allowed"] is False
    state = refused_body["meter_state"]
    assert state["meter"] == pytest.approx(40.0)

    # Top up by 25 damage dealt -> meter 50, then the spend succeeds
    # and the threaded state records the spend.
    topped = client.post(
        f"{BASE}/combat/fatal-blow-gain",
        json={"meter_state": state, "damage_dealt": 25.0},
    )
    assert topped.status_code == 200
    assert topped.json()["meter"] == pytest.approx(50.0)
    state = topped.json()["meter_state"]

    spent = client.post(
        f"{BASE}/combat/fatal-blow-try-spend",
        json={
            "meter_state": state,
            "hp_current": 29.0,
            "hp_max": 100.0,
            "gore_settings": "high",
        },
    )
    assert spent.status_code == 200
    spent_body = spent.json()
    assert spent_body["result"]["allowed"] is True
    assert spent_body["meter_state"]["meter"] == 0.0
    assert spent_body["meter_state"]["spent_this_match"] is True


def test_input_buffer_push_to_drain_http_continuity(client):
    # Push F then B, threading the returned buffer dict into the next
    # POST (no server-side buffer state).
    first = client.post(
        f"{BASE}/combat/input-buffer-push",
        json={
            "buffer": {"window_ms": 150.0},
            "token": "F",
            "timestamp_ms": 0.0,
        },
    )
    assert first.status_code == 200
    assert first.json()["buffered_tokens"] == ["F"]

    second = client.post(
        f"{BASE}/combat/input-buffer-push",
        json={
            "buffer": first.json()["buffer"],
            "token": "B",
            "timestamp_ms": 100.0,
        },
    )
    assert second.status_code == 200
    second_body = second.json()
    assert second_body["buffered_tokens"] == ["F", "B"]
    assert second_body["buffer"]["queue"] == [["F", 0.0], ["B", 100.0]]
    assert second_body["buffer"]["last_ts"] == 100.0

    # Exactly window-old is still valid; the queue empties but the
    # monotonic last_ts survives in the threaded buffer.
    drained = client.post(
        f"{BASE}/combat/input-buffer-drain",
        json={"buffer": second_body["buffer"], "now_ms": 150.0},
    )
    assert drained.status_code == 200
    drained_body = drained.json()
    assert drained_body["status"] == "ok"
    assert drained_body["valid_tokens"] == [["F", 0.0], ["B", 100.0]]
    assert drained_body["expired_count"] == 0
    assert drained_body["buffer"]["queue"] == []
    assert drained_body["buffer"]["last_ts"] == 100.0


def test_brutality_and_finisher_gates_smoke(client):
    evaluated = client.post(
        f"{BASE}/combat/evaluate-brutality",
        json={"brutality": _BRUTALITY, "context": _CONTEXT},
    )
    assert evaluated.status_code == 200
    evaluated_body = evaluated.json()
    assert evaluated_body["triggered"] is True
    assert evaluated_body["brutality_id"] == "b1"
    assert evaluated_body["killing_move_ok"] is True

    never = {"id": "b_never", "killing_move_id": "other.move", "conditions": []}
    plural = client.post(
        f"{BASE}/combat/evaluate-brutalities",
        json={"brutalities": [never, _BRUTALITY], "context": _CONTEXT},
    )
    assert plural.status_code == 200
    assert plural.json()["triggered"] is True
    assert plural.json()["brutality_id"] == "b1"
    assert plural.json()["brutality"]["id"] == "b1"

    # Gore gate blocks a high-gore brutality at low gore level.
    high_brutality = {**_BRUTALITY, "gore_min_level": "high"}
    gate = client.post(
        f"{BASE}/combat/brutality-gate",
        json={
            "brutality": high_brutality,
            "context": _CONTEXT,
            "gore_level": "low",
        },
    )
    assert gate.status_code == 200
    assert gate.json()["result"]["triggered"] is False
    assert "gore_level_too_low" in gate.json()["result"]["reasons"]

    gore_gate = client.post(
        f"{BASE}/combat/finisher-gore-gate",
        json={"finisher": _FINISH..._HIGH, "gore_level": "low"},
    )
    assert gore_gate.status_code == 200
    assert gore_gate.json()["result"]["allowed"] is False
    assert gore_gate.json()["result"]["content_rating"] == "M"

    pack = client.post(
        f"{BASE}/combat/finisher-cosmetic-pack",
        json={"finisher": _FINISH..._HIGH, "gore_level": "low"},
    )
    assert pack.status_code == 200
    assert pack.json()["result"]["unlocked"] is False
    assert pack.json()["result"]["pack_id"] == "finisher:f1"

    gated = client.post(
        f"{BASE}/combat/gated-finish-check",
        json={
            "finisher": _FINISH..._HIGH,
            "context": {"dist_m": 0.5},
            "gore_level": "low",
        },
    )
    assert gated.status_code == 200
    assert gated.json()["result"]["ok"] is False
    assert gated.json()["result"]["reason"] == "gore_gate"

    allowed = client.post(
        f"{BASE}/combat/gated-finish-check",
        json={
            "finisher": _FINISH..._HIGH,
            "context": {"dist_m": 0.5},
            "gore_level": "high",
        },
    )
    assert allowed.status_code == 200
    assert allowed.json()["result"]["ok"] is True


def test_fatal_blow_spend_result_and_tag_and_flush_smoke(client):
    spend = client.post(
        f"{BASE}/combat/fatal-blow-spend-result",
        json={
            "meter": 100.0,
            "hp_fraction": 0.29,
            "gore_settings": {"level": "high"},
        },
    )
    assert spend.status_code == 200
    assert spend.json()["result"]["allowed"] is True
    assert spend.json()["result"]["cinematic"]["kind"] == "fatal_blow"

    # Tag tracker threaded continuity: call -> cooldown read -> resolve.
    tag_state = {
        "fighter_ids": ["a", "b"],
        "tag_restore_fraction": 0.25,
        "hp_by_fighter": {"b": [600.0, 1000.0]},
    }
    called = client.post(
        f"{BASE}/combat/tag-call-assist",
        json={"tag_state": tag_state, "now_ms": 0.0},
    )
    assert called.status_code == 200
    called_body = called.json()
    assert called_body["result"]["called"] is True
    assert called_body["result"]["pending_assist_id"] == "b"
    assert called_body["tag_state"]["active_id"] == "a"

    remaining = client.post(
        f"{BASE}/combat/tag-assist-cooldown-remaining",
        json={"tag_state": called_body["tag_state"], "now_ms": 1000.0},
    )
    assert remaining.status_code == 200
    assert remaining.json()["cooldown_remaining_ms"] == pytest.approx(7000.0)

    resolved = client.post(
        f"{BASE}/combat/tag-resolve-tag",
        json={"tag_state": called_body["tag_state"], "now_ms": 100.0},
    )
    assert resolved.status_code == 200
    resolved_body = resolved.json()
    assert resolved_body["result"]["tagged"] is True
    assert resolved_body["result"]["tag_restore"]["restored_hp"] == pytest.approx(100.0)
    assert resolved_body["tag_state"]["active_id"] == "b"
    assert resolved_body["tag_state"]["hp_by_fighter"]["b"] == [700.0, 1000.0]

    # Buffer flush: threaded pushes, then flush into a fresh decoder.
    pushed = client.post(
        f"{BASE}/combat/input-buffer-push",
        json={"buffer": {}, "token": "F", "timestamp_ms": 0.0},
    )
    assert pushed.status_code == 200
    pushed = client.post(
        f"{BASE}/combat/input-buffer-push",
        json={
            "buffer": pushed.json()["buffer"],
            "token": "B",
            "timestamp_ms": 100.0,
        },
    )
    assert pushed.status_code == 200

    flushed = client.post(
        f"{BASE}/combat/input-buffer-flush",
        json={
            "buffer": pushed.json()["buffer"],
            "fatality_def": {"id": "f1", "inputs": ["F", "B"], "distance_band": "any"},
            "now_ms": 100.0,
        },
    )
    assert flushed.status_code == 200
    flushed_body = flushed.json()
    assert flushed_body["fed"] == 2
    assert flushed_body["dropped_expired"] == 0
    assert flushed_body["completed"] is True
    assert flushed_body["decode"]["fatality_id"] == "f1"
    assert flushed_body["buffer"]["queue"] == []


def test_flag_off_503(client, monkeypatch):
    monkeypatch.setenv("GAME_ENGINE_ENABLED", "0")
    meter = client.post(
        f"{BASE}/combat/fatal-blow-gain",
        json={"meter_state": {}, "damage_dealt": 10.0},
    )
    assert meter.status_code == 503
    assert "disabled" in meter.json()["detail"]["error"].lower()

    brutality = client.post(
        f"{BASE}/combat/evaluate-brutality",
        json={"brutality": _BRUTALITY, "context": _CONTEXT},
    )
    assert brutality.status_code == 503
    assert "disabled" in brutality.json()["detail"]["error"].lower()


def test_bad_threaded_state_400_typed(client):
    # Unknown meter_state key -> typed InvalidArgumentError(field=meter_state).
    meter = client.post(
        f"{BASE}/combat/fatal-blow-gain",
        json={"meter_state": {"bogus_key": 1}, "damage_dealt": 1.0},
    )
    assert meter.status_code == 400
    detail = meter.json()["detail"]
    assert detail["details"]["field"] == "meter_state"

    # Unknown buffer key -> typed InvalidArgumentError(field=buffer).
    buffer_resp = client.post(
        f"{BASE}/combat/input-buffer-push",
        json={"buffer": {"bogus": 1}, "token": "F", "timestamp_ms": 0.0},
    )
    assert buffer_resp.status_code == 400
    detail = buffer_resp.json()["detail"]
    assert detail["details"]["field"] == "buffer"

    # Unknown tag_state key -> typed InvalidArgumentError(field=tag_state).
    tag = client.post(
        f"{BASE}/combat/tag-call-assist",
        json={
            "tag_state": {"fighter_ids": ["a", "b"], "bogus": 1},
            "now_ms": 0.0,
        },
    )
    assert tag.status_code == 400
    detail = tag.json()["detail"]
    assert detail["details"]["field"] == "tag_state"
