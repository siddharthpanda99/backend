"""INT-3g mechanics route tests: character/collaboration/minigames/multiplayer.

Builds a minimal app mounting ONLY the mechanics router at
``/api/v1/game-engine/mechanics`` (the shared conftest mounts the terraforge
router; this module shadows the ``app``/``client`` fixtures locally — the
``test_mechanics_routes`` pattern, no conftest edit). Flag-on comes from the
conftest autouse fixture (``GAME_ENGINE_ENABLED=1``).

The load-bearing tests are the continuity proofs: collaboration and
minigames facades are instance-stateful (the router holds lazy module-level
singletons for those two segments), so a heartbeat after join and an
``apply_move`` after ``create_session`` — across two separate HTTP calls —
must find the state a per-request service instance would have lost.
"""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Generator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

BASE = "/api/v1/game-engine/mechanics"

WARDROBE_STATE = {
    "instances": {"c1": {"instance_id": "c1", "def_id": "knight_cuirass"}},
    "equipped": {},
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


def test_int3g_routes_registered(app: FastAPI):
    from app.modules.game_engine.routes.mechanics_router import router

    paths = {r.path for r in router.routes}
    for segment, methods in {
        "character": [
            "list-outfit-catalogue",
            "validate-wardrobe",
            "apply-equip",
            "dye-resolve",
        ],
        "collaboration": ["join-presence", "heartbeat", "acquire-lock", "append-op"],
        "minigames": [
            "escrow-stakes",
            "create-session",
            "apply-move",
            "settle-session",
        ],
        "multiplayer": [
            "make-envelope",
            "validate-envelope",
            "arbitrate",
            "transfer-claim",
        ],
    }.items():
        for method in methods:
            assert f"/{segment}/{method}" in paths


# ----------------------------------------------------------------------
# character (stateless: wardrobe dict in, fresh dict out)
# ----------------------------------------------------------------------


def test_character_catalogue_apply_and_validate_200(client):
    catalogue = client.post(f"{BASE}/character/list-outfit-catalogue", json={})
    assert catalogue.status_code == 200
    body = catalogue.json()
    assert body["status"] == "ok" and body["def_count"] >= 8
    assert "knight_cuirass" in {d["id"] for d in body["defs"]}

    applied = client.post(
        f"{BASE}/character/apply-equip",
        json={"state": WARDROBE_STATE, "item_id": "knight_cuirass"},
    )
    assert applied.status_code == 200
    result = applied.json()
    assert result["ok"] is True and result["slot"] == "torso_outer"
    assert result["resulting_state"]["equipped"] == {
        "torso_outer": "demo:knight_cuirass"
    }
    assert WARDROBE_STATE["equipped"] == {}  # caller payload untouched

    validated = client.post(
        f"{BASE}/character/validate-wardrobe",
        json={"state": result["resulting_state"]},
    )
    assert validated.status_code == 200
    assert validated.json()["valid"] is True
    assert validated.json()["reasons"] == []

    dyed = client.post(
        f"{BASE}/character/dye-resolve",
        json={
            "state": result["resulting_state"],
            "slot": "torso_outer",
            "dye": {"primary": "blackened"},
        },
    )
    assert dyed.status_code == 200
    assert dyed.json()["dye"]["primary"] == "blackened"
    assert dyed.json()["dye"]["secondary"] == "leather"  # def default filled in


# ----------------------------------------------------------------------
# collaboration (STATEFUL: heartbeat must find the join's presence)
# ----------------------------------------------------------------------


def test_collaboration_join_then_heartbeat_same_identity_across_http_calls(client):
    room_id = f"int3g-room-{uuid.uuid4().hex[:8]}"
    joined = client.post(
        f"{BASE}/collaboration/join-presence",
        json={
            "room": {"id": room_id, "name": "INT-3g", "max_members": 8},
            "user_id": "alice",
            "role": "editor",
            "tick": 1,
            "state": {"cursor": {"x": 1}},
        },
    )
    assert joined.status_code == 200
    assert joined.json()["presence"]["joined_tick"] == 1
    assert joined.json()["presence"]["role"] == "editor"

    # Key continuity proof: a per-request service instance would have no
    # presence for alice and would 400 here (late heartbeats never resurrect).
    beat = client.post(
        f"{BASE}/collaboration/heartbeat",
        json={
            "room_id": room_id,
            "user_id": "alice",
            "tick": 5,
            "state": {"cursor": {"x": 2}},
        },
    )
    assert beat.status_code == 200
    assert beat.json()["presence"]["last_seen_tick"] == 5
    assert beat.json()["presence"]["state"] == {"cursor": {"x": 2}}

    # The singleton genuinely holds state (not resurrecting anyone):
    # a user who never joined still gets the typed 400.
    ghost = client.post(
        f"{BASE}/collaboration/heartbeat",
        json={"room_id": room_id, "user_id": "mallory", "tick": 6},
    )
    assert ghost.status_code == 400

    locked = client.post(
        f"{BASE}/collaboration/acquire-lock",
        json={
            "resource_id": "node-7",
            "user_id": "alice",
            "tick": 5,
            "lease_s": 30,
            "role": "editor",
        },
    )
    assert locked.status_code == 200
    assert locked.json()["holder_id"] == "alice"
    assert locked.json()["lock"]["lease_expires_tick"] == 35

    appended = client.post(
        f"{BASE}/collaboration/append-op",
        json={
            "room_id": room_id,
            "user_id": "alice",
            "kind": "move",
            "payload": {"resource_id": "node-7", "pos": [1, 2]},
            "lamport": 1,
        },
    )
    assert appended.status_code == 200
    assert appended.json()["entry"]["seq"] == 1
    assert appended.json()["head_hash"] == appended.json()["entry"]["hash"]
    assert appended.json()["verified"] is True


# ----------------------------------------------------------------------
# minigames (STATEFUL: apply_move / settle must find the created session)
# ----------------------------------------------------------------------


def test_minigames_create_then_apply_move_then_settle_across_http_calls(client):
    escrowed = client.post(
        f"{BASE}/minigames/escrow-stakes",
        json={
            "purses": {"alice": 500, "bob": 500},
            "game_def": "liars_dice.classic",
            "player_ids": ["alice", "bob"],
            "stakes": {"alice": 100, "bob": 100},
        },
    )
    assert escrowed.status_code == 200
    assert escrowed.json()["pot"] == 200
    assert escrowed.json()["purses"] == {"alice": 400, "bob": 400}

    created = client.post(
        f"{BASE}/minigames/create-session",
        json={
            "game_def": "liars_dice.classic",
            "players": ["alice", "bob"],
            "stakes": {"alice": 100, "bob": 100},
            "seed": "int3g-table-7",
            "purses": {"alice": 500, "bob": 500},
        },
    )
    assert created.status_code == 200
    body = created.json()
    assert body["pot"] == 200
    session_id = body["session"]["session_id"]
    assert body["session"]["status"] == "playing"
    assert body["legal_moves"], "opening legal moves returned"

    # Key continuity proof: the move lands on the same SessionManager
    # instance that created the session in the previous HTTP call.
    first = body["legal_moves"][0]
    moved = client.post(
        f"{BASE}/minigames/apply-move",
        json={"session_id": session_id, "player": first["player"], "action": first},
    )
    assert moved.status_code == 200
    assert moved.json()["seq"] == 1 and moved.json()["is_terminal"] is False

    settled = client.post(
        f"{BASE}/minigames/settle-session",
        json={"session_id": session_id, "winner_ids": ["alice"]},
    )
    assert settled.status_code == 200
    record = settled.json()["record"]
    assert record["payouts"] == {"alice": 200, "bob": 0}
    assert record["rake"] == 0 and record["pot"] == 200
    assert record["final_state_hash"]


# ----------------------------------------------------------------------
# multiplayer (stateless pure dicts; envelope made in one call validates
# in the next only because the client carries the dict, not any state)
# ----------------------------------------------------------------------


def test_multiplayer_envelope_validate_arbitrate_and_transfer_200(client):
    made = client.post(
        f"{BASE}/multiplayer/make-envelope",
        json={
            "seed_material": "world-7",
            "sender_id": "alice",
            "tick": 10,
            "seq": 3,
            "channel": "event",
            "kind": "hit",
            "payload": {"n": 1},
        },
    )
    assert made.status_code == 200
    envelope = made.json()["envelope"]
    assert envelope["id"] == hashlib.sha256(b"world-7|alice|3").hexdigest()[:32]
    assert envelope["v"] == 1 and envelope["seq"] == 3

    validated = client.post(
        f"{BASE}/multiplayer/validate-envelope", json={"envelope": envelope}
    )
    assert validated.status_code == 200
    assert validated.json()["valid"] is True and validated.json()["errors"] == []

    claim = {
        "entity_id": "inv-1",
        "kind": "inventory",
        "claimant_id": "server",
        "client_tick": 100,
        "server_tick": 100,
        "payload": {},
    }
    decided = client.post(f"{BASE}/multiplayer/arbitrate", json={"claim": claim})
    assert decided.status_code == 200
    assert decided.json()["outcome"] == "accept"
    assert decided.json()["reason"] == "server_authority"

    transferred = client.post(
        f"{BASE}/multiplayer/transfer-claim",
        json={
            "claims": {
                "inv-1": {"owner": "alice", "kind": "pickup", "claimed_tick": 1}
            },
            "entity_id": "inv-1",
            "new_owner": "bob",
            "tick": 12,
        },
    )
    assert transferred.status_code == 200
    assert transferred.json()["claims"]["inv-1"] == {
        "owner": "bob",
        "kind": "pickup",
        "claimed_tick": 12,
    }
    assert transferred.json()["event"]["from_owner"] == "alice"


def test_int3g_flag_off_new_segment_503(client, monkeypatch):
    monkeypatch.setenv("GAME_ENGINE_ENABLED", "0")
    resp = client.post(
        f"{BASE}/multiplayer/make-envelope",
        json={
            "seed_material": "world-7",
            "sender_id": "alice",
            "tick": 10,
            "seq": 3,
            "kind": "hit",
            "payload": {},
        },
    )
    assert resp.status_code == 503
    assert "disabled" in resp.json()["detail"]["error"].lower()
