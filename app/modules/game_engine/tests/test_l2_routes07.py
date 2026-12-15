"""L2-ROUTES-07 route tests: nemesis shaming + multiplayer ratings/tickets.

Builds a local app mounting ONLY the mechanics router at
``/api/v1/game-engine/mechanics`` (the shared conftest mounts the
terraforge router; this module shadows the ``app``/``client`` fixtures
locally — the test_l2_routes05 / test_detective_routes pattern).
Flag-on comes from the conftest autouse fixture
(``GAME_ENGINE_ENABLED=1``).

Row count, precisely (from the two ``service_api`` files as-read):
1 nemesis (``apply_shaming``, EXP-NEM-05 / EXP-P2-32) on the existing
``nemesis`` segment + 4 multiplayer ratings/tickets
(``new_rating_record`` / ``apply_rating_result`` / ``make_ticket`` /
``form_matches``, EXP-P2-30) on the existing ``multiplayer`` segment
= 5 new rows; 237 -> 242 routes (pinned in test_mechanics_routes).
Kebab suffixes are the loop's mechanical ``_`` -> ``-`` mapping of the
service method names as-read — note the service method is
``apply_rating_result`` (request ``ApplyRatingResultRequest``), not the
foundation ``apply_result`` shorthand.

Singleton decisions (evidence-based, L2-ROUTES-07): neither segment
joins ``_STATEFUL_SEGMENTS``; both stay per-request.
``NemesisMechanicsService`` defines no ``__init__`` and no method
assigns instance state (verified as-read in ``service_api.py`` — the
only ``self`` use is the static ``_run`` logging helper); the
L2-ROUTES-01 nemesis pattern holds for ``apply_shaming`` too — it
parses the caller's nemesis dict fresh (deep copy) and returns the
updated nemesis dict for the caller to thread, exactly what the
twice-threaded continuity test pins (power 20 -> 18 -> 16 floored at
the general-tier floor; a fresh dict still starts at 20, proving no
state survives between requests). ``MultiplayerMechanicsService``
likewise defines no ``__init__`` and no method assigns instance state
(only the static ``_run`` helper uses ``self``); rating records and
tickets are plain dicts threaded by the caller between POSTs — the
continuity test mints records, applies a result, builds tickets from
the threaded records, and forms matches deterministically regardless
of ticket arrival order.
"""

from __future__ import annotations

from collections.abc import Generator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

BASE = "/api/v1/game-engine/mechanics"
NEMESIS_URLS = ("apply-shaming",)
MULTIPLAYER_URLS = (
    "new-rating-record",
    "apply-rating-result",
    "make-ticket",
    "form-matches",
)

# NemesisDef-shaped dict (shaming hand-anchor fixture, EXP-NEM-05):
# general tier, power 20, no humiliation yet.
_NEMESIS = {
    "id": "n1",
    "name": "Gorofang",
    "tier": "general",
    "power": 20,
    "willpower": 0.2,
    "loyalty": 0.5,
    "humiliation": 0.0,
    "kill_streak": 3,
    "defeat_streak": 1,
    "allegiance": "free",
}


def _nemesis() -> dict:
    return dict(_NEMESIS)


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


def test_l2_routes07_registered_and_segment_counted(app: FastAPI):
    from app.modules.game_engine.routes.mechanics_router import (
        _STATEFUL_SEGMENTS,
        router,
    )

    paths = {r.path for r in router.routes if "POST" in (r.methods or set())}
    for suffix in NEMESIS_URLS:
        assert f"/nemesis/{suffix}" in paths
    for suffix in MULTIPLAYER_URLS:
        assert f"/multiplayer/{suffix}" in paths
    # Segment totals: nemesis 12 pre-existing + 1 L2-ROUTES-07;
    # multiplayer 4 pre-existing + 4. Full-router count (242) is
    # pinned in test_mechanics_routes.
    assert len([p for p in paths if p.startswith("/nemesis/")]) == 13
    assert len([p for p in paths if p.startswith("/multiplayer/")]) == 8
    # Singleton decisions: both segments are stateless / dict-threaded,
    # per-request (see module docstring).
    assert "nemesis" not in _STATEFUL_SEGMENTS
    assert "multiplayer" not in _STATEFUL_SEGMENTS


