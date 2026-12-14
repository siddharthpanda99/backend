"""Wave 2: debug-session WS protocol server side + gated HTTP pause.

``handle_debug_message`` is the pure transport translator the WebSocket
handler delegates to (handler-level fakes, no app boot / socket): it
must speak exactly the message protocol of the frontend
``useDebugSession`` hook — client types ``continue``/``step_over``/
``step_into``/``step_out``/``pause``/``stop``/``add_breakpoint``/
``remove_breakpoint``/``update_breakpoint``/``add_watch``/``remove_watch``/
``heartbeat``; server types ``session_update``/``session_end``/``error``
(plus ``session_start`` sent on connect by the handler itself).

Uses the real in-memory ``DebugSessionManager`` so pause→resume really
unblocks ``wait_for_resume`` and the Wave 0 bounded-timeout semantics
are exercised end to end.
"""

import threading
import time

import pytest
from fastapi import HTTPException

import importlib

# NOTE: ``routes/__init__.py`` re-exports the APIRouter as ``router``, which
# shadows the submodule attribute — import_module returns the real module.
debug_router = importlib.import_module("app.modules.debug.routes.router")
from common_lib.modules.workflows.debug.session_manager import (
    DEFAULT_WAIT_FOR_RESUME_TIMEOUT_SECONDS,
    DebugSessionManager,
    DebugSessionStatus,
)


WORKFLOW_ID = "wf-debug-wave2"


def _ctx(manager):
    session = manager.start_session(WORKFLOW_ID)
    return {
        "workflow_id": WORKFLOW_ID,
        "session_id": session.session_id,
        "breakpoints": {},
        "watches": [],
        "status": "running",
        "current_node_id": None,
    }


def test_pause_message_pauses_manager_and_reports_timeout_ceiling():
    manager = DebugSessionManager()
    ctx = _ctx(manager)
    replies = debug_router.handle_debug_message(
        {"type": "pause", "session_id": ctx["session_id"], "node_id": "node-7"},
        ctx,
        manager,
    )
    assert replies[0]["type"] == "session_update"
    assert replies[0]["session"]["status"] == "paused"
    assert replies[0]["resume_timeout_seconds"] == (
        DEFAULT_WAIT_FOR_RESUME_TIMEOUT_SECONDS
    )
    session = manager.get_session(WORKFLOW_ID)
    assert session.status == DebugSessionStatus.PAUSED
    assert session.current_node_id == "node-7"


def test_continue_after_pause_unblocks_wait_for_resume():
    manager = DebugSessionManager()
    ctx = _ctx(manager)
    debug_router.handle_debug_message({"type": "pause", "node_id": "n1"}, ctx, manager)

    outcome = {}

    def _wait():
        outcome["resumed"] = manager.wait_for_resume(WORKFLOW_ID, timeout=2.0)

    waiter = threading.Thread(target=_wait)
    waiter.start()
    time.sleep(0.05)
    assert waiter.is_alive()

    replies = debug_router.handle_debug_message(
        {"type": "continue", "session_id": ctx["session_id"]}, ctx, manager
    )
    waiter.join(timeout=2.0)
    assert not waiter.is_alive()
    assert outcome["resumed"] is True
    assert replies[0]["session"]["status"] == "running"
    assert manager.get_session(WORKFLOW_ID).status == DebugSessionStatus.RUNNING


@pytest.mark.parametrize("step_type", ["step_over", "step_into", "step_out", "resume"])
def test_step_controls_also_resume(step_type):
    manager = DebugSessionManager()
    ctx = _ctx(manager)
    debug_router.handle_debug_message({"type": "pause"}, ctx, manager)
    replies = debug_router.handle_debug_message({"type": step_type}, ctx, manager)
    assert replies[0]["session"]["status"] == "running"
    # Resume event is set again, so a bounded wait returns immediately.
    assert manager.wait_for_resume(WORKFLOW_ID, timeout=0.05) is True


def test_pause_without_resume_times_out_boundedly():
    manager = DebugSessionManager()
    ctx = _ctx(manager)
    debug_router.handle_debug_message({"type": "pause"}, ctx, manager)
    started = time.monotonic()
    resumed = manager.wait_for_resume(WORKFLOW_ID, timeout=0.05)
    assert resumed is False
    assert time.monotonic() - started < 1.0


