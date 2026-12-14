"""TF-NET-01 — arena WebSocket transport tests (FastAPI TestClient).

Minimal app mounting ONLY the arena router at its registry prefix
``/api/v1/game-engine/arena`` (sibling conftest pattern; the shared
conftest's ``client`` mounts terraforge only, so this file defines its
own ``arena_client``). The shared conftest autouse fixture sets
``GAME_ENGINE_ENABLED=1``; the flag-off test overrides it to ``0``.

Wire contract under test is pinned in
``app/modules/game_engine/routes/arena_ws_router.py``'s module
docstring. Each test uses a unique room id (module-level ``_ROOMS`` is
process state shared across tests in the run).
"""

from __future__ import annotations

import time
import uuid

import pytest
from app.modules.game_engine.routes import arena_ws_router as arena_mod
from common_lib.modules.game_engine.mechanics.multiplayer.envelope import (
    make_envelope,
)
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect


def _room() -> str:
    return f"arena-test-{uuid.uuid4().hex[:12]}"


@pytest.fixture()
def arena_client() -> TestClient:
    app = FastAPI()
    app.include_router(arena_mod.router, prefix="/api/v1/game-engine/arena")
    with TestClient(app) as client:
        yield client


def _url(room: str, name: str) -> str:
    return f"/api/v1/game-engine/arena/ws?room={room}&name={name}"


def _recv_until(ws, kind: str, *, limit: int = 100) -> dict:
    """Drain (interleaved 10 Hz ``state`` frames) until ``kind`` arrives."""
    for _ in range(limit):
        message = ws.receive_json()
        if message.get("kind") == kind:
            return message
    raise AssertionError(f"never received kind={kind!r}")


def _recv_state_where(ws, predicate, *, limit: int = 100) -> dict:
    for _ in range(limit):
        message = ws.receive_json()
        if message.get("kind") == "state" and predicate(message["payload"]):
            return message
    raise AssertionError("never received a matching state frame")


class _ArenaPeer:
    """One connected client with its envelope seq stream (from 0)."""

    def __init__(self, ws, player_id: str):
        self.ws = ws
        self.player_id = player_id
        self.seq = 0

    def send(self, kind: str, payload: dict, channel: str = "event", seq=None):
        use_seq = self.seq if seq is None else seq
        if seq is None:
            self.seq += 1
        env = make_envelope(
            "arena-test", self.player_id, 0, use_seq, channel, kind, payload
        )
        self.ws.send_json(env)
        return env


def _welcome_peer(client: TestClient, room: str, name: str):
    ctx = client.websocket_connect(_url(room, name))
    ws = ctx.__enter__()
    welcome = _recv_until(ws, "welcome")
    return ctx, _ArenaPeer(ws, welcome["payload"]["player_id"]), welcome


def _player_in_state(state_payload: dict, player_id: str) -> dict:
    for player in state_payload["players"]:
        if player["id"] == player_id:
            return player
    raise AssertionError(f"player {player_id} not in state players")


# ---------------------------------------------------------------------------
# Welcome / presence
# ---------------------------------------------------------------------------


def test_two_clients_same_room_welcome_both_and_join_presence(arena_client):
    room = _room()
    ctx_a, peer_a, welcome_a = _welcome_peer(arena_client, room, "Alice")
    try:
        assert welcome_a["sender_id"] == "server"
        assert welcome_a["payload"]["room"] == room
        assert [p["name"] for p in welcome_a["payload"]["players"]] == ["Alice"]

        ctx_b, peer_b, welcome_b = _welcome_peer(arena_client, room, "Bob")
        try:
            players = welcome_b["payload"]["players"]
            assert [p["name"] for p in players] == ["Alice", "Bob"]
            assert players[0]["id"] == peer_a.player_id
            assert players[1]["id"] == peer_b.player_id
            assert all(set(p) == {"id", "name", "x", "y", "yaw"} for p in players)

            join = _recv_until(peer_a.ws, "join")
            assert join["payload"]["player_id"] == peer_b.player_id
            assert join["payload"]["name"] == "Bob"
        finally:
            ctx_b.__exit__(None, None, None)
    finally:
        ctx_a.__exit__(None, None, None)


