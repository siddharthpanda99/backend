from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect, status
import json
import logging
import time
from datetime import datetime, timedelta
from typing import Dict, Any, Optional

from common_lib.modules.workflows.debug.session_manager import (
    DEFAULT_WAIT_FOR_RESUME_TIMEOUT_SECONDS,
    get_debug_session_manager,
    DebugSessionStatus,
)

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get("/parallel-trace")
def get_mock_parallel_trace():
    """
    Simulates a SOTA Parallel Agentic Execution Trace.
    Demonstrates:
    1. Input Planning (Sequence)
    2. Parallel Fan-out (2 concurrent sub-agents)
    3. Async Context Merging
    4. Final Response Generation
    """
    base_time = datetime.now()

    spans = [
        {
            "id": "span-1",
            "node_id": "InputPlanner",
            "status": "COMPLETED",
            "duration": 1.2,
            "timestamp": (base_time - timedelta(seconds=10)).strftime("%H:%M:%S"),
            "type": "NODE",
        },
        {
            "id": "span-2",
            "node_id": "ParallelOrchestrator",
            "status": "COMPLETED",
            "duration": 3.5,
            "timestamp": (base_time - timedelta(seconds=8)).strftime("%H:%M:%S"),
            "type": "PLANNER",
        },
        {
            "id": "span-3",
            "node_id": "SubAgent-VibeCheck",
            "status": "COMPLETED",
            "duration": 2.1,
            "timestamp": (base_time - timedelta(seconds=7)).strftime("%H:%M:%S"),
            "type": "SUB_AGENT",
            "parent_id": "span-2",
        },
        {
            "id": "span-4",
            "node_id": "SubAgent-DataLookup",
            "status": "COMPLETED",
            "duration": 2.8,
            "timestamp": (base_time - timedelta(seconds=7)).strftime("%H:%M:%S"),
            "type": "SUB_AGENT",
            "parent_id": "span-2",
        },
        {
            "id": "span-5",
            "node_id": "AsyncContextMerger",
            "status": "COMPLETED",
            "duration": 0.4,
            "timestamp": (base_time - timedelta(seconds=4)).strftime("%H:%M:%S"),
            "type": "MERGER",
        },
        {
            "id": "span-6",
            "node_id": "FinalResponse",
            "status": "COMPLETED",
            "duration": 0.9,
            "timestamp": (base_time - timedelta(seconds=3)).strftime("%H:%M:%S"),
            "type": "NODE",
        },
    ]

    return spans


# ── Wave 2: WebSocket debug session (frontend useDebugSession protocol) ──────
#
# The frontend hook (platform-demo .../hooks/useDebugSession.ts) dials
# ``ws://<host>/api/v1/debug/session/`` (API_CONFIG.DEBUG.SESSION) and speaks
# only WebSocket JSON messages — there is no HTTP pause/resume call in the
# hook. This router (prefix ``/debug``) is therefore the canonical home:
# the ``/session/`` WebSocket below serves that exact URL, delegating
# pause/resume to DebugSessionManager (common_lib). New behaviour is gated
# by WORKFLOW_DEBUG_ROUTES (default OFF); the pre-existing HTTP
# start/status/resume/clear routes below are unchanged either way.
#
# Client → server message types (hook controls):
#   heartbeat | continue | step_over | step_into | step_out | pause | stop
#   add_breakpoint {breakpoint} | remove_breakpoint {breakpoint_id}
#   update_breakpoint {breakpoint_id, condition}
#   add_watch {variable_name} | remove_watch {variable_name}
# Server → client message types (hook onmessage switch):
#   session_start | session_update | session_end | node_state |
#   breakpoint_hit | error
# continue/step_* all resume the manager session (the manager has no
# step granularity; resuming runs until the next breakpoint pause). A
# paused worker blocked in wait_for_resume is bounded by the Wave 0 30s
# default — on timeout it proceeds without a resume and returns False;
# the pause acknowledgement carries that ceiling as
# ``resume_timeout_seconds`` so clients can explain it.


def _debug_routes_enabled() -> bool:
    """Wave 2 gate (default OFF): debug WS + HTTP pause routes."""
    from common_lib.modules.workflows.feature_flags import (
        is_workflow_debug_routes_enabled,
    )

    return is_workflow_debug_routes_enabled()


def _debug_session_update(ctx: Dict[str, Any], status_value: str) -> Dict[str, Any]:
    return {
        "type": "session_update",
        "session_id": ctx.get("session_id"),
        "session": {"status": status_value},
    }


