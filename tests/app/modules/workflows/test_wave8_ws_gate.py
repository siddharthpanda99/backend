"""Wave 8 tail: strict-validation gate on the dynamic WS run-stream.

Handler-level fakes (no app boot, no network), mirroring
test_wave78_routes.py's dynamic HTTP gate tests: a fake WS replays queued
client messages then disconnects, a fake runner supplies the merged
graph, and the common_lib ``validate_canvas_graph`` seam is monkeypatched.

Semantics mirror the HTTP gate in the same module
(``_enforce_dynamic_validation_gate``): ``validate_first`` + flag on →
strict validation pre-submit; validation errors (incl.
``validation_unavailable``) reject fail-closed; load/merge failures
degrade to the legacy submission with a warning. No ``validate_first``
or flag OFF ⇒ legacy exactly (validator never called).
"""

import asyncio
import json
from types import SimpleNamespace

import pytest
from fastapi import WebSocketDisconnect

from app.modules.workflows.routes import dynamic as dynamic_routes


class _FakeWS:
    """Replays queued messages; disconnects (after a tick) when drained."""

    def __init__(self, messages):
        self._messages = list(messages)
        self.sent = []
        self.closed_with = None
        self.accepted = False

    async def accept(self):
        self.accepted = True

    async def send_json(self, payload):
        self.sent.append(payload)

    async def receive_text(self):
        if self._messages:
            return self._messages.pop(0)
        # Let the _forward_job task run to its terminal frame first.
        await asyncio.sleep(0.05)
        raise WebSocketDisconnect(code=1000)

    async def close(self, code=1000, reason=""):
        self.closed_with = (code, reason)


class _FakeRecord:
    id = "job-1"
    status = "queued"


class _FakeJobService:
    def __init__(self):
        self.cancelled = []

    def get(self, job_id):
        return SimpleNamespace(
            id=job_id, progress=100.0, status="completed", error=None
        )

    def cancel(self, job_id):
        self.cancelled.append(job_id)


class _FakeRunner:
    def __init__(self):
        self.merge_calls = []

    def load_workflow(self, source, workflow_id=None):
        return {"id": "wf-dry"}

    def load_config(self, config):
        return {}

    def merge(self, workflow, config, overrides):
        self.merge_calls.append((workflow, config, overrides))
        return {"id": "wf-dry", "nodes": [{"id": "a"}], "edges": []}


class _MissingRunner(_FakeRunner):
    def load_workflow(self, source, workflow_id=None):
        return None


def _valid_result(**over):
    base = {
        "valid": True,
        "issues": [],
        "cycles_found": [],
        "execution_order": ["a"],
        "node_count": 1,
        "edge_count": 0,
        "summary": "VALID",
        "validation_unavailable": False,
    }
    base.update(over)
    return base


def _setup(monkeypatch, *, gate_on, result=None, runner=None):
    """Patch submit/runner/flag/job-service; return (submitted, validate_calls, runner)."""
    submitted = []
    validate_calls = []
    runner = runner if runner is not None else _FakeRunner()

    def fake_submit(**kw):
        submitted.append(kw)
        return _FakeRecord()

    def fake_validate(graph, strict=False):
        validate_calls.append((graph, strict))
        return result

    monkeypatch.setattr(dynamic_routes, "_submit_dynamic_run", fake_submit)
    monkeypatch.setattr(dynamic_routes, "_get_runner", lambda: runner)
    monkeypatch.setattr(
        dynamic_routes, "_strict_validation_gate_enabled", lambda: gate_on
    )
    monkeypatch.setattr(dynamic_routes, "get_job_service", lambda: _FakeJobService())
    monkeypatch.setattr(dynamic_routes, "_node_sse_events_enabled", lambda: False)
    monkeypatch.setattr(dynamic_routes, "_read_job_result", lambda job_id: None)
    monkeypatch.setattr(
        "common_lib.modules.workflows.canvas_validation.validate_canvas_graph",
        fake_validate,
    )
    return submitted, validate_calls, runner


def _run_msg(**over):
    base = {"type": "run", "workflow": "wf-dry", "overrides": {"seed": 7}}
    base.update(over)
    return json.dumps(base)


def _run_handler(ws):
    asyncio.run(dynamic_routes.dynamic_ws_run_stream(ws))


