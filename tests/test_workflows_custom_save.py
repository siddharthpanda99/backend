"""CPU-only tests for POST /workflows/custom (Form View Wave 1).

Covers slug/YAML/node-resolution rejection paths, the happy-path save to a
tmp custom dir, WorkflowLoader builder-load of a saved stage subflow, and
parent -> stage resolution through DynamicWorkflowRunner + SubflowExecutor
inlining (no GPU execution anywhere).
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml


STAGE_YAML = """\
id: form_stage_test
name: Form Stage Test
version: "1.0.0"
category: custom
nodes:
  - id: wf_in_image
    type: workflow.input
    properties: {name: image_path, port_type: any}
  - id: load_img
    type: vision.load_image
    properties: {image_path: "{{image_path}}"}
  - id: wf_out_image
    type: workflow.output
    properties: {name: image, port_type: any}
edges:
  - {from: wf_in_image, to: load_img, fromPort: value, toPort: image_path}
  - {from: load_img, to: wf_out_image, fromPort: image, toPort: value}
outputs:
  image: "{{load_img.image}}"
"""

PARENT_YAML = """\
id: form_parent_test
name: Form Parent Test
version: "1.0.0"
nodes:
  - id: ref_stage
    type: workflow_ref
    properties: {workflow_ref_id: form_stage_test}
edges: []
"""


@pytest.fixture()
def custom_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    custom = tmp_path / "workflows" / "custom"
    custom.mkdir(parents=True)
    from app.modules.workflows.routes import custom as custom_routes

    monkeypatch.setattr(custom_routes, "CUSTOM_WORKFLOWS_DIR", custom)

    # Keep the registry reload in the save handler hermetic/fast.
    import common_lib.modules.workflows.standard.registry.workflow_registry as reg

    class _StubRegistry:
        def reload(self) -> None:  # noqa: D102
            return None

        def get_workflow(self, workflow_id: str):  # noqa: D102
            return None

        def list_workflows(self):  # noqa: D102
            return []

    monkeypatch.setattr(reg, "get_workflow_registry", lambda: _StubRegistry())
    return custom


def _handler():
    from app.modules.workflows.routes.custom import save_custom_workflow

    return save_custom_workflow


def _request(**kw):
    from app.modules.workflows.routes.custom import CustomWorkflowRequest

    return CustomWorkflowRequest(**kw)


# ── slug / validation rejection paths ─────────────────────────────────────


def test_rejects_path_traversal_slug(custom_dir: Path) -> None:
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as exc:
        _handler()(_request(id="../evil", name="Evil", yaml=STAGE_YAML))
    assert exc.value.status_code == 422
    assert not (custom_dir.parent / "evil.yaml").exists()


def test_rejects_unparseable_yaml(custom_dir: Path) -> None:
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as exc:
        _handler()(_request(id="form_stage_test", name="Bad", yaml="id: [unclosed"))
    assert exc.value.status_code == 422


def test_rejects_id_mismatch(custom_dir: Path) -> None:
    from app.modules.workflows.routes.custom import validate_custom_workflow

    data = yaml.safe_load(STAGE_YAML)
    errors = validate_custom_workflow(
        data, workflow_id="some_other_id", custom_dir=custom_dir
    )
    assert any("must match requested id" in e for e in errors)


def test_rejects_unknown_node_type(custom_dir: Path) -> None:
    from app.modules.workflows.routes.custom import validate_custom_workflow

    data = yaml.safe_load(STAGE_YAML)
    data["nodes"][1]["type"] = "vision.does_not_exist_xyz"
    errors = validate_custom_workflow(
        data, workflow_id="form_stage_test", custom_dir=custom_dir
    )
    assert any("unknown node type" in e for e in errors)


def test_rejects_duplicate_node_ids(custom_dir: Path) -> None:
    from app.modules.workflows.routes.custom import validate_custom_workflow

    data = yaml.safe_load(STAGE_YAML)
    data["nodes"].append(dict(data["nodes"][1]))
    errors = validate_custom_workflow(
        data, workflow_id="form_stage_test", custom_dir=custom_dir
    )
    assert any("duplicate node id" in e for e in errors)


def test_rejects_unresolvable_workflow_ref(custom_dir: Path) -> None:
    from app.modules.workflows.routes.custom import validate_custom_workflow

    parent = yaml.safe_load(PARENT_YAML)
    errors = validate_custom_workflow(
        parent, workflow_id="form_parent_test", custom_dir=custom_dir
    )
    assert any("workflow_ref target" in e for e in errors)


# ── happy path + builder-load + parent resolution proof ───────────────────


def test_save_stage_subflow_writes_custom_yaml(custom_dir: Path) -> None:
    result = _handler()(
        _request(id="form_stage_test", name="Form Stage Test", yaml=STAGE_YAML)
    )
    assert result["data"]["id"] == "form_stage_test"
    target = custom_dir / "form_stage_test.yaml"
    assert target.is_file()
    assert yaml.safe_load(target.read_text(encoding="utf-8"))["id"] == "form_stage_test"


def test_saved_stage_builder_loads_and_parent_resolves(
    custom_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _handler()(_request(id="form_stage_test", name="Form Stage Test", yaml=STAGE_YAML))
    stage_path = custom_dir / "form_stage_test.yaml"

    # 1. The saved stage subflow builder-loads (CPU, no execution).
    from common_lib.modules.workflows.standard.loader import WorkflowLoader

    wf = WorkflowLoader().load_from_file(str(stage_path))
    assert wf is not None
    loader_node = wf.get_node("load_img")
    assert loader_node is not None
    assert loader_node._workflow_type == "vision.load_image"

    # 2. The parent validates now that the stage exists in custom/.
    from app.modules.workflows.routes.custom import validate_custom_workflow

    parent = yaml.safe_load(PARENT_YAML)
    errors = validate_custom_workflow(
        parent, workflow_id="form_parent_test", custom_dir=custom_dir
    )
    assert errors == []

    # 3. DynamicWorkflowRunner resolves custom/<id> from disk (tmp tree).
    import common_lib.modules.workflows.dynamic_runner as dyn

    monkeypatch.setattr(dyn, "WORKFLOWS_DIR", custom_dir.parent / "executable")
    runner = dyn.DynamicWorkflowRunner()
    loaded = runner.load_workflow("form_stage_test")
    assert loaded is not None and loaded["id"] == "form_stage_test"

    # 4. SubflowExecutor inlines the workflow_ref parent -> flat graph with
    #    the stage sentinel nodes removed (resolution proof, no execution).
    from common_lib.modules.workflows.subflows.executor import inline_workflow_refs

    flat = inline_workflow_refs(parent)
    node_ids = [n["id"] for n in flat["nodes"]]
    assert node_ids == ["sub_ref_stage_load_img"]
    assert all(n["type"] != "workflow_ref" for n in flat["nodes"])