def test_breakpoint_add_update_remove_toggle_semantics():
    manager = DebugSessionManager()
    ctx = _ctx(manager)
    replies = debug_router.handle_debug_message(
        {
            "type": "add_breakpoint",
            "session_id": ctx["session_id"],
            "breakpoint": {
                "id": "bp_1",
                "nodeId": "node-3",
                "enabled": True,
                "hitCount": 0,
            },
        },
        ctx,
        manager,
    )
    assert replies[0]["type"] == "session_update"
    assert ctx["breakpoints"]["bp_1"]["nodeId"] == "node-3"

    debug_router.handle_debug_message(
        {
            "type": "update_breakpoint",
            "session_id": ctx["session_id"],
            "breakpoint_id": "bp_1",
            "condition": "x > 1",
        },
        ctx,
        manager,
    )
    assert ctx["breakpoints"]["bp_1"]["condition"] == "x > 1"

    debug_router.handle_debug_message(
        {"type": "remove_breakpoint", "breakpoint_id": "bp_1"}, ctx, manager
    )
    assert "bp_1" not in ctx["breakpoints"]


def test_watch_add_remove():
    manager = DebugSessionManager()
    ctx = _ctx(manager)
    debug_router.handle_debug_message(
        {"type": "add_watch", "variable_name": "seed"}, ctx, manager
    )
    debug_router.handle_debug_message(
        {"type": "add_watch", "variable_name": "seed"}, ctx, manager
    )
    assert ctx["watches"] == ["seed"]
    debug_router.handle_debug_message(
        {"type": "remove_watch", "variable_name": "seed"}, ctx, manager
    )
    assert ctx["watches"] == []


def test_heartbeat_is_silent_and_unknown_type_errors():
    manager = DebugSessionManager()
    ctx = _ctx(manager)
    assert debug_router.handle_debug_message({"type": "heartbeat"}, ctx, manager) == []
    replies = debug_router.handle_debug_message({"type": "bogus"}, ctx, manager)
    assert replies[0]["type"] == "error"
    assert "bogus" in replies[0]["error"]


def test_stop_clears_session_and_ends():
    manager = DebugSessionManager()
    ctx = _ctx(manager)
    replies = debug_router.handle_debug_message({"type": "stop"}, ctx, manager)
    assert replies[0]["type"] == "session_end"
    assert replies[0]["status"] == "completed"
    assert manager.get_session(WORKFLOW_ID) is None


def test_http_pause_route_gated_off_404(monkeypatch):
    monkeypatch.setattr(debug_router, "_debug_routes_enabled", lambda: False)
    with pytest.raises(HTTPException) as excinfo:
        debug_router.pause_debug_session_route(WORKFLOW_ID, {"node_id": "n1"})
    assert excinfo.value.status_code == 404


def test_http_pause_route_pauses_session(monkeypatch):
    manager = DebugSessionManager()
    manager.start_session(WORKFLOW_ID)
    monkeypatch.setattr(debug_router, "_debug_routes_enabled", lambda: True)
    monkeypatch.setattr(debug_router, "get_debug_session_manager", lambda: manager)
    result = debug_router.pause_debug_session_route(
        WORKFLOW_ID, {"node_id": "node-9", "pause_reason": "test-pause"}
    )
    assert result["status"] == DebugSessionStatus.PAUSED
    assert result["current_node_id"] == "node-9"
    assert result["resume_timeout_seconds"] == (DEFAULT_WAIT_FOR_RESUME_TIMEOUT_SECONDS)
    session = manager.get_session(WORKFLOW_ID)
    assert session.status == DebugSessionStatus.PAUSED
    assert session.pause_reason == "test-pause"


def test_http_pause_route_missing_session_404(monkeypatch):
    manager = DebugSessionManager()
    monkeypatch.setattr(debug_router, "_debug_routes_enabled", lambda: True)
    monkeypatch.setattr(debug_router, "get_debug_session_manager", lambda: manager)
    with pytest.raises(HTTPException) as excinfo:
        debug_router.pause_debug_session_route("no-such-wf", {})
    assert excinfo.value.status_code == 404