# ---------------------------------------------------------------------------
# Movement within the speed cap + speedhack rejection
# ---------------------------------------------------------------------------


def test_move_within_cap_other_client_receives_state(arena_client):
    room = _room()
    ctx_a, peer_a, _ = _welcome_peer(arena_client, room, "Alice")
    ctx_b, peer_b, _ = _welcome_peer(arena_client, room, "Bob")
    try:
        peer_a.send(
            "input",
            {"x": 0.5, "y": 0.0, "yaw": 0.1, "speed_mps": 6.0},
            channel="state",
        )
        state = _recv_state_where(
            peer_b.ws,
            lambda p: _player_in_state(p, peer_a.player_id)["x"] == 0.5,
        )
        moved = _player_in_state(state["payload"], peer_a.player_id)
        assert moved["y"] == 0.0
        assert moved["yaw"] == 0.1
    finally:
        ctx_b.__exit__(None, None, None)
        ctx_a.__exit__(None, None, None)


def test_speedhack_input_rejected_keeps_last_position(arena_client):
    room = _room()
    ctx_a, peer_a, _ = _welcome_peer(arena_client, room, "Alice")
    ctx_b, peer_b, _ = _welcome_peer(arena_client, room, "Bob")
    try:
        peer_a.send(
            "input",
            {"x": 100.0, "y": 0.0, "yaw": 0.0, "speed_mps": 100.0},
            channel="state",
        )
        error = _recv_until(peer_a.ws, "error")
        assert error["payload"]["reason"] == "speed"
        assert error["payload"]["x"] == 0.0

        state = _recv_until(peer_b.ws, "state")
        assert _player_in_state(state["payload"], peer_a.player_id)["x"] == 0.0

        # Connection stays usable; the rejected input consumed seq 0.
        peer_a.send("ping", {}, channel="system")
        pong = _recv_until(peer_a.ws, "pong")
        assert pong["payload"]["tick"] >= 0
    finally:
        ctx_b.__exit__(None, None, None)
        ctx_a.__exit__(None, None, None)


def test_seq_gap_keeps_last_position_then_fill_accepted(arena_client):
    room = _room()
    ctx_a, peer_a, _ = _welcome_peer(arena_client, room, "Alice")
    ctx_b, peer_b, _ = _welcome_peer(arena_client, room, "Bob")
    try:
        peer_a.send(
            "input",
            {"x": 0.5, "y": 0.0, "speed_mps": 6.0},
            channel="state",
            seq=5,
        )
        error = _recv_until(peer_a.ws, "error")
        assert error["payload"]["reason"].startswith("gap:")
        state = _recv_until(peer_b.ws, "state")
        assert _player_in_state(state["payload"], peer_a.player_id)["x"] == 0.0

        peer_a.send(
            "input",
            {"x": 0.5, "y": 0.0, "speed_mps": 6.0},
            channel="state",
            seq=0,
        )
        peer_a.seq = 1
        state = _recv_state_where(
            peer_b.ws,
            lambda p: _player_in_state(p, peer_a.player_id)["x"] == 0.5,
        )
        assert state["payload"]["players"]
    finally:
        ctx_b.__exit__(None, None, None)
        ctx_a.__exit__(None, None, None)


# ---------------------------------------------------------------------------
# Chat relay
# ---------------------------------------------------------------------------


def test_chat_relay_to_other_members_only(arena_client):
    room = _room()
    ctx_a, peer_a, _ = _welcome_peer(arena_client, room, "Alice")
    ctx_b, peer_b, _ = _welcome_peer(arena_client, room, "Bob")
    try:
        peer_a.send("chat", {"text": "hello arena"}, channel="chat")
        relay = _recv_until(peer_b.ws, "chat")
        assert relay["sender_id"] == peer_a.player_id
        assert relay["payload"]["text"] == "hello arena"
        assert relay["payload"]["player_id"] == peer_a.player_id
        assert relay["payload"]["name"] == "Alice"

        # The sender does not receive its own relay (states only here).
        for _ in range(3):
            assert peer_a.ws.receive_json()["kind"] != "chat"
    finally:
        ctx_b.__exit__(None, None, None)
        ctx_a.__exit__(None, None, None)


