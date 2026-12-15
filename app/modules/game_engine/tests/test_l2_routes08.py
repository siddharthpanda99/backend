"""L2-ROUTES-08 route tests: nemesis shaming + multiplayer ratings/tickets.

Builds a local app mounting ONLY the mechanics router at
``/api/v1/game-engine/mechanics`` (the shared conftest mounts the
terraforge router; this module shadows the ``app``/``client`` fixtures
locally — the test_l2_routes05/07 pattern). Flag-on comes from the
conftest autouse fixture (``GAME_ENGINE_ENABLED=1``).

Rows (verified verbatim as-read in the two ``service_api`` files):
1 nemesis (``apply_shaming`` -> ``ApplyShamingRequest``, EXP-P2-32) on
the existing ``nemesis`` segment + 4 multiplayer ratings/tickets
(``new_rating_record`` / ``apply_rating_result`` / ``make_ticket`` /
``form_matches``, EXP-P2-30) on the existing ``multiplayer`` segment
= 5 rows. Live imported count measured 2026-12-15: 242 routes total
(237 before this slice + 5), pinned in ``test_mechanics_routes``.

Collision audit (as-read): the pre-existing XM-MP envelope/authority
rows already occupy ``/multiplayer/make-envelope`` /
``validate-envelope`` / ``arbitrate`` / ``transfer-claim``; the 4 new
kebab paths (``new-rating-record`` / ``apply-rating-result`` /
``make-ticket`` / ``form-matches``) are disjoint from them, and
``/nemesis/apply-shaming`` is disjoint from the 12 pre-existing
nemesis rows. No path collisions; no duplicate routes registered.

Singleton decisions (evidence-based): neither segment joins
``_STATEFUL_SEGMENTS``; both stay per-request.
``NemesisMechanicsService`` defines no ``__init__`` and no method
assigns instance state (only the static ``_run`` logging helper uses
``self``); ``apply_shaming`` parses the caller's nemesis dict fresh
(deep copy) and returns the updated dict to thread — the
L2-ROUTES-01 pattern, unchanged by EXP-P2-32.
``MultiplayerMechanicsService`` likewise defines no ``__init__`` and
no method assigns instance state; rating records / tickets are plain
dicts threaded by the caller between POSTs.
"""

from __future__ import annotations

from collections.abc import Generator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

BASE = "/api/v1/game-engine/mechanics"
NEW_PATHS = (
    "/nemesis/apply-shaming",
    "/multiplayer/new-rating-record",
    "/multiplayer/apply-rating-result",
    "/multiplayer/make-ticket",
    "/multiplayer/form-matches",
)
# Pre-existing XM-MP envelope/authority paths the new rows must not shadow.
XM_MP_PATHS = (
    "/multiplayer/make-envelope",
    "/multiplayer/validate-envelope",
    "/multiplayer/arbitrate",
    "/multiplayer/transfer-claim",
)

# NemesisDef-shaped dict (EXP-NEM-05 hand-anchor fixture): general
# tier, power 20, no humiliation yet.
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


def test_l2_routes08_registered_counts_and_no_collisions(app: FastAPI):
    from app.modules.game_engine.routes.mechanics_router import (
        _STATEFUL_SEGMENTS,
        router,
    )

    post_paths = [r.path for r in router.routes if "POST" in (r.methods or set())]
    paths = set(post_paths)
    # Measured live total (237 pre-slice + 5) and no duplicate registration.
    assert len(post_paths) == 242 == len(router.routes)
    assert len(paths) == len(post_paths)
    for path in NEW_PATHS:
        assert path in paths
    # Segment totals: nemesis 12 pre-existing + 1; multiplayer 4 XM-MP + 4.
    assert len([p for p in paths if p.startswith("/nemesis/")]) == 13
    assert len([p for p in paths if p.startswith("/multiplayer/")]) == 8
    # Collision audit: XM-MP paths intact and disjoint from the new rows.
    for path in XM_MP_PATHS:
        assert path in paths
    assert not (set(NEW_PATHS) & set(XM_MP_PATHS))
    # Singleton decisions: both segments stateless / dict-threaded.
    assert "nemesis" not in _STATEFUL_SEGMENTS
    assert "multiplayer" not in _STATEFUL_SEGMENTS


def test_nemesis_apply_shaming_twice_threaded_continuity(client):
    # First shaming: humiliation 0 -> 0.25 (stung), power 20 -> 18.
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
    assert result1["grievance_intensity_after"] == 0.9
    assert result1["defeat_streak"] == 2 and result1["kill_streak"] == 0
    assert first_body["nemesis"]["power"] == 18
    assert len(first_body["nemesis"]["memories"]) == 1

    # Second shaming threading the RETURNED dict (no server state):
    # humiliation 0.25 -> 0.5, requested loss 4 floored to 2 by the
    # general-tier floor (16): power 18 -> 16, defeat_streak -> 3.
    second = client.post(
        f"{BASE}/nemesis/apply-shaming",
        json={"nemesis": first_body["nemesis"], "actor_id": "player", "tick": 8},
    )
    assert second.status_code == 200
    result2 = second.json()["result"]
    assert result2["humiliation_before"] == 0.25
    assert result2["humiliation_after"] == 0.5
    assert result2["power_before"] == 18 and result2["power_after"] == 16
    assert result2["power_loss_requested"] == 4 and result2["power_loss"] == 2
    assert result2["defeat_streak"] == 3
    assert len(second.json()["nemesis"]["memories"]) == 2

    # Stateless proof: caller fixture untouched; a fresh dict restarts at 20.
    assert _nemesis()["power"] == 20 and _nemesis()["humiliation"] == 0.0
    fresh = client.post(
        f"{BASE}/nemesis/apply-shaming",
        json={"nemesis": _nemesis(), "actor_id": "player", "tick": 7},
    )
    assert fresh.status_code == 200
    assert fresh.json()["result"]["power_before"] == 20
    assert fresh.json()["result"]["power_after"] == 18


