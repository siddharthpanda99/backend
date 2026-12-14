"""Save-as-custom-tool / stage-subflow endpoint (Form View Wave 1).

Thin transport only (G1): validate then write the YAML verbatim to
``templates/workflows/custom/<id>.yaml``. No execution happens here.

Validation (all CPU, fail-closed with honest errors):
  * ``id`` is a safe slug (no path separators / traversal);
  * YAML parses to a mapping whose ``id`` matches the requested id;
  * node ids are unique and every node declares a type;
  * the document builder-loads via ``WorkflowLoader`` (no execution);
  * every node type resolves — ``workflow.input``/``workflow.output``/
    ``workflow_ref``/``$compose`` builtins, the standard Node registry,
    static-runner BUILTIN_HANDLERS, or the image_processing ``node_index``;
  * ``workflow_ref`` targets exist (custom dir, templates/workflows/<id>.yaml,
    or the workflow registry) so a saved stage subflow is resolvable by
    SubflowExecutor at parent-run time.

After a successful write the workflow registry is reloaded (guarded) so the
existing list/detail endpoints surface the custom workflow immediately;
the dynamic runner also resolves ``custom/<id>`` directly from disk.
"""

from __future__ import annotations

import copy
import logging
import re
from pathlib import Path
from typing import Any, Dict, List

import yaml
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.modules.jobs.actor import capture_job_actor

logger = logging.getLogger(__name__)

router = APIRouter()

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,79}$")
BUILTIN_NODE_TYPES = {"workflow.input", "workflow.output", "workflow_ref", "$compose"}


def _custom_dir() -> Path:
    try:
        from common_lib.paths import WORKFLOW_TEMPLATES_DIR

        return Path(WORKFLOW_TEMPLATES_DIR) / "custom"
    except Exception:  # pragma: no cover - paths import is best-effort here
        return (
            Path(__file__).resolve().parents[4]
            / "Python Libs"
            / "common_lib"
            / "src"
            / "common_lib"
            / "templates"
            / "workflows"
            / "custom"
        )


#: Directory custom workflows are written to (monkeypatchable in tests).
CUSTOM_WORKFLOWS_DIR: Path = _custom_dir()


def is_valid_slug(value: str) -> bool:
    return bool(SLUG_RE.match(value or "")) and ".." not in value


def _resolvable_ref(ref_id: str, custom_dir: Path) -> bool:
    """True when a workflow_ref target exists on disk or in the registry."""
    candidate = ref_id[len("custom/") :] if ref_id.startswith("custom/") else ref_id
    if not is_valid_slug(candidate):
        return False
    if (custom_dir / f"{candidate}.yaml").is_file():
        return True
    workflows_root = custom_dir.parent
    if (workflows_root / f"{candidate}.yaml").is_file():
        return True
    try:
        from common_lib.modules.workflows.standard.registry.workflow_registry import (
            get_workflow_registry,
        )

        return get_workflow_registry().get_workflow(candidate) is not None
    except Exception:  # noqa: BLE001 - registry unavailable; disk checks already failed
        return False


def _known_node_types() -> set[str]:
    known: set[str] = set(BUILTIN_NODE_TYPES)
    try:
        from common_lib.modules.workflows.standard.nodes.base import Node

        known.update(str(k) for k in Node._registry.keys())
    except Exception:  # noqa: BLE001
        pass
    try:
        from common_lib.modules.workflows.runner.static_executor import BUILTIN_HANDLERS

        known.update(str(k) for k in BUILTIN_HANDLERS.keys())
    except Exception:  # noqa: BLE001
        pass
    return known


def _node_index_knows(node_type: str) -> bool:
    try:
        from common_lib.modules.image_processing.nodes.node_index import lookup

        return lookup(node_type) is not None
    except Exception:  # noqa: BLE001
        return False


