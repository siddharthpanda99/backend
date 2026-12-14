"""CPU-only tests for GET /workflows/nodes/search (Form View Wave 2).

The handler is a thin delegate to ``common_lib.modules.nodes_registry``
discovery; these tests stub that discovery (no DB, no AST scan) and pin
the palette contract: ``{nodes: [{id, name, type, description, category,
input_schema}], total}``, case-insensitive substring ``q`` filtering,
limit clamping, first-hit name dedup, and input_schema normalization for
both the canonical SchemaObject shape and the legacy shorthand.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest


@pytest.fixture()
def stubbed_discovery(monkeypatch: pytest.MonkeyPatch):
    import common_lib.modules.nodes_registry as registry

    fake_nodes = [
        SimpleNamespace(
            name="vision.load_image",
            description="Load an image from disk",
            category="vision",
            tags=["image", "io"],
            execution_timeout=10,
            input_schema={
                "type": "object",
                "properties": {
                    "image_path": {
                        "type": "string",
                        "description": "Path to the image",
                        "required": True,
                    },
                    "mode": {
                        "type": "string",
                        "description": "Colour mode",
                        "required": False,
                        "default": "RGB",
                    },
                },
                "required": ["image_path"],
            },
        ),
        SimpleNamespace(
            name="vision.resize",
            description="Resize an image",
            category="vision",
            tags=[],
            execution_timeout=5,
            input_schema={"width": "integer", "height": "integer"},
        ),
        {
            "name": "audio.transcribe",
            "description": "Transcribe audio to text",
            "category": "audio",
            "tags": ["stt"],
            "input_schema": [{"name": "path", "type": "string"}],
        },
        # Duplicate display name — palettes address nodes by name, keep first.
        SimpleNamespace(
            name="vision.load_image",
            description="Duplicate name entry",
            category="vision",
            tags=[],
            input_schema={},
        ),
    ]
    monkeypatch.setattr(
        registry, "discover_nodes", lambda force=False: list(fake_nodes)
    )
    return fake_nodes


def _handler():
    from app.modules.workflows.routes.index import search_workflow_nodes

    return search_workflow_nodes


def test_route_is_registered() -> None:
    from app.modules.workflows.routes.index import router

    paths = {route.path for route in router.routes}
    assert "/nodes/search" in paths


def test_returns_shaped_nodes_with_schemaobject_params(stubbed_discovery) -> None:
    result = _handler()(q="", limit=200)
    assert result["total"] == 3  # duplicate name deduped

    by_name = {n["name"]: n for n in result["nodes"]}
    load = by_name["vision.load_image"]
    assert load["id"] == "vision.load_image"
    assert load["type"] == "vision.load_image"
    assert load["category"] == "vision"
    assert load["description"] == "Load an image from disk"
    assert load["execution_timeout"] == 10

    params = {p["name"]: p for p in load["input_schema"]}
    assert params["image_path"]["type"] == "string"
    assert params["image_path"]["required"] is True
    assert params["image_path"]["description"] == "Path to the image"
    assert params["mode"]["required"] is False
    assert params["mode"]["default"] == "RGB"


def test_legacy_shorthand_and_list_schemas_normalize(stubbed_discovery) -> None:
    result = _handler()(q="", limit=200)
    by_name = {n["name"]: n for n in result["nodes"]}

    resize_params = {p["name"]: p for p in by_name["vision.resize"]["input_schema"]}
    assert resize_params["width"] == {
        "name": "width",
        "type": "integer",
        "description": "",
        "required": True,
    }
    assert by_name["audio.transcribe"]["input_schema"] == [
        {"name": "path", "type": "string"}
    ]


def test_q_filter_is_case_insensitive_substring(stubbed_discovery) -> None:
    result = _handler()(q="LOAD", limit=200)
    assert [n["name"] for n in result["nodes"]] == ["vision.load_image"]

    result = _handler()(q="audio", limit=200)
    assert [n["name"] for n in result["nodes"]] == ["audio.transcribe"]


def test_limit_caps_results_but_total_counts_all_matches(stubbed_discovery) -> None:
    result = _handler()(q="", limit=1)
    assert len(result["nodes"]) == 1
    assert result["total"] == 3


def test_limit_is_clamped(stubbed_discovery) -> None:
    result = _handler()(q="", limit=0)
    assert len(result["nodes"]) == 1  # clamped up to 1

    result = _handler()(q="", limit=99999)
    assert len(result["nodes"]) == 3  # clamped to 500, only 3 exist


def test_no_match_returns_empty(stubbed_discovery) -> None:
    result = _handler()(q="does-not-exist-xyz", limit=200)
    assert result == {"nodes": [], "total": 0}
