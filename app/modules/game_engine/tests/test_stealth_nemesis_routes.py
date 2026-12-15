"""Stealth-3 + nemesis route tests (L2-ROUTES-01): thin HTTP transport.

Builds a local app mounting ONLY the mechanics router at
``/api/v1/game-engine/mechanics`` (the shared conftest mounts the
terraforge router; this module shadows the ``app``/``client`` fixtures
locally — the test_mechanics_routes / test_crafting_queue_routes
pattern). Flag-on comes from the conftest autouse fixture
(``GAME_ENGINE_ENABLED=1``).

Both segments are stateless (singleton decision, L2-ROUTES-01): neither
``StealthMechanicsService`` nor ``NemesisMechanicsService`` defines
``__init__`` or assigns instance state (verified as-read — the only
``self`` use is the static ``_run`` helper), so neither segment is in
``_STATEFUL_SEGMENTS``. The notoriety ledger, PIS tactic counters and
nemesis/army dicts are threaded by the caller between POSTs, which is
exactly what the continuity tests pin.
"""

from __future__ import annotations

from collections.abc import Generator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

BASE = "/api/v1/game-engine/mechanics"
STEALTH_URLS = (
    "disguise-check",
    "disguised-stimuli",
    "interrogate",
    "notoriety-report-witness",
    "notoriety-tick",
    "notoriety-tier",
    "knock-out",
    "drag-body",
    "hide-body",
)
NEMESIS_URLS = (
    "resolve-interrogation",
    "order-outcome",
    "vendetta-ambush-schedule",
    "record-tactic-interaction",
    "suggest-trait-mutations",
    "adaptation-summary",
    "resolve-fortress-assault",
    "select-bark",
)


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


def _generate_nemesis(client) -> dict:
    resp = client.post(
        f"{BASE}/nemesis/generate-nemesis",
        json={"seed": 42, "tier": "captain", "archetype": "warrior"},
    )
    assert resp.status_code == 200
    return resp.json()["nemesis"]


def test_stealth_nemesis_routes_registered_and_counted(app: FastAPI):
    from app.modules.game_engine.routes.mechanics_router import router

    paths = {r.path for r in router.routes if "POST" in (r.methods or set())}
    for suffix in STEALTH_URLS:
        assert f"/stealth/{suffix}" in paths
    for suffix in NEMESIS_URLS:
        assert f"/nemesis/{suffix}" in paths
    # Segment totals: stealth 2 pre-existing + 9 L2-ROUTES-01;
    # nemesis 4 pre-existing + 8 L2-ROUTES-01. Full-router count (180)
    # is pinned in test_mechanics_routes.
    assert len([p for p in paths if p.startswith("/stealth/")]) == 11
    assert len([p for p in paths if p.startswith("/nemesis/")]) == 12


def test_notoriety_report_tick_tier_http_continuity(client):
    # Report 9 witnesses against an empty (None) ledger: gain is capped
    # at +2, so tier goes 0 -> 2 ("hunted"); the returned ledger dict is
    # threaded into the next POST (no server-side ledger state).
    report = client.post(
        f"{BASE}/stealth/notoriety-report-witness",
        json={"ledger": None, "place_id": "dockyard", "witness_count": 9},
    )
    assert report.status_code == 200
    body = report.json()
    assert body["status"] == "ok"
    assert body["tier_before"] == 0
    assert body["tier_after"] == 2
    assert body["gain"] == 2
    assert body["tier_name"] == "hunted"
    ledger = body["ledger"]
    assert ledger["entries"] == [
        {"place_id": "dockyard", "faction_id": None, "tier": 2, "unseen_ticks": 0}
    ]

    # One unseen tick: banks 1 unseen tick, tier unchanged (the decay
    # interval is 6000 ticks, so no decay yet).
    tick = client.post(
        f"{BASE}/stealth/notoriety-tick",
        json={"ledger": ledger, "place_id": "dockyard", "unseen": True, "ticks": 1},
    )
    assert tick.status_code == 200
    ticked = tick.json()
    assert ticked["status"] == "ok"
    assert ticked["tier"] == 2
    assert ticked["tier_name"] == "hunted"
    assert ticked["ledger"]["entries"][0]["unseen_ticks"] == 1

    # Tier read on the threaded ledger sees the banked tick.
    tier = client.post(
        f"{BASE}/stealth/notoriety-tier",
        json={"ledger": ticked["ledger"], "place_id": "dockyard"},
    )
    assert tier.status_code == 200
    read = tier.json()
    assert read["status"] == "ok"
    assert read["place_id"] == "dockyard"
    assert read["tier"] == 2
    assert read["tier_name"] == "hunted"
    assert read["unseen_ticks"] == 1
    assert read["tier_effects"]["notice_faster"] is True


