"""TF-NET-01 — realtime arena WebSocket server (multiplayer transport).

Thin transport layer (rule 07): this module owns sockets, rooms and the
server tick only. All replicated-message semantics are the read-only
XM-MP-01/02/03 pure logic in ``common_lib.modules.game_engine.mechanics.
multiplayer`` (``make_envelope`` / ``validate_envelope`` /
``apply_in_order``), imported here and never modified.

Endpoint (mounted by ``ROUTER_DEFINITIONS`` at prefix
``/game-engine/arena``, effective path)::

    WS /api/v1/game-engine/arena/ws?room={roomId}&name={displayName}

Wire contract (TF-NET-02 frontend builds to this — pinned here):

- Query: ``room`` required (missing/blank -> close ``4400`` before
  accept, documented); ``name`` optional, blank/missing -> ``"player"``
  (stripped, truncated to 64 chars). The ``GAME_ENGINE_ENABLED`` parent
  flag is checked FIRST at connect (rule 13 entry-point gate): flag off
  -> close ``4503`` before accept, even if ``room`` is also missing.
- Auth: NONE this slice (documented POC limitation; the registry entry
  therefore uses ``auth: False`` — auth/identity binding is deferred).
- Envelope: every frame in both directions is a multiplayer envelope
  dict ``{v:1, id, ts_tick, seq, sender_id, channel, kind, payload}``
  (``trace_id`` optional, client-supplied only). Server-originated
  envelopes carry ``sender_id="server"`` and a per-room monotonic
  ``seq`` starting at 0 (one increment per server envelope, shared by
  all recipients of a broadcast). Client envelopes are dispatched by
  ``kind`` only; ``channel`` must be a valid channel (``validate_
  envelope``) but is not kind-checked this slice.
- Client -> server kinds:
  - ``input`` (payload ``{x, y, yaw?, speed_mps?, vy?, spawn?}``): ``x``/``y``
    required finite numbers (absolute claimed position — the server
    does NOT integrate velocity); ``yaw`` optional finite number
    (absent keeps the last yaw); ``speed_mps`` optional finite number
    >= 0 (absent/invalid-claim handling below); ``vy`` optional finite
    number, accepted and ignored this slice (stored internally only,
    never in the public player view, never integrated).
  - TF-NET-04 spawn warp handshake: payload key ``spawn: true`` (strict
    JSON boolean true only) on an ``input`` envelope is honoured ONLY
    while the player has never had an input ACCEPTED (still at the
    server spawn ``(0, 0)``, never moved by an accepted input): the
    claimed ``(x, y, yaw)`` is set directly (the speed check is skipped
    for that one input), ``seq`` is consumed normally, no error is
    sent, and the next 10 Hz ``state`` tick publishes the warped
    position (no extra broadcast; no accepted-spawn counter is kept —
    the never-accepted flag below IS the whole state). A ``spawn``
    claim arriving after any accepted input is ignored for positioning
    (the normal speed check applies; the claim buys nothing). Rejected
    inputs (invalid fields, or a speed reject) do NOT consume the
    allowance — the player never moved, so a later spawn claim is
    still honoured; this is what lets a pre-``welcome`` far input
    (speed-rejected) be followed by the client's post-``welcome``
    spawn input. Chat/ping envelopes never affect eligibility (only
    accepted inputs end it), and a fresh connection (new
    ``player`` row at the origin) starts eligible again.
  - ``chat`` (payload ``{text}``): ``text`` required non-blank string.
    Relayed to every OTHER room member as the accepted envelope with
    its payload enriched by the authoritative ``player_id`` / ``id`` /
    ``name`` (``text`` verbatim). The sender does not receive its own
    relay.
  - ``ping`` (payload any dict, usually ``{}``): replied to the sender
    only with kind ``pong``, payload ``{"tick": <room tick>}``.
  - anything else: ``error`` envelope, reason ``unknown_kind:<kind>``.
- Server -> client kinds:
  - ``welcome`` (channel ``system``, joiner only):
    ``{player_id, room, tick, players:[{id, name, x, y, yaw}, ...]}``
    in join order, including the joiner.
  - ``state`` (channel ``state``, broadcast to ALL room members at
    10 Hz): ``{tick, players:[{id, name, x, y, yaw}, ...]}`` — this
    broadcast doubles as the heartbeat/liveness signal (no separate
    WS-level ping frames this slice; client ``ping``/``pong`` drives
    RTT).
  - ``join`` (channel ``system``, to pre-existing members only):
    ``{player_id, id, name, player:{...}, room, players:[...]}``.
  - ``leave`` (channel ``system``, to remaining members only):
    ``{player_id, id, name, player:{...}, room}``.
  - ``chat`` relay (see above), ``pong`` (see above).
  - ``error`` (channel ``system``, to the offending sender only):
    ``{reason, ...}`` — see validation below.
- Sequence enforcement: per-connection buffer fed through
  ``envelope.apply_in_order``. The client MUST use one stable
  ``sender_id`` for the life of the connection and start ``seq`` at 0,
  contiguous across ALL kinds (input/chat/ping share one seq stream).
  The server does not require ``sender_id == player_id`` (the client
  cannot know its ``player_id`` before ``welcome``); recommended
  practice is to wait for ``welcome`` and then use ``player_id``.
  A valid envelope that ``apply_in_order`` accepts CONSUMES its seq
  even when the payload is then rejected (invalid input fields,
  speed reject, unknown kind) — mirroring the replication
  authority-consume pinned decision (XM-MP-03) — so the client's seq
  stream stays contiguous without resync. A gap or duplicate is not
  applied (last accepted position stands and keeps broadcasting via
  the 10 Hz ``state``) and is answered with an ``error`` envelope
  (``gap: expected_seq=<n>`` / ``duplicate``). An INVALID envelope
  (or non-JSON frame) consumes nothing: ``error`` with reason = first
  ``validate_envelope`` code (or ``invalid_json``), and the connection
  STAYS open — no-strike policy, documented: every bad message gets
  its own error envelope, never a disconnect (this slice).
- Speed validation (authoritative positions): constants
  ``SERVER_SPEED_CAP_MPS = 12.0``, ``SERVER_TICK_HZ = 10``,
  ``SPEED_TOLERANCE_M = 0.5``. Effective speed =
  ``min(claimed speed_mps, SERVER_SPEED_CAP_MPS)`` (absent claim ->
  the cap itself). ``dt_ticks = max(1, room_tick - last_accepted_tick)``
  where ``last_accepted_tick`` starts at the join tick and advances
  only on ACCEPTED inputs. Allowed delta =
  ``effective_speed * dt_ticks / SERVER_TICK_HZ + SPEED_TOLERANCE_M``.
  Delta (``hypot(dx, dy)`` from the last accepted position) beyond the
  allowance is a teleport reject: position unchanged,
  ``last_accepted_tick`` unchanged, ``error`` envelope with reason
  exactly ``"speed"`` (payload also carries ``player_id``, the kept
  ``x``/``y`` and ``allowed_delta_m``). The single exception is the
  TF-NET-04 spawn warp above (never-accepted player, ``spawn: true``),
  which skips this check exactly once.
- Rooms: in-memory ``room_id -> {members, tick, server_seq, task}`` in
  this process only (documented limitation — Redis/pubsub fan-out is
  deferred). Joining creates the room (and its 10 Hz tick task);
  disconnect of the last member deletes the room and cancels the task.
  Spawn is ``(0, 0, yaw=0)`` for every player (overlap at the origin
  is a documented POC limitation) until a TF-NET-04 spawn warp or a
  within-cap accepted input moves the player.
"""