# ---------------------------------------------------------------------------
# Invalid envelope: error envelope, connection stays (no-strike)
# ---------------------------------------------------------------------------


def test_invalid_envelope_error_kind_and_connection_stays(arena_client):
    room = _room()
    ctx_a, peer_a, _ = _welcome_peer(arena_client, room, "Alice")
    try:
        peer_a.ws.send_json({"nope": 1})
        error = _recv_until(peer_a.ws, "error")
        assert error["kind"] == "error"
        assert error["payload"]["reason"] == "missing_field:v"

        # No seq was consumed by the invalid frame: ping at seq 0 works.
        peer_a.send("ping", {}, channel="system")
        _recv_until(peer_a.ws, "pong")
    finally:
        ctx_a.__exit__(None, None, None)


# ---------------------------------------------------------------------------
# Leave presence + room cleanup
# ---------------------------------------------------------------------------


def test_leave_presence_broadcast_on_disconnect(arena_client):
    room = _room()
    ctx_a, peer_a, _ = _welcome_peer(arena_client, room, "Alice")
    ctx_b, peer_b, _ = _welcome_peer(arena_client, room, "Bob")
    try:
        ctx_b.__exit__(None, None, None)
        leave = _recv_until(peer_a.ws, "leave")
        assert leave["payload"]["player_id"] == peer_b.player_id
        assert leave["payload"]["name"] == "Bob"
    finally:
        ctx_a.__exit__(None, None, None)


def test_room_deleted_after_last_member_disconnects(arena_client):
    room = _room()
    ctx_a, _peer_a, _ = _welcome_peer(arena_client, room, "Alice")
    assert room in arena_mod._ROOMS
    ctx_a.__exit__(None, None, None)
    deadline = time.monotonic() + 2.0
    while room in arena_mod._ROOMS and time.monotonic() < deadline:
        time.sleep(0.02)
    assert room not in arena_mod._ROOMS


# ---------------------------------------------------------------------------
# Connect gates: missing room (4400) / flag off (4503)
# ---------------------------------------------------------------------------


def test_missing_room_close_4400(arena_client):
    with (
        pytest.raises(WebSocketDisconnect) as excinfo,
        arena_client.websocket_connect("/api/v1/game-engine/arena/ws?name=Alice"),
    ):
        pass
    assert excinfo.value.code == 4400


def test_flag_off_close_4503(arena_client, monkeypatch):
    monkeypatch.setenv("GAME_ENGINE_ENABLED", "0")
    with (
        pytest.raises(WebSocketDisconnect) as excinfo,
        arena_client.websocket_connect(_url(_room(), "Alice")),
    ):
        pass
    assert excinfo.value.code == 4503


# ---------------------------------------------------------------------------
# TF-NET-04 — spawn warp handshake (first accepted input only)
# ---------------------------------------------------------------------------


def test_spawn_warp_first_input_accepted_then_second_far_rejected(arena_client):
    room = _room()
    ctx_a, peer_a, _ = _welcome_peer(arena_client, room, "Alice")
    ctx_b, peer_b, _ = _welcome_peer(arena_client, room, "Bob")
    try:
        # Fresh connection: spawn:true warps straight to the claimed
        # walkthrough-style position (far beyond any speed allowance).
        peer_a.send(
            "input",
            {"x": 50.0, "y": -30.0, "yaw": 0.5, "speed_mps": 0.0, "spawn": True},
            channel="state",
        )
        state = _recv_state_where(
            peer_b.ws,
            lambda p: _player_in_state(p, peer_a.player_id)["x"] == 50.0,
        )
        warped = _player_in_state(state["payload"], peer_a.player_id)
        assert warped["y"] == -30.0
        assert warped["yaw"] == 0.5

        # A second far input gets no warp: normal speed check rejects.
        peer_a.send(
            "input",
            {"x": 150.0, "y": -30.0, "yaw": 0.5, "speed_mps": 12.0},
            channel="state",
        )
        error = _recv_until(peer_a.ws, "error")
        assert error["payload"]["reason"] == "speed"
        assert error["payload"]["x"] == 50.0
        assert error["payload"]["y"] == -30.0

        state = _recv_until(peer_b.ws, "state")
        kept = _player_in_state(state["payload"], peer_a.player_id)
        assert (kept["x"], kept["y"]) == (50.0, -30.0)
    finally:
        ctx_b.__exit__(None, None, None)
        ctx_a.__exit__(None, None, None)