def test_nemesis_apply_shaming_twice_threaded_continuity(client):
    # First shaming (EXP-NEM-05 hand anchor): humiliation 0 -> 0.25
    # (stung), ladder loss 2, power 20 -> 18, defeat_streak 1 -> 2.
    first = client.post(
        f"{BASE}/nemesis/apply-shaming",
        json={"nemesis": _nemesis(), "actor_id": "player", "tick": 7},
    )
    assert first.status_code == 200
    first_body = first.json()
    assert first_body["status"] == "ok"
    result1 = first_body["result"]
    assert result1["outcome"] == "shamed" and result1["applied"] is True
    assert result1["humiliation_before"] == 0.0
    assert result1["humiliation_after"] == 0.25
    assert result1["power_before"] == 20 and result1["power_after"] == 18
    assert result1["power_loss_requested"] == 2 and result1["power_loss"] == 2
    assert result1["grievance_intensity_after"] == 0.9
    assert result1["defeat_streak"] == 2 and result1["kill_streak"] == 0
    assert result1["shame_state"]["shame_band"] == "stung"
    assert first_body["nemesis"]["power"] == 18
    assert first_body["nemesis"]["humiliation"] == 0.25
    assert first_body["nemesis"]["defeat_streak"] == 2
    assert len(first_body["nemesis"]["memories"]) == 1

    # Second shaming threading the RETURNED nemesis dict (no
    # server-side nemesis state): humiliation 0.25 -> 0.5, ladder loss
    # requested 4 but the general-tier floor (16) caps the actual loss
    # at 2: power 18 -> 16, defeat_streak -> 3.
    second = client.post(
        f"{BASE}/nemesis/apply-shaming",
        json={"nemesis": first_body["nemesis"], "actor_id": "player", "tick": 8},
    )
    assert second.status_code == 200
    second_body = second.json()
    result2 = second_body["result"]
    assert result2["humiliation_before"] == 0.25
    assert result2["humiliation_after"] == 0.5
    assert result2["power_before"] == 18 and result2["power_after"] == 16
    assert result2["power_loss_requested"] == 4 and result2["power_loss"] == 2
    assert result2["tier_before"] == "general" and result2["tier_after"] == "general"
    assert result2["defeat_streak"] == 3
    assert second_body["nemesis"]["power"] == 16
    assert second_body["nemesis"]["humiliation"] == 0.5
    assert len(second_body["nemesis"]["memories"]) == 2

    # Stateless proof: a fresh dict still starts from power 20 /
    # humiliation 0 — the threaded state above lived only in the
    # caller-held dicts (the local fixture itself is never mutated).
    assert _nemesis()["power"] == 20 and _nemesis()["humiliation"] == 0.0
    fresh = client.post(
        f"{BASE}/nemesis/apply-shaming",
        json={"nemesis": _nemesis(), "actor_id": "player", "tick": 7},
    )
    assert fresh.status_code == 200
    assert fresh.json()["result"]["power_before"] == 20
    assert fresh.json()["result"]["power_after"] == 18


def test_multiplayer_ratings_tickets_continuity(client):
    # Mint two casual records: mu defaults to the Elo centre 1500,
    # casual sigma starts wide at 350 (EXP-P2-30 / ratings.py).
    alice = client.post(
        f"{BASE}/multiplayer/new-rating-record",
        json={"player_id": "alice", "pool": "casual"},
    )
    assert alice.status_code == 200
    alice_body = alice.json()
    assert alice_body["status"] == "ok"
    record_a = alice_body["record"]
    assert record_a == {
        "player_id": "alice",
        "pool": "casual",
        "rating_mu": 1500.0,
        "rating_sigma": 350.0,
        "games_played": 0,
        "wins": 0,
        "losses": 0,
        "draws": 0,
        "updated_tick": None,
    }
    bob = client.post(
        f"{BASE}/multiplayer/new-rating-record",
        json={"player_id": "bob", "pool": "casual", "tick": 3},
    )
    assert bob.status_code == 200
    record_b = bob.json()["record"]
    assert record_b["rating_mu"] == 1500.0 and record_b["updated_tick"] == 3

    # Ranked sigma default is tighter (200) — pool-default spot check.
    ranked = client.post(
        f"{BASE}/multiplayer/new-rating-record",
        json={"player_id": "carol", "pool": "ranked"},
    )
    assert ranked.status_code == 200
    assert ranked.json()["record"]["rating_sigma"] == 200.0

    # Equal-mus casual win: K=32 zero-sum step of 32 * 0.5 = 16 each
    # way (1516 / 1484, sum preserved at 3000); counts + tick stamp.
    applied = client.post(
        f"{BASE}/multiplayer/apply-rating-result",
        json={"record_a": record_a, "record_b": record_b, "score_a": 1.0, "tick": 42},
    )
    assert applied.status_code == 200
    applied_body = applied.json()
    assert applied_body["status"] == "ok"
    new_a, new_b = applied_body["record_a"], applied_body["record_b"]
    assert new_a["rating_mu"] == pytest.approx(1516.0)
    assert new_b["rating_mu"] == pytest.approx(1484.0)
    assert new_a["rating_mu"] + new_b["rating_mu"] == pytest.approx(3000.0)
    assert (new_a["wins"], new_a["losses"], new_a["games_played"]) == (1, 0, 1)
    assert (new_b["wins"], new_b["losses"], new_b["games_played"]) == (0, 1, 1)
    assert new_a["updated_tick"] == 42 and new_b["updated_tick"] == 42
    # Inputs never mutated (threaded copies only).
    assert record_a["rating_mu"] == 1500.0 and record_a["wins"] == 0

    # Tickets built from the threaded (post-result) records.
    ticket_a = client.post(
        f"{BASE}/multiplayer/make-ticket",
        json={
            "player_id": "alice",
            "pool": "casual",
            "rating_mu": new_a["rating_mu"],
            "rating_sigma": new_a["rating_sigma"],
            "region": "eu",
            "queued_tick": 10,
        },
    )
    assert ticket_a.status_code == 200
    assert ticket_a.json()["ticket"] == {
        "player_id": "alice",
        "pool": "casual",
        "rating_mu": 1516.0,
        "rating_sigma": 350.0,
        "region": "eu",
        "queued_tick": 10,
        "party_id": None,
        "filters": {},
    }
    ticket_b = client.post(
        f"{BASE}/multiplayer/make-ticket",
        json={
            "player_id": "bob",
            "pool": "casual",
            "rating_mu": new_b["rating_mu"],
            "rating_sigma": new_b["rating_sigma"],
            "region": "eu",
            "queued_tick": 10,
        },
    )
    assert ticket_b.status_code == 200

    # Form matches: a 32-mu spread fits the fresh base window (100),
    # so the pair forms one deterministic session room...
    formed = client.post(
        f"{BASE}/multiplayer/form-matches",
        json={
            "tickets": [ticket_a.json()["ticket"], ticket_b.json()["ticket"]],
            "now_tick": 10,
            "seed": "arena-1",
        },
    )
    assert formed.status_code == 200
    formed_body = formed.json()
    assert formed_body["status"] == "ok"
    assert formed_body["counts"] == {
        "input": 2,
        "matched_players": 2,
        "match_count": 1,
        "queued": 0,
    }
    assert len(formed_body["matches"]) == 1
    match = formed_body["matches"][0]
    assert match["mode"] == "session_game"
    assert match["pool"] == "casual" and match["region"] == "eu"
    assert match["members"] == ["alice", "bob"]
    assert match["seed"] == "arena-1" and match["tick_rate"] == 20
    assert match["formed_tick"] == 10 and match["max_members"] == 2
    assert match["room_id"]

    # ...and arrival order does not matter: reversed tickets yield
    # the identical match (same room_id) — deterministic matching.
    reversed_formed = client.post(
        f"{BASE}/multiplayer/form-matches",
        json={
            "tickets": [ticket_b.json()["ticket"], ticket_a.json()["ticket"]],
            "now_tick": 10,
            "seed": "arena-1",
        },
    )
    assert reversed_formed.status_code == 200
    assert reversed_formed.json()["matches"] == formed_body["matches"]
    assert reversed_formed.json()["matches"][0]["room_id"] == match["room_id"]