from __future__ import annotations

import asyncio
import copy
import json
import logging
import math
import uuid
from typing import Any

from common_lib.modules.game_engine.feature_flags import GAME_ENGINE_ENABLED
from common_lib.modules.game_engine.mechanics.multiplayer.envelope import (
    apply_in_order,
    make_envelope,
    validate_envelope,
)
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

logger = logging.getLogger(__name__)

router = APIRouter(tags=["GameEngine", "Arena"])

#: Close code when the required ``room`` query param is missing/blank.
CLOSE_MISSING_ROOM = 4400
#: Close code when the ``GAME_ENGINE_ENABLED`` parent flag is off.
CLOSE_FEATURE_DISABLED = 4503

#: Authoritative speed cap (m/s) — claims above it are clamped to it.
SERVER_SPEED_CAP_MPS = 12.0
#: Server tick rate; ``state`` broadcasts at this frequency.
SERVER_TICK_HZ = 10
#: Additive slack (metres) on top of the per-tick speed allowance.
SPEED_TOLERANCE_M = 0.5

SERVER_SENDER_ID = "server"

#: room_id -> {"room_id", "tick", "server_seq", "members", "task"}
_ROOMS: dict[str, dict[str, Any]] = {}


# ---------------------------------------------------------------------------
# Small pure helpers
# ---------------------------------------------------------------------------