def test_spawn_claim_as_second_input_does_not_bypass(arena_client):
    room = _room()
    ctx_a, peer_a, _ = _welcome_peer(arena_client, room, "Alice")
    ctx_b, peer_b, _ = _welcome_peer(arena_client, room, "Bob")
    try:
        # First input accepted normally (within cap, no spawn claim).
        peer_a.send(
            "input",
            {"x": 0.5, "y": 0.0, "speed_mps": 6.0},
            channel="state",
        )
        _recv_state_where(
            peer_b.ws,
            lambda p: _player_in_state(p, peer_a.player_id)["x"] == 0.5,
        )

        # spawn:true now buys nothing: speed check applies, rejected.
        peer_a.send(
            "input",
            {"x": 80.0, "y": 0.0, "speed_mps": 12.0, "spawn": True},
            channel="state",
        )
        error = _recv_until(peer_a.ws, "error")
        assert error["payload"]["reason"] == "speed"
        assert error["payload"]["x"] == 0.5

        state = _recv_until(peer_b.ws, "state")
        assert _player_in_state(state["payload"], peer_a.player_id)["x"] == 0.5
    finally:
        ctx_b.__exit__(None, None, None)
        ctx_a.__exit__(None, None, None)


def test_non_spawn_first_far_input_still_rejected(arena_client):
    # TF-NET-01 regression pin: without spawn:true a far first input
    # is still a speed reject (position pinned at the server spawn).
    room = _room()
    ctx_a, peer_a, _ = _welcome_peer(arena_client, room, "Alice")
    ctx_b, peer_b, _ = _welcome_peer(arena_client, room, "Bob")
    try:
        peer_a.send(
            "input",
            {"x": 50.0, "y": -30.0, "yaw": 0.0, "speed_mps": 12.0},
            channel="state",
        )
        error = _recv_until(peer_a.ws, "error")
        assert error["payload"]["reason"] == "speed"
        assert (error["payload"]["x"], error["payload"]["y"]) == (0.0, 0.0)

        state = _recv_until(peer_b.ws, "state")
        kept = _player_in_state(state["payload"], peer_a.player_id)
        assert (kept["x"], kept["y"]) == (0.0, 0.0)
    finally:
        ctx_b.__exit__(None, None, None)
        ctx_a.__exit__(None, None, None)


def test_spawn_after_speed_reject_still_honoured(arena_client):
    # Eligibility = never had an ACCEPTED input: a pre-welcome far
    # input that was speed-rejected leaves the player at the server
    # spawn, so the post-welcome spawn warp still lands.
    room = _room()
    ctx_a, peer_a, _ = _welcome_peer(arena_client, room, "Alice")
    ctx_b, peer_b, _ = _welcome_peer(arena_client, room, "Bob")
    try:
        peer_a.send(
            "input",
            {"x": 50.0, "y": -30.0, "speed_mps": 0.0},
            channel="state",
        )
        error = _recv_until(peer_a.ws, "error")
        assert error["payload"]["reason"] == "speed"

        peer_a.send(
            "input",
            {"x": 50.0, "y": -30.0, "yaw": 0.25, "speed_mps": 0.0, "spawn": True},
            channel="state",
        )
        state = _recv_state_where(
            peer_b.ws,
            lambda p: _player_in_state(p, peer_a.player_id)["x"] == 50.0,
        )
        warped = _player_in_state(state["payload"], peer_a.player_id)
        assert warped["y"] == -30.0
        assert warped["yaw"] == 0.25
    finally:
        ctx_b.__exit__(None, None, None)
        ctx_a.__exit__(None, None, None)
