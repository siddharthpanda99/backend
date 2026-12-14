"""Wave 2: per-node envelope events in job-mode SSE pollers.

Handler-level fakes only (no app boot), mirroring the Wave 0 stepper
route tests. Asserts:

- flag ON: stored ``node_events`` are emitted by cursor before the
  terminal event, exactly once across polls, with legacy
  ``progress{percent}`` and terminal payloads unchanged;
- flag OFF (default): no node events — legacy stream byte-shape kept.
"""

import json

import pytest

from app.modules.workflows.routes import dynamic as dynamic_routes
from app.modules.workflows.routes import index as index_routes


NODE_EVENTS = [
    {
        "type": "node_started",
        "event_type": "state.entered",
        "node_id": "node-a",
        "state_id": "node-a",
        "status": "running",
        "trace_id": "trace-1",
    },
    {
        "type": "node_completed",
        "event_type": "tool.execution.completed",
        "node_id": "node-a",
        "state_id": "node-a",
        "status": "completed",
        "trace_id": "trace-1",
        "progress": 100.0,
        "duration_ms": 12.5,
    },
]


class _FakeRecord:
    def __init__(self, status, progress, error=None, record_id="job-1"):
        self.id = record_id
        self.status = status
        self.progress = progress
        self.error = error


class _FakeJobService:
    """``get`` pops the scripted record sequence, then sticks on the last."""

    def __init__(self, records):
        self._records = list(records)

    def get(self, job_id):
        if len(self._records) > 1:
            return self._records.pop(0)
        return self._records[0] if self._records else None


def _install_job_service(monkeypatch, module, records):
    """One shared fake service instance (the poller calls get_job_service()
    every iteration, so the factory must return the same stateful fake)."""
    service = _FakeJobService(records)
    monkeypatch.setattr(module, "get_job_service", lambda: service)


async def _drain(agen):
    chunks = []
    async for chunk in agen:
        chunks.append(chunk)
    return [json.loads(c[len("data: ") :]) for c in chunks if c.startswith("data: ")]


@pytest.mark.asyncio
async def test_dynamic_poll_emits_node_events_once_before_terminal(monkeypatch):
    _install_job_service(
        monkeypatch,
        dynamic_routes,
        [
            _FakeRecord("running", 50.0),
            _FakeRecord("running", 50.0),
            _FakeRecord("completed", 100.0),
        ],
    )
    monkeypatch.setattr(
        dynamic_routes, "_read_job_result", lambda job_id: {"node_events": NODE_EVENTS}
    )
    monkeypatch.setattr(dynamic_routes, "_node_sse_events_enabled", lambda: True)

    events = await _drain(dynamic_routes._poll_job_sse("job-1", timeout=5))

    types = [e.get("type") for e in events]
    # Node events emitted exactly once (cursor dedup across polls)...
    assert types.count("node_started") == 1
    assert types.count("node_completed") == 1
    # ...and before the terminal event.
    terminal_index = next(
        i for i, e in enumerate(events) if e.get("event_type") == "workflow.completed"
    )
    assert types.index("node_started") < terminal_index
    assert types.index("node_completed") < terminal_index
    # Legacy stream shape untouched.
    assert events[0]["event_type"] == "workflow.started"
    progress_events = [e for e in events if e.get("event_type") == "progress"]
    assert progress_events and progress_events[0]["percent"] == 50.0
    assert events[-1]["event_type"] == "workflow.completed"
    assert events[-1]["result"] == {"node_events": NODE_EVENTS}


@pytest.mark.asyncio
async def test_dynamic_poll_flag_off_emits_no_node_events(monkeypatch):
    _install_job_service(monkeypatch, dynamic_routes, [_FakeRecord("completed", 100.0)])
    monkeypatch.setattr(
        dynamic_routes, "_read_job_result", lambda job_id: {"node_events": NODE_EVENTS}
    )
    monkeypatch.setattr(dynamic_routes, "_node_sse_events_enabled", lambda: False)

    events = await _drain(dynamic_routes._poll_job_sse("job-1", timeout=5))

    assert all(not str(e.get("type", "")).startswith("node_") for e in events)
    assert events[-1]["event_type"] == "workflow.completed"


@pytest.mark.asyncio
async def test_graph_poll_emits_node_events_before_terminal(monkeypatch):
    result = {"outputs": {"x": 1}, "node_events": NODE_EVENTS}
    _install_job_service(
        monkeypatch,
        index_routes,
        [_FakeRecord("running", 10.0), _FakeRecord("completed", 100.0)],
    )
    monkeypatch.setattr(index_routes, "_read_graph_result", lambda job_id: result)
    monkeypatch.setattr(index_routes, "_node_sse_events_enabled", lambda: True)

    events = await _drain(index_routes._poll_graph_job_sse("job-1"))

    types = [e.get("type") for e in events]
    assert types.count("node_started") == 1
    assert types.count("node_completed") == 1
    terminal = events[-1]
    assert terminal["event_type"] == "workflow.completed"
    # Legacy terminal payload keeps its outputs shape.
    assert terminal["outputs"] == {"x": 1}
    progress_events = [e for e in events if e.get("event_type") == "progress"]
    assert progress_events and progress_events[0]["percent"] == 10.0


@pytest.mark.asyncio
async def test_graph_poll_flag_off_emits_no_node_events(monkeypatch):
    _install_job_service(monkeypatch, index_routes, [_FakeRecord("completed", 100.0)])
    monkeypatch.setattr(
        index_routes,
        "_read_graph_result",
        lambda job_id: {"outputs": {}, "node_events": NODE_EVENTS},
    )
    monkeypatch.setattr(index_routes, "_node_sse_events_enabled", lambda: False)

    events = await _drain(index_routes._poll_graph_job_sse("job-1"))

    assert all(not str(e.get("type", "")).startswith("node_") for e in events)
    assert events[-1]["event_type"] == "workflow.completed"
