"""Wave 10: POST /workflows/ai-authoring/convert handler tests.

Handler-level (no app boot), following the W2 pattern: the route
module's flag seam is monkeypatched, the real
``common_lib.modules.workflows.ai_authoring`` converter runs.

Asserts:
- flag OFF (default) → 404, feature behaves as unmounted;
- flag ON + valid instruction_to_workflow plan → converter result
  with source/counts;
- flag ON + unknown source → 422;
- flag ON + unmappable payload → 422 with the converter reason;
- the ROUTER_DEFINITIONS factory resolves to a router exposing
  ``/convert`` (registration wiring, no app boot).
"""

import asyncio

import pytest
from fastapi import HTTPException

from app.modules.workflows.routes import ai_authoring_routes

PLAN = {
    "meta": {"plan_id": "p1", "name": "Export leads"},
    "nodes": [
        {
            "id": "n1",
            "command_id": "data.query_leads",
            "args": {"limit": 5},
            "depends_on": [],
        },
        {
            "id": "n2",
            "command_id": "data.export_leads",
            "args": {},
            "depends_on": ["n1"],
        },
    ],
    "edges": [{"from_node": "n1", "to_node": "n2"}],
}

ORGANISM = {
    "organism_id": "etl_report",
    "name": "ETL Report",
    "organism_type": "workflow",
    "molecule_ids": ["etl_extraction"],
}


def _req(source, payload):
    return ai_authoring_routes.AiAuthoringConvertRequest(source=source, payload=payload)


def _call(monkeypatch, *, enabled, source, payload):
    monkeypatch.setattr(ai_authoring_routes, "is_ai_authoring_enabled", lambda: enabled)
    return asyncio.run(ai_authoring_routes.convert_ai_authoring(_req(source, payload)))


def test_convert_flag_off_is_404(monkeypatch):
    with pytest.raises(HTTPException) as excinfo:
        _call(
            monkeypatch, enabled=False, source="instruction_to_workflow", payload=PLAN
        )
    assert excinfo.value.status_code == 404


def test_convert_flag_on_instruction_plan(monkeypatch):
    result = _call(
        monkeypatch, enabled=True, source="instruction_to_workflow", payload=PLAN
    )
    assert result["success"] is True
    assert result["source"] == "instruction_to_workflow"
    assert result["node_count"] == 2
    assert result["edge_count"] == 1
    assert [n["toolId"] for n in result["nodes"]] == [
        "data.query_leads",
        "data.export_leads",
    ]


def test_convert_flag_on_entity_studio_organism(monkeypatch):
    result = _call(monkeypatch, enabled=True, source="entity_studio", payload=ORGANISM)
    assert result["success"] is True
    assert result["source"] == "entity_studio"
    assert result["node_count"] == 1
    assert result["nodes"][0]["type"] == "entity_studio.molecule"


def test_convert_unknown_source_is_422(monkeypatch):
    with pytest.raises(HTTPException) as excinfo:
        _call(monkeypatch, enabled=True, source="bogus", payload={})
    assert excinfo.value.status_code == 422
    assert "unsupported source" in excinfo.value.detail


def test_convert_unmappable_payload_is_422(monkeypatch):
    with pytest.raises(HTTPException) as excinfo:
        _call(
            monkeypatch,
            enabled=True,
            source="instruction_to_workflow",
            payload={"nope": True},
        )
    assert excinfo.value.status_code == 422
    assert "neither 'nodes'" in excinfo.value.detail


def test_router_exposes_convert_route_and_is_registered():
    # The router itself exposes POST /convert...
    paths = [getattr(r, "path", None) for r in ai_authoring_routes.router.routes]
    assert "/convert" in paths

    # ...and routers.py registers it (the factories are nested inside
    # register_routers(), so assert the wiring at source level rather
    # than importing a private factory).
    from pathlib import Path

    import app.core.routers as routers_module

    source = Path(routers_module.__file__).read_text(encoding="utf-8")
    assert "_workflow_ai_authoring_router" in source
    assert '"/workflows/ai-authoring"' in source
