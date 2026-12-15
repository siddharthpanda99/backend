"""SAM3 env kill-switch: SAM3_ENABLED=0 / SAM3_SCHEDULER_ENABLED=0.

With the switch off, the model-loading entry points (segment,
batch-segment, session action, and their job executors) must fail fast
(503 / job error) WITHOUT touching the service — real inference is
never run here. Unset/``1`` keeps current behaviour.
"""

from __future__ import annotations

import asyncio
import importlib

import pytest
from fastapi import HTTPException

from app.modules.sam3.runtime import feature_flags
from app.modules.sam3.runtime import job_executors

sam3_router_module = importlib.import_module("app.modules.sam3.routes.router")


@pytest.fixture(autouse=True)
def _clean_sam3_env(monkeypatch):
    monkeypatch.delenv("SAM3_ENABLED", raising=False)
    monkeypatch.delenv("SAM3_SCHEDULER_ENABLED", raising=False)


class _ExplodingService:
    """Fails the test if the router reaches the service at all."""

    def segment_image(self, **kwargs):  # pragma: no cover - must not run
        raise AssertionError("service called while SAM3 disabled")

    def batch_segment_images(self, **kwargs):  # pragma: no cover - must not run
        raise AssertionError("service called while SAM3 disabled")

    def execute_action(self, **kwargs):  # pragma: no cover - must not run
        raise AssertionError("service called while SAM3 disabled")


def _patch_exploding(monkeypatch):
    monkeypatch.setattr(
        sam3_router_module, "get_sam3_service", lambda: _ExplodingService()
    )


# --- env parsing ---------------------------------------------------------


def test_default_enabled_when_unset():
    assert feature_flags.sam3_inference_enabled() is True


@pytest.mark.parametrize("value", ["0", "false", "no", "off", "disabled"])
def test_explicit_falsy_disables(monkeypatch, value):
    monkeypatch.setenv("SAM3_ENABLED", value)
    assert feature_flags.sam3_inference_enabled() is False


@pytest.mark.parametrize("value", ["1", "true", "yes", "on"])
def test_explicit_truthy_enables(monkeypatch, value):
    monkeypatch.setenv("SAM3_ENABLED", value)
    assert feature_flags.sam3_inference_enabled() is True


def test_scheduler_alias_disables(monkeypatch):
    monkeypatch.setenv("SAM3_SCHEDULER_ENABLED", "0")
    assert feature_flags.sam3_inference_enabled() is False


def test_canonical_truthy_does_not_override_alias_falsy(monkeypatch):
    # Either var explicitly off disables (fail-safe for QA launchers).
    monkeypatch.setenv("SAM3_ENABLED", "1")
    monkeypatch.setenv("SAM3_SCHEDULER_ENABLED", "0")
    assert feature_flags.sam3_inference_enabled() is False


# --- router gates ----------------------------------------------------------


def test_segment_route_503_when_disabled(monkeypatch):
    monkeypatch.setenv("SAM3_ENABLED", "0")
    _patch_exploding(monkeypatch)
    req = sam3_router_module.SegmentImageRequest(
        image_base64="data:image/png;base64,AAA", mode="auto"
    )
    with pytest.raises(HTTPException) as excinfo:
        asyncio.run(sam3_router_module.sam3_segment(req))
    assert excinfo.value.status_code == 503
    assert "SAM3_ENABLED=0" in excinfo.value.detail


def test_batch_segment_route_503_when_disabled_via_alias(monkeypatch):
    monkeypatch.setenv("SAM3_SCHEDULER_ENABLED", "0")
    _patch_exploding(monkeypatch)
    req = sam3_router_module.BatchSegmentRequest(
        items=[sam3_router_module.BatchSegmentItem(id="a", image_data="x")]
    )
    with pytest.raises(HTTPException) as excinfo:
        asyncio.run(sam3_router_module.batch_segment(req, sync=True))
    assert excinfo.value.status_code == 503


def test_session_action_route_503_when_disabled(monkeypatch):
    monkeypatch.setenv("SAM3_ENABLED", "0")
    _patch_exploding(monkeypatch)
    req = sam3_router_module.SessionAction(
        session_id="sess_x", action="segment", params={}
    )
    with pytest.raises(HTTPException) as excinfo:
        asyncio.run(sam3_router_module.session_action(req, sync=True))
    assert excinfo.value.status_code == 503


def test_segment_route_still_works_when_enabled(monkeypatch):
    monkeypatch.setenv("SAM3_ENABLED", "1")

    class _Fake:
        def segment_image(self, **kwargs):
            return {"mode": "auto", "count": 0, "layers": []}

        def batch_segment_images(self, **kwargs):  # pragma: no cover
            raise AssertionError("not used")

        def execute_action(self, **kwargs):  # pragma: no cover
            raise AssertionError("not used")

    monkeypatch.setattr(sam3_router_module, "get_sam3_service", lambda: _Fake())
    req = sam3_router_module.SegmentImageRequest(
        image_base64="data:image/png;base64,AAA", mode="auto"
    )
    response = asyncio.run(sam3_router_module.sam3_segment(req))
    assert response.status == "success"


# --- executor defence-in-depth --------------------------------------------


class _FakeRecord:
    id = "job-gate-1"

    def __init__(self, params):
        self._params = params

    def get_params(self):
        return self._params


def test_batch_executor_fails_fast_when_disabled(monkeypatch):
    monkeypatch.setenv("SAM3_ENABLED", "0")
    captured = {}

    def _fake_finish(job_id, payload, **kwargs):
        captured["job_id"] = job_id
        captured["payload"] = payload
        captured["kwargs"] = kwargs
        return {"result_refs": [], "status": kwargs.get("status")}

    monkeypatch.setattr(job_executors, "_finish", _fake_finish)
    record = _FakeRecord({"items": [{"id": "a", "image_data": "x"}]})
    result = job_executors.batch_segmentation_executor(
        record, check_cancel=lambda: False, report_progress=lambda p: None
    )
    assert result["status"] == "error"
    assert "SAM3_ENABLED=0" in captured["payload"]["error"]


def test_session_action_executor_fails_fast_when_disabled(monkeypatch):
    monkeypatch.setenv("SAM3_SCHEDULER_ENABLED", "0")
    captured = {}

    def _fake_finish(job_id, payload, **kwargs):
        captured["payload"] = payload
        return {"result_refs": [], "status": kwargs.get("status")}

    monkeypatch.setattr(job_executors, "_finish", _fake_finish)
    record = _FakeRecord({"session_id": "sess_x", "action": "segment", "params": {}})
    result = job_executors.session_action_executor(
        record, check_cancel=lambda: False, report_progress=lambda p: None
    )
    assert result["status"] == "error"
    assert "disabled" in captured["payload"]["error"]