def test_flag_off_503_spot(client, monkeypatch):
    monkeypatch.setenv("GAME_ENGINE_ENABLED", "0")

    shaming = client.post(
        f"{BASE}/nemesis/apply-shaming",
        json={"nemesis": _nemesis(), "actor_id": "player", "tick": 7},
    )
    assert shaming.status_code == 503
    assert "disabled" in shaming.json()["detail"]["error"].lower()

    # Multiplayer flag is parent-chained to GAME_ENGINE_ENABLED, so the
    # master off-switch disables its rows too.
    record = client.post(
        f"{BASE}/multiplayer/new-rating-record",
        json={"player_id": "alice", "pool": "casual"},
    )
    assert record.status_code == 503
    assert "disabled" in record.json()["detail"]["error"].lower()


def test_bad_input_400_typed_spot(client):
    # Nemesis: blank actor_id -> typed 400, field-tagged actor_id
    # (foundation InvalidArgumentError preserved by the service).
    actor = client.post(
        f"{BASE}/nemesis/apply-shaming",
        json={"nemesis": _nemesis(), "actor_id": "", "tick": 1},
    )
    assert actor.status_code == 400
    actor_detail = actor.json()["detail"]
    assert actor_detail["details"]["field"] == "actor_id"
    assert "actor_id" in actor_detail["error"]

    # Multiplayer: blank player_id -> typed 400 via the service
    # _translate helper (field-tagged record, foundation ValueError).
    blank = client.post(
        f"{BASE}/multiplayer/new-rating-record",
        json={"player_id": "", "pool": "casual"},
    )
    assert blank.status_code == 400
    blank_details = blank.json()["detail"]["details"]
    assert blank_details["field"] == "record"
    assert blank_details["foundation_error"] == "ValueError"

    # Multiplayer: score_a outside {0, 0.5, 1} -> typed 400,
    # field-tagged record_a.
    alice = client.post(
        f"{BASE}/multiplayer/new-rating-record",
        json={"player_id": "alice", "pool": "casual"},
    )
    bob = client.post(
        f"{BASE}/multiplayer/new-rating-record",
        json={"player_id": "bob", "pool": "casual"},
    )
    score = client.post(
        f"{BASE}/multiplayer/apply-rating-result",
        json={
            "record_a": alice.json()["record"],
            "record_b": bob.json()["record"],
            "score_a": 0.25,
        },
    )
    assert score.status_code == 400
    score_details = score.json()["detail"]["details"]
    assert score_details["field"] == "record_a"
    assert score_details["foundation_error"] == "ValueError"