def handle_debug_message(message: Any, ctx: Dict[str, Any], manager: Any) -> list:
    """Translate one hook control message into manager ops + replies.

    Pure transport shaping (no I/O): ``ctx`` carries this connection's
    ``workflow_id``/``session_id``/breakpoints/watches/status and is
    mutated in place. Returns the JSON messages to send back.
    """
    workflow_id = str(ctx.get("workflow_id") or "default")
    session_id = ctx.get("session_id")
    if not isinstance(message, dict):
        return [{"type": "error", "error": "Debug message must be a JSON object"}]

    msg_type = str(message.get("type") or "")

    if msg_type == "heartbeat":
        return []

    if msg_type in ("continue", "resume", "step_over", "step_into", "step_out"):
        manager.resume_session(workflow_id)
        ctx["status"] = "running"
        return [_debug_session_update(ctx, "running")]

    if msg_type == "pause":
        node_id = message.get("node_id") or ctx.get("current_node_id") or ""
        manager.pause_session(workflow_id, str(node_id), {}, "paused_by_client")
        ctx["current_node_id"] = str(node_id) or None
        ctx["status"] = "paused"
        reply = _debug_session_update(ctx, "paused")
        reply["node_id"] = str(node_id) or None
        reply["resume_timeout_seconds"] = DEFAULT_WAIT_FOR_RESUME_TIMEOUT_SECONDS
        return [reply]

    if msg_type == "stop":
        manager.clear_session(workflow_id)
        ctx["status"] = "completed"
        return [
            {"type": "session_end", "session_id": session_id, "status": "completed"}
        ]

    if msg_type == "add_breakpoint":
        breakpoint = (
            message.get("breakpoint")
            if isinstance(message.get("breakpoint"), dict)
            else {}
        )
        bp_id = (
            breakpoint.get("id")
            or message.get("breakpoint_id")
            or f"bp_{breakpoint.get('nodeId') or message.get('node_id') or 'unknown'}"
        )
        breakpoints = ctx.setdefault("breakpoints", {})
        breakpoints[str(bp_id)] = {
            "id": str(bp_id),
            "nodeId": breakpoint.get("nodeId") or message.get("node_id"),
            "enabled": breakpoint.get("enabled", True),
            "condition": breakpoint.get("condition"),
        }
        return [_debug_session_update(ctx, str(ctx.get("status") or "running"))]

    if msg_type == "remove_breakpoint":
        breakpoints = ctx.setdefault("breakpoints", {})
        breakpoints.pop(str(message.get("breakpoint_id") or ""), None)
        return [_debug_session_update(ctx, str(ctx.get("status") or "running"))]

    if msg_type == "update_breakpoint":
        breakpoints = ctx.setdefault("breakpoints", {})
        entry = breakpoints.get(str(message.get("breakpoint_id") or ""))
        if isinstance(entry, dict):
            entry["condition"] = message.get("condition")
        return [_debug_session_update(ctx, str(ctx.get("status") or "running"))]

    if msg_type in ("add_watch", "remove_watch"):
        watches = ctx.setdefault("watches", [])
        variable_name = message.get("variable_name")
        if variable_name:
            if msg_type == "add_watch" and variable_name not in watches:
                watches.append(variable_name)
            elif msg_type == "remove_watch" and variable_name in watches:
                watches.remove(variable_name)
        return [_debug_session_update(ctx, str(ctx.get("status") or "running"))]

    return [
        {
            "type": "error",
            "session_id": session_id,
            "error": f"Unknown debug message type: {msg_type or '<missing>'}",
        }
    ]