def _finite_number(value: Any) -> float | None:
    """float(value) for a real finite int/float (bool excluded), else None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _public_player(player: dict[str, Any]) -> dict[str, Any]:
    """The wire player view: exactly ``{id, name, x, y, yaw}``."""
    return {
        "id": player["id"],
        "name": player["name"],
        "x": player["x"],
        "y": player["y"],
        "yaw": player["yaw"],
    }


def _public_players(room: dict[str, Any]) -> list[dict[str, Any]]:
    """All members' public views, in join order."""
    return [_public_player(player) for player in room["members"].values()]


def _server_envelope(
    room: dict[str, Any], channel: str, kind: str, payload: dict[str, Any]
) -> dict[str, Any]:
    """Build the next server envelope for a room (monotonic per-room seq)."""
    seq = room["server_seq"]
    room["server_seq"] = seq + 1
    return make_envelope(
        f"arena:{room['room_id']}",
        SERVER_SENDER_ID,
        room["tick"],
        seq,
        channel,
        kind,
        payload,
    )


# ---------------------------------------------------------------------------
# Send paths (per-player lock so tick/welcome/error sends never interleave)
# ---------------------------------------------------------------------------


async def _send(player: dict[str, Any], envelope: dict[str, Any]) -> None:
    async with player["send_lock"]:
        await player["ws"].send_json(envelope)


async def _send_error(
    player: dict[str, Any],
    room: dict[str, Any],
    reason: str,
    extra: dict[str, Any] | None = None,
) -> None:
    payload: dict[str, Any] = {"reason": reason}
    if extra:
        payload.update(extra)
    envelope = _server_envelope(room, "system", "error", payload)
    await _send(player, envelope)


async def _broadcast(
    room: dict[str, Any],
    envelope: dict[str, Any],
    *,
    exclude: Any = None,
) -> None:
    """Send to a snapshot of the room; a dead member never breaks the room."""
    for ws, player in list(room["members"].items()):
        if exclude is not None and ws is exclude:
            continue
        try:
            await _send(player, envelope)
        except (WebSocketDisconnect, RuntimeError):
            # Dead member socket; its removal runs in the handler finally.
            logger.debug(
                "arena broadcast to a member failed (room=%s player=%s)",
                room["room_id"],
                player["id"],
            )


# ---------------------------------------------------------------------------
# Room tick (10 Hz state broadcast; doubles as heartbeat)
# ---------------------------------------------------------------------------


async def _tick_loop(room_id: str) -> None:
    try:
        while True:
            await asyncio.sleep(1.0 / SERVER_TICK_HZ)
            room = _ROOMS.get(room_id)
            if room is None:
                return
            room["tick"] += 1
            envelope = _server_envelope(
                room,
                "state",
                "state",
                {"tick": room["tick"], "players": _public_players(room)},
            )
            await _broadcast(room, envelope)
    except asyncio.CancelledError:
        return


# ---------------------------------------------------------------------------
# Per-kind payload handling (envelope already accepted by apply_in_order)
# ---------------------------------------------------------------------------


