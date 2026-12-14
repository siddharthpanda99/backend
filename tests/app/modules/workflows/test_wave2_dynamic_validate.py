"""Wave 2: additive dry-run fields on POST /workflows/dynamic/validate.

Handler-level fakes (no app boot): a fake runner supplies the merged
graph, a fake validator supplies the CanvasValidator-shaped result.
Asserts the legacy merge-only fields are byte-identical in both modes,
the additive ``dry_run``/``validation``/``execution_order`` fields appear
only with the flag on, and validator failures degrade to a validation
error field instead of a 500.
"""

import pytest

from app.modules.workflows.routes import dynamic as dynamic_routes
from common_lib.modules.orchestration.workflow.canvas_validator import (
    ValidationIssue,
    ValidationResult,
)


MERGED = {
    "id": "wf-dry",
    "nodes": [
        {
            "id": "a",
            "type": "advanced.test.mock_input",
            "properties": {"mock_data": "{}"},
        },
        {"id": "b", "type": "vision.save_image", "properties": {}},
        {"id": "c", "type": "vision.save_image", "properties": {}},
    ],
    # source/target aliases on purpose: order helper must normalise them.
    "edges": [
        {"source": "a", "target": "b"},
        {"from": "b", "to": "c"},
    ],
    "metadata": {"resolved_params": {"seed": 42}},
}


class _FakeRunner:
    def load_workflow(self, source, workflow_id=None):
        return {"id": "wf-dry"}

    def load_config(self, config):
        return {}

    def merge(self, workflow, config, overrides):
        return MERGED


class _FakeValidator:
    def validate(self, merged):
        return {
            "valid": True,
            "issues": [],
            "node_count": 3,
            "edge_count": 2,
            "node_types_found": ["advanced.test.mock_input", "vision.save_image"],
            "cycles_found": [],
            "summary": "VALID — 3 nodes, 2 edges — 0 errors, 0 warnings, 0 info",
        }


class _ExplodingValidator:
    def validate(self, merged):
        raise RuntimeError("validator exploded")


def _call(monkeypatch, *, enabled, validator=None):
    monkeypatch.setattr(dynamic_routes, "_get_runner", lambda: _FakeRunner())
    monkeypatch.setattr(dynamic_routes, "_dry_run_validation_enabled", lambda: enabled)
    if validator is not None:
        monkeypatch.setattr(dynamic_routes, "_get_canvas_validator", lambda: validator)
    req = dynamic_routes.DynamicValidateRequest(workflow="wf-dry")
    return dynamic_routes.dynamic_validate(req)["data"]


def _assert_legacy_fields(data):
    assert data["workflow_id"] == "wf-dry"
    assert data["node_count"] == 3
    assert data["edge_count"] == 2
    assert data["resolved_params"] == {"seed": 42}
    assert [n["id"] for n in data["nodes"]] == ["a", "b", "c"]
    assert data["nodes"][0]["type"] == "advanced.test.mock_input"
    assert data["edges"] == MERGED["edges"]


def test_validate_flag_off_is_legacy_merge_only(monkeypatch):
    data = _call(monkeypatch, enabled=False)
    _assert_legacy_fields(data)
    assert "dry_run" not in data
    assert "validation" not in data
    assert "execution_order" not in data


def test_validate_flag_on_adds_dry_run_validation_and_order(monkeypatch):
    data = _call(monkeypatch, enabled=True, validator=_FakeValidator())
    _assert_legacy_fields(data)
    assert data["dry_run"] is True
    assert data["validation"]["valid"] is True
    assert data["validation"]["cycles_found"] == []
    assert data["validation"]["node_count"] == 3
    assert data["execution_order"] == ["a", "b", "c"]


def test_validate_validator_exception_becomes_error_field_not_500(monkeypatch):
    data = _call(monkeypatch, enabled=True, validator=_ExplodingValidator())
    _assert_legacy_fields(data)
    assert data["dry_run"] is True
    assert data["validation"]["valid"] is False
    assert "validator exploded" in data["validation"]["error"]
    assert data["validation"]["issues"] == []
    # Order still computed despite the validator failure.
    assert data["execution_order"] == ["a", "b", "c"]


def test_serialize_validation_result_dataclass_including_cycles():
    result = ValidationResult(
        valid=False,
        issues=[
            ValidationIssue(
                severity="error",
                category="cycle",
                message="Cycle detected: a → b → a",
                node_id="a",
            )
        ],
        node_count=2,
        edge_count=2,
        node_types_found=["t"],
        cycles_found=[["a", "b", "a"]],
        summary="INVALID",
    )
    payload = dynamic_routes._serialize_validation_result(result)
    assert payload["valid"] is False
    assert payload["cycles_found"] == [["a", "b", "a"]]
    assert payload["issues"][0]["category"] == "cycle"
    assert payload["issues"][0]["node_id"] == "a"


def test_execution_order_helper_normalises_aliases():
    order = dynamic_routes._compute_merged_execution_order(MERGED)
    assert order == ["a", "b", "c"]