@router.websocket("/session/")
async def debug_session_websocket(websocket: WebSocket):
    """Debug-session WebSocket spoken by frontend ``useDebugSession``.

    URL (with the ``/api/v1`` mount + this router's ``/debug`` prefix):
    ``/api/v1/debug/session/`` — optionally ``?workflow_id=<id>``
    (defaults to ``"default"``; the hook itself sends no query param and
    adopts the workflow id from the ``session_start`` reply).
    """
    if not _debug_routes_enabled():
        await websocket.accept()
        await websocket.close(code=1008, reason="Workflow debug routes disabled")
        return

    workflow_id = websocket.query_params.get("workflow_id") or "default"
    await websocket.accept()
    manager = get_debug_session_manager()
    session = manager.start_session(workflow_id)
    ctx: Dict[str, Any] = {
        "workflow_id": workflow_id,
        "session_id": session.session_id,
        "breakpoints": {},
        "watches": [],
        "status": "running",
        "current_node_id": None,
    }
    await websocket.send_json(
        {
            "type": "session_start",
            "session_id": session.session_id,
            "workflow_id": workflow_id,
            "variables": {},
        }
    )
    try:
        while True:
            raw = await websocket.receive_text()
            try:
                message = json.loads(raw)
            except (ValueError, TypeError):
                await websocket.send_json(
                    {"type": "error", "error": "Invalid JSON debug message"}
                )
                continue
            for outgoing in handle_debug_message(message, ctx, manager):
                await websocket.send_json(outgoing)
            if ctx.get("status") == "completed":
                break
    except WebSocketDisconnect:
        logger.info("debug session websocket disconnected workflow=%s", workflow_id)


@router.post("/session/{workflow_id}/start", tags=["Debug"])
def start_debug_session_route(workflow_id: str):
    debug_manager = get_debug_session_manager()
    session = debug_manager.start_session(workflow_id)
    return {
        "session_id": session.session_id,
        "workflow_id": session.workflow_id,
        "status": session.status,
    }


@router.get("/session/{workflow_id}/status", tags=["Debug"])
def get_debug_session_status_route(workflow_id: str):
    debug_manager = get_debug_session_manager()
    session = debug_manager.get_session(workflow_id)
    if not session:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No debug session found for workflow ID: {workflow_id}",
        )
    return {
        "session_id": session.session_id,
        "workflow_id": session.workflow_id,
        "status": session.status,
        "current_node_id": session.current_node_id,
        "state_vars": session.state_vars,
        "pause_reason": session.pause_reason,
        "last_updated": session.last_updated,
    }


@router.post("/session/{workflow_id}/resume", tags=["Debug"])
def resume_debug_session_route(workflow_id: str):
    debug_manager = get_debug_session_manager()
    session = debug_manager.get_session(workflow_id)
    if not session:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No debug session found for workflow ID: {workflow_id}",
        )

    if session.status != DebugSessionStatus.PAUSED:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Workflow {workflow_id} is not paused. Current status: {session.status}",
        )

    debug_manager.resume_session(workflow_id)
    return {
        "message": f"Workflow {workflow_id} resumed.",
        "status": DebugSessionStatus.RUNNING,
    }


@router.post("/session/{workflow_id}/pause", tags=["Debug"])
def pause_debug_session_route(
    workflow_id: str, payload: Optional[Dict[str, Any]] = None
):
    """Pause a debug session (Wave 2, gated by WORKFLOW_DEBUG_ROUTES).

    HTTP counterpart of the hook's ``pause`` WS control, for clients that
    drive sessions without a socket. Optional JSON body:
    ``{node_id?, state_vars?, pause_reason?}``. A worker blocked in
    ``wait_for_resume`` for this workflow unblocks on resume, or proceeds
    after the bounded timeout (see ``resume_timeout_seconds``).
    """
    if not _debug_routes_enabled():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Workflow debug routes are disabled",
        )
    debug_manager = get_debug_session_manager()
    session = debug_manager.get_session(workflow_id)
    if not session:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No debug session found for workflow ID: {workflow_id}",
        )

    body = payload if isinstance(payload, dict) else {}
    node_id = body.get("node_id") or session.current_node_id or ""
    state_vars = (
        body.get("state_vars") if isinstance(body.get("state_vars"), dict) else {}
    )
    debug_manager.pause_session(
        workflow_id,
        str(node_id),
        state_vars,
        str(body.get("pause_reason") or "paused_by_client"),
    )
    return {
        "message": f"Workflow {workflow_id} paused.",
        "session_id": session.session_id,
        "workflow_id": workflow_id,
        "status": DebugSessionStatus.PAUSED,
        "current_node_id": str(node_id) or None,
        "resume_timeout_seconds": DEFAULT_WAIT_FOR_RESUME_TIMEOUT_SECONDS,
    }


@router.post("/session/{workflow_id}/clear", tags=["Debug"])
def clear_debug_session_route(workflow_id: str):
    debug_manager = get_debug_session_manager()
    session = debug_manager.get_session(workflow_id)
    if not session:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No debug session found for workflow ID: {workflow_id}",
        )

    debug_manager.clear_session(workflow_id)
    return {
        "message": f"Debug session for workflow {workflow_id} cleared.",
        "status": DebugSessionStatus.IDLE,
    }