def _apply_input(
    player: dict[str, Any], room: dict[str, Any], payload: dict[str, Any]
) -> dict[str, Any] | None:
    """Validate + apply one ``input`` payload against the authoritative pos.

    Returns an error-payload dict on rejection (position untouched) or
    ``None`` when the input was accepted and stored.
    """
    x = _finite_number(payload.get("x"))
    if x is None:
        return {"reason": "invalid_input:x"}
    y = _finite_number(payload.get("y"))
    if y is None:
        return {"reason": "invalid_input:y"}
    yaw = player["yaw"]
    if "yaw" in payload and payload["yaw"] is not None:
        parsed_yaw = _finite_number(payload["yaw"])
        if parsed_yaw is None:
            return {"reason": "invalid_input:yaw"}
        yaw = parsed_yaw
    vy = player.get("vy", 0.0)
    if "vy" in payload and payload["vy"] is not None:
        parsed_vy = _finite_number(payload["vy"])
        if parsed_vy is None:
            return {"reason": "invalid_input:vy"}
        vy = parsed_vy
    claimed_speed = SERVER_SPEED_CAP_MPS
    if "speed_mps" in payload and payload["speed_mps"] is not None:
        parsed_speed = _finite_number(payload["speed_mps"])
        if parsed_speed is None or parsed_speed < 0:
            return {"reason": "invalid_input:speed_mps"}
        claimed_speed = parsed_speed

    # TF-NET-04 spawn warp: honoured only before the first ACCEPTED
    # input (player still at the server spawn, never moved). Rejected
    # inputs above never reach here and never burn the allowance; a
    # spawn claim after any accepted input falls through to the
    # normal speed check below (claim ignored, no bypass).
    if payload.get("spawn") is True and not player.get("has_accepted_input", False):
        player["x"] = x
        player["y"] = y
        player["yaw"] = yaw
        player["vy"] = vy
        player["last_tick"] = room["tick"]
        player["has_accepted_input"] = True
        return None

    effective_speed = min(claimed_speed, SERVER_SPEED_CAP_MPS)
    dt_ticks = max(1, room["tick"] - player["last_tick"])
    allowed_delta = effective_speed * dt_ticks / SERVER_TICK_HZ + SPEED_TOLERANCE_M
    delta = math.hypot(x - player["x"], y - player["y"])
    if delta > allowed_delta:
        return {
            "reason": "speed",
            "player_id": player["id"],
            "x": player["x"],
            "y": player["y"],
            "allowed_delta_m": allowed_delta,
        }

    player["x"] = x
    player["y"] = y
    player["yaw"] = yaw
    player["vy"] = vy
    player["last_tick"] = room["tick"]
    player["has_accepted_input"] = True
    return None


async def _dispatch(
    player: dict[str, Any],
    room: dict[str, Any],
    accepted: dict[str, Any],
) -> None:
    """Route one accepted envelope by kind (seq already consumed)."""
    kind = accepted["kind"]
    payload = accepted["payload"]
    if kind == "input":
        error = _apply_input(player, room, payload)
        if error is not None:
            reason = error.pop("reason")
            await _send_error(player, room, reason, error)
    elif kind == "chat":
        text = payload.get("text")
        if not (isinstance(text, str) and text.strip()):
            await _send_error(player, room, "invalid_input:text")
            return
        relay = copy.deepcopy(accepted)
        relay["payload"].update(
            {"player_id": player["id"], "id": player["id"], "name": player["name"]}
        )
        await _broadcast(room, relay, exclude=player["ws"])
    elif kind == "ping":
        envelope = _server_envelope(room, "system", "pong", {"tick": room["tick"]})
        await _send(player, envelope)
    else:
        await _send_error(player, room, f"unknown_kind:{kind}")


# ---------------------------------------------------------------------------
# Membership lifecycle
# ---------------------------------------------------------------------------