def validate_custom_workflow(
    data: Any,
    *,
    workflow_id: str,
    custom_dir: Path,
) -> List[str]:
    """Return validation errors (empty = valid). Never executes anything."""
    errors: List[str] = []
    if not isinstance(data, dict):
        return ["workflow YAML must be a mapping at the top level"]
    if data.get("id") != workflow_id:
        errors.append(
            f"yaml id {data.get('id')!r} must match requested id {workflow_id!r}"
        )
    nodes = data.get("nodes")
    if not isinstance(nodes, list) or not nodes:
        errors.append("workflow must declare a non-empty nodes list")
        return errors

    seen_ids: set[str] = set()
    for raw in nodes:
        if not isinstance(raw, dict):
            errors.append(f"node entry must be a mapping, got {type(raw).__name__}")
            continue
        node_id = raw.get("id")
        node_type = raw.get("type") or raw.get("toolId")
        if not node_id or not isinstance(node_id, str):
            errors.append("every node must declare a string id")
            continue
        if node_id in seen_ids:
            errors.append(f"duplicate node id: {node_id}")
        seen_ids.add(node_id)
        if not node_type or not isinstance(node_type, str):
            errors.append(f"node {node_id} must declare a type")

    # Builder-load (CPU only, no execution) — catches malformed graphs early.
    try:
        from common_lib.modules.workflows.standard.loader import WorkflowLoader

        WorkflowLoader().builder.load_from_dict(copy.deepcopy(data))
    except Exception as exc:  # noqa: BLE001 - surfaced verbatim to the caller
        errors.append(f"WorkflowLoader builder-load failed: {exc}")

    # Node-type resolution — the builder fabricates generic nodes for unknown
    # types, so resolution is checked explicitly and honestly here.
    known = _known_node_types()
    for raw in nodes:
        if not isinstance(raw, dict):
            continue
        node_id = str(raw.get("id", "?"))
        node_type = raw.get("type") or raw.get("toolId")
        if not isinstance(node_type, str) or not node_type:
            continue
        if node_type == "workflow_ref":
            props = raw.get("properties") or raw.get("inputs") or {}
            ref_id = props.get("workflow_ref_id") or props.get("workflow_id")
            if not ref_id or not isinstance(ref_id, str):
                errors.append(
                    f"node {node_id}: workflow_ref requires properties.workflow_ref_id"
                )
            elif not _resolvable_ref(ref_id, custom_dir):
                errors.append(
                    f"node {node_id}: workflow_ref target {ref_id!r} not found "
                    "(expected templates/workflows/custom/<id>.yaml, "
                    "templates/workflows/<id>.yaml, or a registered workflow)"
                )
            continue
        if node_type in known:
            continue
        if _node_index_knows(node_type):
            continue
        errors.append(f"node {node_id}: unknown node type {node_type!r}")
    return errors


class CustomWorkflowRequest(BaseModel):
    id: str
    name: str = ""
    yaml: str


def _unprocessable(message: str, errors: List[str]) -> HTTPException:
    return HTTPException(
        status_code=422,
        detail={"message": message, "errors": errors},
    )


@router.post(
    "/custom",
    status_code=201,
    dependencies=[Depends(capture_job_actor)],
)
def save_custom_workflow(req: CustomWorkflowRequest) -> Dict[str, Any]:
    """Write a validated custom workflow / stage subflow YAML to disk."""
    if not is_valid_slug(req.id):
        raise _unprocessable(
            "Invalid custom workflow id",
            [
                f"id {req.id!r} must match ^[a-z0-9][a-z0-9_-]{{0,79}}$ "
                "and contain no path separators or '..'"
            ],
        )
    try:
        data = yaml.safe_load(req.yaml)
    except yaml.YAMLError as exc:
        raise _unprocessable("Workflow YAML does not parse", [str(exc)]) from exc
    if isinstance(data, dict) and req.name and not data.get("name"):
        data["name"] = req.name

    errors = validate_custom_workflow(
        data, workflow_id=req.id, custom_dir=CUSTOM_WORKFLOWS_DIR
    )
    if errors:
        raise _unprocessable("Custom workflow validation failed", errors)

    CUSTOM_WORKFLOWS_DIR.mkdir(parents=True, exist_ok=True)
    target = CUSTOM_WORKFLOWS_DIR / f"{req.id}.yaml"
    tmp = CUSTOM_WORKFLOWS_DIR / f".{req.id}.yaml.tmp"
    tmp.write_text(req.yaml, encoding="utf-8")
    tmp.replace(target)

    try:
        from common_lib.modules.workflows.standard.registry.workflow_registry import (
            get_workflow_registry,
        )

        get_workflow_registry().reload()
    except Exception as exc:  # noqa: BLE001 - file is saved; listing catches up on restart
        logger.warning(
            "custom workflow %s saved but registry reload failed: %s", req.id, exc
        )

    return {
        "data": {
            "id": req.id,
            "name": (data or {}).get("name", req.id)
            if isinstance(data, dict)
            else req.id,
            "path": f"templates/workflows/custom/{req.id}.yaml",
        },
        "message": "Custom workflow saved",
    }