def test_multiplayer_apply_result_zero_sum_and_form_matches_deterministic(client):
    alice = client.post(
        f"{BASE}/multiplayer/new-rating-record",
        json={"player_id": "alice", "pool": "casual"},
    )
    assert alice.status_code == 200
    record_a = alice.json()["record"]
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

    # Ranked sigma default is tighter (200) — pool-default spot check.
    ranked = client.post(
        f"{BASE}/multiplayer/new-rating-record",
        json={"player_id": "carol", "pool": "ranked"},
    )
    assert ranked.status_code == 200
    assert ranked.json()["record"]["rating_sigma"] == 200.0

    # Equal-mu casual win: zero-sum K=32 step of 16 each way; sum preserved.
    applied = client.post(
        f"{BASE}/multiplayer/apply-rating-result",
        json={"record_a": record_a, "record_b": record_b, "score_a": 1.0, "tick": 42},
    )
    assert applied.status_code == 200
    new_a, new_b = applied.json()["record_a"], applied.json()["record_b"]
    assert new_a["rating_mu"] == pytest.approx(1516.0)
    assert new_b["rating_mu"] == pytest.approx(1484.0)
    assert new_a["rating_mu"] + new_b["rating_mu"] == pytest.approx(3000.0)
    assert (new_a["wins"], new_a["losses"], new_a["games_played"]) == (1, 0, 1)
    assert (new_b["wins"], new_b["losses"], new_b["games_played"]) == (0, 1, 1)
    assert new_a["updated_tick"] == 42 and new_b["updated_tick"] == 42
    assert record_a["rating_mu"] == 1500.0 and record_a["wins"] == 0  # inputs unmutated

    # Tickets from the threaded (post-result) records.
    tickets = []
    for player, rec in (("alice", new_a), ("bob", new_b)):
        resp = client.post(
            f"{BASE}/multiplayer/make-ticket",
            json={
                "player_id": player,
                "pool": "casual",
                "rating_mu": rec["rating_mu"],
                "rating_sigma": rec["rating_sigma"],
                "region": "eu",
                "queued_tick": 10,
            },
        )
        assert resp.status_code == 200
        tickets.append(resp.json()["ticket"])
    assert tickets[0] == {
        "player_id": "alice",
        "pool": "casual",
        "rating_mu": 1516.0,
        "rating_sigma": 350.0,
        "region": "eu",
        "queued_tick": 10,
        "party_id": None,
        "filters": {},
    }

    # 32-mu spread fits the fresh base window (100): one deterministic room.
    formed = client.post(
        f"{BASE}/multiplayer/form-matches",
        json={"tickets": tickets, "now_tick": 10, "seed": "arena-1"},
    )
    assert formed.status_code == 200
    body = formed.json()
    assert body["status"] == "ok"
    assert body["counts"] == {
        "input": 2,
        "matched_players": 2,
        "match_count": 1,
        "queued": 0,
    }
    match = body["matches"][0]
    assert match["mode"] == "session_game"
    assert match["pool"] == "casual" and match["region"] == "eu"
    assert match["members"] == ["alice", "bob"]
    assert match["seed"] == "arena-1" and match["formed_tick"] == 10
    assert match["room_id"]

    # Arrival order does not matter: reversed tickets -> identical match.
    reversed_formed = client.post(
        f"{BASE}/multiplayer/form-matches",
        json={"tickets": list(reversed(tickets)), "now_tick": 10, "seed": "arena-1"},
    )
    assert reversed_formed.status_code == 200
    assert reversed_formed.json()["matches"] == body["matches"]


def test_flag_off_503_spots(client, monkeypatch):
    monkeypatch.setenv("GAME_ENGINE_ENABLED", "0")

    shaming = client.post(
        f"{BASE}/nemesis/apply-shaming",
        json={"nemesis": _nemesis(), "actor_id": "player", "tick": 7},
    )
    assert shaming.status_code == 503
    assert "disabled" in shaming.json()["detail"]["error"].lower()

    # Multiplayer flag is parent-chained to GAME_ENGINE_ENABLED.
    record = client.post(
        f"{BASE}/multiplayer/new-rating-record",
        json={"player_id": "alice", "pool": "casual"},
    )
    assert record.status_code == 503
    assert "disabled" in record.json()["detail"]["error"].lower()


def test_bad_input_400_typed_spots(client):
    # Nemesis: blank actor_id -> typed 400, field-tagged actor_id.
    actor = client.post(
        f"{BASE}/nemesis/apply-shaming",
        json={"nemesis": _nemesis(), "actor_id": "", "tick": 1},
    )
    assert actor.status_code == 400
    actor_detail = actor.json()["detail"]
    assert actor_detail["details"]["field"] == "actor_id"
    assert "actor_id" in actor_detail["error"]

    # Multiplayer: blank player_id -> typed 400 via service _translate.
    blank = client.post(
        f"{BASE}/multiplayer/new-rating-record",
        json={"player_id": "", "pool": "casual"},
    )
    assert blank.status_code == 400
    blank_details = blank.json()["detail"]["details"]
    assert blank_details["field"] == "record"
    assert blank_details["foundation_error"] == "ValueError"

    # Multiplayer: score_a outside {0, 0.5, 1} -> typed 400, field record_a.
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