async def _remove_member(room_id: str, websocket: WebSocket) -> None:
    """Drop a member; broadcast ``leave`` or delete the empty room."""
    room = _ROOMS.get(room_id)
    if room is None:
        return
    player = room["members"].pop(websocket, None)
    if player is None:
        return
    if room["members"]:
        envelope = _server_envelope(
            room,
            "system",
            "leave",
            {
                "player_id": player["id"],
                "id": player["id"],
                "name": player["name"],
                "player": _public_player(player),
                "room": room_id,
            },
        )
        await _broadcast(room, envelope)
        return
    del _ROOMS[room_id]
    task = room.get("task")
    if task is not None and task is not asyncio.current_task():
        task.cancel()
    logger.info("arena room closed room=%s (last member left)", room_id)


# ---------------------------------------------------------------------------
# Endpoint
# ---------------------------------------------------------------------------


@router.websocket("/ws")
async def arena_ws(websocket: WebSocket) -> None:
    """Arena room socket: ``?room={roomId}&name={displayName}``.

    Lifecycle: flag gate (4503) -> room gate (4400) -> accept -> join
    room (spawn at origin) -> ``welcome`` to the joiner, ``join`` to the
    others -> per-frame envelope loop -> disconnect cleanup in
    ``finally`` (``leave`` broadcast / room deletion).
    """
    if not GAME_ENGINE_ENABLED.is_enabled():
        await websocket.close(code=CLOSE_FEATURE_DISABLED)
        return
    room_id = (websocket.query_params.get("room") or "").strip()
    if not room_id:
        await websocket.close(code=CLOSE_MISSING_ROOM)
        return
    name = (websocket.query_params.get("name") or "").strip()[:64] or "player"

    await websocket.accept()

    room = _ROOMS.get(room_id)
    created = room is None
    if created:
        room = {
            "room_id": room_id,
            "tick": 0,
            "server_seq": 0,
            "members": {},
            "task": None,
        }
        _ROOMS[room_id] = room

    player: dict[str, Any] = {
        "id": str(uuid.uuid4()),
        "name": name,
        "x": 0.0,
        "y": 0.0,
        "yaw": 0.0,
        "vy": 0.0,
        "ws": websocket,
        "buffer": [],
        "last_tick": room["tick"],
        # TF-NET-04: spawn-warp eligibility ends at the first accepted
        # input; internal only (never in the public player view).
        "has_accepted_input": False,
        "send_lock": asyncio.Lock(),
    }
    room["members"][websocket] = player
    if created:
        room["task"] = asyncio.create_task(_tick_loop(room_id))

    try:
        logger.info(
            "arena player joined room=%s player=%s members=%d",
            room_id,
            player["id"],
            len(room["members"]),
        )
        welcome = _server_envelope(
            room,
            "system",
            "welcome",
            {
                "player_id": player["id"],
                "room": room_id,
                "tick": room["tick"],
                "players": _public_players(room),
            },
        )
        await _send(player, welcome)
        join = _server_envelope(
            room,
            "system",
            "join",
            {
                "player_id": player["id"],
                "id": player["id"],
                "name": name,
                "player": _public_player(player),
                "room": room_id,
                "players": _public_players(room),
            },
        )
        await _broadcast(room, join, exclude=websocket)

        while True:
            raw = await websocket.receive_text()
            try:
                env = json.loads(raw)
            except (json.JSONDecodeError, ValueError):
                await _send_error(player, room, "invalid_json")
                continue
            errors = validate_envelope(env)
            if errors:
                await _send_error(player, room, errors[0], {"errors": errors})
                continue
            accepted, status = apply_in_order(player["buffer"], env)
            if accepted is None:
                await _send_error(player, room, status)
                continue
            await _dispatch(player, room, accepted)
    except WebSocketDisconnect:
        pass
    except Exception:
        logger.exception(
            "arena handler failed room=%s player=%s", room_id, player["id"]
        )
    finally:
        await _remove_member(room_id, websocket)


__all__ = [
    "CLOSE_FEATURE_DISABLED",
    "CLOSE_MISSING_ROOM",
    "SERVER_SPEED_CAP_MPS",
    "SERVER_TICK_HZ",
    "SPEED_TOLERANCE_M",
    "router",
]