def test_stealth_disguise_and_body_verbs_smoke(client):
    disguise = client.post(
        f"{BASE}/stealth/disguise-check", json={"disguise": {"level": "good"}}
    )
    assert disguise.status_code == 200
    assert disguise.json()["multiplier"] == pytest.approx(0.4)

    stimuli = client.post(
        f"{BASE}/stealth/disguised-stimuli",
        json={
            "stimuli": [
                {
                    "observer_id": "g1",
                    "target_id": "p1",
                    "sense": "vision",
                    "strength": 1.0,
                    "distance_m": 2.0,
                }
            ],
            "disguise": {"level": "good"},
        },
    )
    assert stimuli.status_code == 200
    assert stimuli.json()["multiplier"] == pytest.approx(0.4)
    assert stimuli.json()["stimuli"][0]["strength"] == pytest.approx(0.4)

    interrogate = client.post(
        f"{BASE}/stealth/interrogate",
        json={
            "skill": 1.0,
            "difficulty": 0.0,
            "rng_seed": 1,
            "weakness_ids": ["fire"],
        },
    )
    assert interrogate.status_code == 200
    assert interrogate.json()["success"] is True
    assert interrogate.json()["revealed_weakness_ids"] == ["fire"]

    # KO -> drag -> hide, threading each verb's to_state as the next
    # call's state (the mutable Body record's state string is the
    # threaded value; no server-side body state).
    ko = client.post(
        f"{BASE}/stealth/knock-out", json={"state": "awake", "behind": True}
    )
    assert ko.status_code == 200
    assert ko.json()["success"] is True
    assert ko.json()["to_state"] == "unconscious"

    drag = client.post(
        f"{BASE}/stealth/drag-body",
        json={"state": ko.json()["to_state"], "actor_size": 1.0, "target_size": 1.0},
    )
    assert drag.status_code == 200
    assert drag.json()["success"] is True
    assert drag.json()["to_state"] == "dragged"

    hide = client.post(
        f"{BASE}/stealth/hide-body",
        json={"state": drag.json()["to_state"], "is_container": True},
    )
    assert hide.status_code == 200
    assert hide.json()["success"] is True
    assert hide.json()["to_state"] == "hidden"


def test_nemesis_order_outcome_deterministic_seed(client):
    nemesis = _generate_nemesis(client)
    payload = {"nemesis": nemesis, "order": "bodyguard", "seed": 7, "tick": 3}
    first = client.post(f"{BASE}/nemesis/order-outcome", json=payload)
    second = client.post(f"{BASE}/nemesis/order-outcome", json=payload)
    assert first.status_code == 200 and second.status_code == 200
    assert first.json() == second.json()  # seeded determinism
    result = first.json()["result"]
    assert result["nemesis_id"] == nemesis["id"]
    assert result["order"] == "bodyguard"
    assert result["outcome"] == "success"
    assert result["betrayal_chance"] == pytest.approx(0.0)