def _error_frames(ws):
    return [
        f
        for f in ws.sent
        if f.get("type") == "error" and f.get("error") == "validation_failed"
    ]


class TestWsStrictGate:
    def test_validate_first_and_errors_rejects_without_submit(self, monkeypatch):
        result = _valid_result(
            valid=False,
            issues=[{"severity": "error", "category": "cycle", "message": "c"}],
            cycles_found=[["a", "b", "a"]],
        )
        submitted, validate_calls, runner = _setup(
            monkeypatch, gate_on=True, result=result
        )

        ws = _FakeWS([_run_msg(validate_first=True)])
        _run_handler(ws)

        assert ws.accepted is True
        errors = _error_frames(ws)
        assert len(errors) == 1
        assert errors[0]["valid"] is False
        assert errors[0]["issues"] == result["issues"]
        assert errors[0]["cycles_found"] == [["a", "b", "a"]]
        assert errors[0]["validation_unavailable"] is False
        # 1008 policy violation, and no job submitted / no previous run touched.
        assert ws.closed_with == (1008, "validation_failed")
        assert submitted == []
        # Gate loaded+merged exactly like the HTTP gate (overrides = params seam).
        assert validate_calls == [
            ({"id": "wf-dry", "nodes": [{"id": "a"}], "edges": []}, True)
        ]
        assert runner.merge_calls[0][2] == {"seed": 7}

    def test_validation_unavailable_also_rejects(self, monkeypatch):
        result = _valid_result(
            valid=False, validation_unavailable=True, summary="unavailable"
        )
        submitted, _, _ = _setup(monkeypatch, gate_on=True, result=result)

        ws = _FakeWS([_run_msg(validate_first=True)])
        _run_handler(ws)

        errors = _error_frames(ws)
        assert len(errors) == 1
        assert errors[0]["validation_unavailable"] is True
        assert errors[0]["issues"] == []
        assert ws.closed_with == (1008, "validation_failed")
        assert submitted == []

    def test_validate_first_and_valid_graph_proceeds(self, monkeypatch):
        submitted, validate_calls, _ = _setup(
            monkeypatch, gate_on=True, result=_valid_result()
        )

        ws = _FakeWS([_run_msg(validate_first=True, params={"seed": 9})])
        _run_handler(ws)

        assert len(validate_calls) == 1
        assert validate_calls[0][1] is True  # strict
        assert len(submitted) == 1
        assert submitted[0]["overrides"] == {"seed": 9}  # params seam wins
        assert _error_frames(ws) == []
        assert ws.closed_with is None
        assert any(f.get("type") == "result" for f in ws.sent)

    def test_no_validate_first_skips_validation_even_when_gate_on(self, monkeypatch):
        submitted, validate_calls, runner = _setup(
            monkeypatch,
            gate_on=True,
            result=_valid_result(valid=False),  # would reject if called
        )

        ws = _FakeWS([_run_msg()])
        _run_handler(ws)

        assert validate_calls == []
        assert runner.merge_calls == []  # gate never even loads/merges
        assert len(submitted) == 1
        assert _error_frames(ws) == []
        assert ws.closed_with is None

    def test_flag_off_means_legacy_even_with_validate_first(self, monkeypatch):
        submitted, validate_calls, runner = _setup(
            monkeypatch,
            gate_on=False,
            result=_valid_result(valid=False),  # would reject if called
        )

        ws = _FakeWS([_run_msg(validate_first=True)])
        _run_handler(ws)

        assert validate_calls == []
        assert runner.merge_calls == []
        assert len(submitted) == 1
        assert _error_frames(ws) == []
        assert ws.closed_with is None
        assert any(f.get("type") == "result" for f in ws.sent)

    def test_load_failure_degrades_to_legacy_like_http_gate(self, monkeypatch):
        # HTTP precedent: load/merge failure logs a warning and proceeds
        # with the legacy submission (existing error surfaces at job
        # execution); only a completed validation can reject.
        submitted, validate_calls, _ = _setup(
            monkeypatch,
            gate_on=True,
            result=_valid_result(valid=False),
            runner=_MissingRunner(),
        )

        ws = _FakeWS([_run_msg(validate_first=True)])
        _run_handler(ws)

        assert validate_calls == []
        assert len(submitted) == 1
        assert _error_frames(ws) == []
        assert ws.closed_with is None