def test_nemesis_expansion_smoke_and_counter_threading(client):
    nemesis = _generate_nemesis(client)

    interrogation = client.post(
        f"{BASE}/nemesis/resolve-interrogation",
        json={"nemesis": nemesis, "skill": 1.0, "seed": 5},
    )
    assert interrogation.status_code == 200
    assert interrogation.json()["result"]["nemesis_id"] == nemesis["id"]

    schedule = client.post(
        f"{BASE}/nemesis/vendetta-ambush-schedule",
        json={
            "army": {"nemeses": [nemesis]},
            "player_pos": {"x": 0, "y": 0},
            "seed": 1,
            "player_id": "player",
        },
    )
    assert schedule.status_code == 200
    assert schedule.json()["ambushes"] == []
    assert schedule.json()["player_id"] == "player"

    # PIS counters thread by the caller between POSTs: record 3 stealth
    # interactions, then the suggestions/summary see the same dict.
    recorded = client.post(
        f"{BASE}/nemesis/record-tactic-interaction",
        json={"counters": {}, "tactic_tag": "stealth", "amount": 3},
    )
    assert recorded.status_code == 200
    counters = recorded.json()["counters"]
    assert counters == {"stealth": 3}

    mutations = client.post(
        f"{BASE}/nemesis/suggest-trait-mutations",
        json={"nemesis": nemesis, "counters": counters, "threshold": 3},
    )
    assert mutations.status_code == 200
    assert mutations.json()["mutations"][0]["action"] == "add_trait"
    assert mutations.json()["mutations"][0]["suggested_trait_id"] == "night_eyes"

    summary = client.post(
        f"{BASE}/nemesis/adaptation-summary",
        json={"nemesis": nemesis, "counters": counters, "threshold": 3},
    )
    assert summary.status_code == 200
    assert summary.json()["summary"]["pis"] == 3
    assert summary.json()["summary"]["counters"] == {"stealth": 3}

    assault = client.post(
        f"{BASE}/nemesis/resolve-fortress-assault",
        json={"attacker": nemesis, "defender": nemesis, "seed": 2},
    )
    assert assault.status_code == 200
    assert assault.json()["result"]["attacker_id"] == nemesis["id"]

    bark = client.post(
        f"{BASE}/nemesis/select-bark",
        json={
            "memory_events": [{"kind": "killed_player", "actor_id": "p1", "tick": 1}],
            "speaker_id": nemesis["id"],
            "rng_seed": 3,
        },
    )
    assert bark.status_code == 200
    assert bark.json()["bark"]["speaker_id"] == nemesis["id"]
    assert bark.json()["bark"]["text"]


def test_flag_off_503(client, monkeypatch):
    monkeypatch.setenv("GAME_ENGINE_ENABLED", "0")
    stealth = client.post(
        f"{BASE}/stealth/notoriety-tier",
        json={"ledger": None, "place_id": "dockyard"},
    )
    assert stealth.status_code == 503
    assert "disabled" in stealth.json()["detail"]["error"].lower()

    nemesis = client.post(
        f"{BASE}/nemesis/order-outcome",
        json={"nemesis": {}, "order": "bodyguard", "seed": 1},
    )
    assert nemesis.status_code == 503
    assert "disabled" in nemesis.json()["detail"]["error"].lower()


def test_bad_input_400_typed_field(client):
    # Unknown disguise level -> typed InvalidArgumentError(field=disguise).
    disguise = client.post(
        f"{BASE}/stealth/disguise-check", json={"disguise": {"level": "guard"}}
    )
    assert disguise.status_code == 400
    detail = disguise.json()["detail"]
    assert detail["details"]["field"] == "disguise"
    assert detail["details"]["foundation_error"]

    # Malformed NemesisDef dict -> typed InvalidArgumentError(field=nemesis).
    outcome = client.post(
        f"{BASE}/nemesis/order-outcome",
        json={"nemesis": {"bogus": 1}, "order": "bodyguard", "seed": 1},
    )
    assert outcome.status_code == 400
    detail = outcome.json()["detail"]
    assert detail["details"]["field"] == "nemesis"
    assert detail["details"]["foundation_error"]
