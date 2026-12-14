"""Workflow management API — thin router delegating to WorkflowService in common_lib."""

import asyncio
import json
import logging
import time
from pathlib import Path
from typing import Dict, Any, List, Optional, AsyncGenerator
from fastapi import APIRouter, Depends, HTTPException, Body
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from common_lib.modules.core_infrastructure.jobs.artifacts import job_dir
from common_lib.modules.core_infrastructure.jobs.models import JobRecord
from common_lib.modules.core_infrastructure.jobs.service import get_job_service

from app.modules.jobs.actor import capture_job_actor, owned_job_service
from common_lib.modules.workflows.job_executors import (
    GRAPH_RUN_KIND,
    ensure_workflow_executors_registered,
)
from common_lib.modules.workflows.service import workflow_service

logger = logging.getLogger(__name__)

router = APIRouter(dependencies=[Depends(capture_job_actor)])

TERMINAL_STATUSES = ("completed", "failed", "cancelled")
GRAPH_RUN_TIMEOUT = 600


def _pep_enforce_or_403(action: str, workflow_id: str) -> None:
    """NEX-PX-001 gateway middleware (thin route layer, G1).

    Flag OFF → returns immediately (legacy behaviour byte-identical).
    Flag ON + denied → 403. G2: enforced through the integration port.
    """
    from common_lib.modules.integration.ports.governance import (
        pep_port as _pep_wf_port,
    )

    if not _pep_wf_port.pep_enforcement_enabled():
        return
    checks = {
        "workflow.start": _pep_wf_port.check_workflow_start,
        "workflow.resume": _pep_wf_port.check_workflow_resume,
    }
    verdict = checks[action]("api-user", workflow_id)
    if not verdict.allowed:
        raise HTTPException(
            status_code=403, detail=f"PEP denied {action}: {verdict.reason}"
        )


class WorkflowCreateRequest(BaseModel):
    name: str
    description: str = ""
    category: str = "Vision"
    engine: str = "vision"
    tags: List[str] = []
    author: str = "User"
    status: str = "DRAFT"
    parameters: Dict[str, Any] = {}
    nodes: List[Dict[str, Any]] = []
    edges: List[Dict[str, Any]] = []


class WorkflowUpdateRequest(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    category: Optional[str] = None
    engine: Optional[str] = None
    tags: Optional[List[str]] = None
    author: Optional[str] = None
    status: Optional[str] = None
    parameters: Optional[Dict[str, Any]] = None
    nodes: Optional[List[Dict[str, Any]]] = None
    edges: Optional[List[Dict[str, Any]]] = None


class TemplateGenerationRequest(BaseModel):
    prompt: str
    category: str
    context: Optional[Dict[str, Any]] = None
    options: Optional[Dict[str, Any]] = None


class WorkflowExecuteRequest(BaseModel):
    """Body for POST /workflows/execute (frontend ThreeDWorkflowPanel contract)."""

    workflow_id: str
    inputs: Dict[str, Any] = {}
    workflow: Optional[str] = None
    config: Optional[Any] = None
    timeout: int = 600


# ── Wave 8: canvas validation (POST /workflows/validate) ─────────────────────
# FE minimal canvas shape (id/type/toolId/properties + from/to/fromPort/toPort).
# Additive request models; unknown FE fields (position, label, ...) are ignored
# by Pydantic's default extra handling.


class CanvasValidateNode(BaseModel):
    id: str
    type: Optional[str] = None
    toolId: Optional[str] = None
    properties: Dict[str, Any] = {}
    inputs: Optional[Dict[str, Any]] = None


class CanvasValidateRequest(BaseModel):
    """Body for POST /workflows/validate (Wave 8, additive).

    Edges stay raw dicts (this module's existing graph-payload style):
    the FE edge shape carries ``from`` (a Python keyword), ``source``/
    ``target`` aliases and four port-name spellings, all of which the
    common_lib helper normalises tolerantly.
    """

    nodes: List[CanvasValidateNode] = []
    edges: List[Dict[str, Any]] = []
    strict: bool = False
    name: Optional[str] = None


@router.get("/")
def list_workflows(
    search: Optional[str] = None,
    category: Optional[str] = None,
    limit: int = 200,
    offset: int = 0,
):
    return workflow_service.list_workflows(
        search=search, category=category, limit=limit, offset=offset
    )


@router.post("/", status_code=201)
def create_workflow(req: WorkflowCreateRequest):
    result = workflow_service.create_workflow(
        name=req.name,
        description=req.description,
        category=req.category,
        engine=req.engine,
        tags=req.tags,
        author=req.author,
        status=req.status,
        parameters=req.parameters,
        nodes=req.nodes,
        edges=req.edges,
    )
    return {"data": result, "message": "Workflow created"}


def _param_descriptor(name: str, spec: Any, required: bool) -> Dict[str, Any]:
    """One palette param descriptor from a @node input_schema entry."""
    if isinstance(spec, dict):
        entry: Dict[str, Any] = {
            "name": name,
            "type": str(spec.get("type") or "string"),
            "description": str(spec.get("description") or ""),
            "required": bool(spec.get("required", required)),
        }
        if "default" in spec:
            entry["default"] = spec["default"]
        if isinstance(spec.get("enum_values"), list):
            entry["enum_values"] = spec["enum_values"]
        return entry
    return {
        "name": name,
        "type": str(spec or "string"),
        "description": "",
        "required": required,
    }


def _normalize_node_params(raw: Any) -> List[Dict[str, Any]]:
    """Normalize a @node ``input_schema`` into palette param descriptors.

    Accepts the canonical SchemaObject shape (``{type: object,
    properties: {...}}``), the legacy ``{param: "type"}`` shorthand, or a
    pre-shaped descriptor list. Returns
    ``[{name, type, description, required, ...}]`` entries.
    """
    params: List[Dict[str, Any]] = []
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, dict) and item.get("name"):
                entry = dict(item)
                entry.setdefault("type", "string")
                params.append(entry)
        return params
    if not isinstance(raw, dict) or not raw:
        return params
    properties = raw.get("properties")
    if isinstance(properties, dict):
        required_list = raw.get("required")
        required_names = required_list if isinstance(required_list, list) else []
        for name, spec in properties.items():
            params.append(_param_descriptor(str(name), spec, name in required_names))
        return params
    for name, spec in raw.items():
        params.append(_param_descriptor(str(name), spec, True))
    return params


def _node_field(node: Any, key: str, default: Any = None) -> Any:
    if isinstance(node, dict):
        return node.get(key, default)
    return getattr(node, key, default)


def _shape_node_search_hit(node: Any) -> Dict[str, Any]:
    """Shape one discovered @node into the palette search contract."""
    name = str(_node_field(node, "name") or _node_field(node, "id") or "")
    tags = _node_field(node, "tags") or []
    shaped: Dict[str, Any] = {
        "id": name,
        "name": name,
        "type": name,
        "description": str(_node_field(node, "description") or ""),
        "category": str(_node_field(node, "category") or "uncategorized"),
        "tags": [str(t) for t in tags] if isinstance(tags, list) else [],
        "input_schema": _normalize_node_params(_node_field(node, "input_schema")),
    }
    timeout = _node_field(node, "execution_timeout")
    if isinstance(timeout, (int, float)):
        shaped["execution_timeout"] = timeout
    return shaped


@router.get("/nodes/search")
def search_workflow_nodes(q: str = "", limit: int = 200) -> Dict[str, Any]:
    """Search discoverable @node definitions for workflow-building palettes.

    Thin delegate (G1) to the existing node discovery in
    ``common_lib.modules.nodes_registry`` — no new registry logic here.
    ``q`` is a case-insensitive substring filter over name/description/
    category; ``limit`` is clamped to [1, 500]. Duplicate node names keep
    the first hit (palettes address nodes by name). Returns
    ``{"nodes": [{id, name, type, description, category, tags,
    input_schema}], "total": <matches before cap>}``.
    """
    from common_lib.modules.nodes_registry import discover_nodes

    capped = max(1, min(int(limit if limit is not None else 200), 500))
    needle = (q or "").strip().lower()
    hits: List[Dict[str, Any]] = []
    seen_names: set[str] = set()
    for node in discover_nodes():
        shaped = _shape_node_search_hit(node)
        name = shaped["name"]
        if not name or name in seen_names:
            continue
        if (
            needle
            and needle
            not in " ".join([name, shaped["description"], shaped["category"]]).lower()
        ):
            continue
        seen_names.add(name)
        hits.append(shaped)
    return {"nodes": hits[:capped], "total": len(hits)}


@router.get("/{workflow_id}")
def get_workflow(workflow_id: str):
    result = workflow_service.get_workflow(workflow_id)
    if not result:
        raise HTTPException(
            status_code=404, detail=f"Workflow not found: {workflow_id}"
        )
    return {"data": result}


@router.put("/{workflow_id}")
def update_workflow(workflow_id: str, req: WorkflowUpdateRequest):
    updates = {k: v for k, v in req.model_dump().items() if v is not None}
    result = workflow_service.update_workflow(workflow_id, updates)
    if not result:
        raise HTTPException(
            status_code=404, detail=f"Workflow not found: {workflow_id}"
        )
    return {"data": result, "message": "Workflow updated"}


@router.delete("/{workflow_id}", status_code=204)
def delete_workflow(workflow_id: str):
    if not workflow_service.delete_workflow(workflow_id):
        raise HTTPException(
            status_code=404, detail=f"Workflow not found: {workflow_id}"
        )


@router.post("/{workflow_id}/run")
async def run_workflow(workflow_id: str, inputs: Dict[str, Any] = {}):
    """Run a stored workflow as a background job; stream job-backed SSE.

    Execution runs on a jobs worker thread (off the event loop). The SSE
    channel carries coarse ``progress`` events backed by job progress plus a
    terminal ``workflow.completed``/``workflow.failed`` event with outputs.
    """
    _pep_enforce_or_403("workflow.start", workflow_id)
    workflow = workflow_service.get_workflow(workflow_id)
    if not workflow:
        raise HTTPException(
            status_code=404, detail=f"Workflow not found: {workflow_id}"
        )
    nodes = workflow.get("nodes", [])
    edges = workflow.get("edges", [])
    if not nodes:
        raise HTTPException(status_code=400, detail="Workflow has no nodes")
    record: JobRecord = _submit_graph_run(nodes=nodes, edges=edges, inputs=inputs or {})

    async def sse_wrapper() -> AsyncGenerator[str, None]:
        async for chunk in _poll_graph_job_sse(record.id):
            yield chunk

    return StreamingResponse(sse_wrapper(), media_type="text/event-stream")


@router.post("/submit", status_code=202)
def submit_graph_run(
    nodes: List[Dict[str, Any]] = [],
    edges: List[Dict[str, Any]] = [],
    inputs: Dict[str, Any] = {},
    validate_first: bool = False,
) -> Dict[str, Any]:
    """Submit a node/edge graph run as a background job; 202 {job_id}.

    Wave 8 (additive): ``validate_first=true`` + flag
    ``WORKFLOW_STRICT_VALIDATION_GATE`` on → strict canvas validation
    runs before submission; errors reject with 422 (no job submitted).
    Absent/false field or flag OFF → legacy submission exactly.
    """
    _pep_enforce_or_403("workflow.start", "*")
    if validate_first:
        _enforce_strict_validation_gate({"nodes": nodes or [], "edges": edges or []})
    record: JobRecord = _submit_graph_run(
        nodes=nodes, edges=edges or [], inputs=inputs or {}
    )
    return {"job_id": record.id, "status": record.status}


@router.post("/validate")
def validate_canvas(req: CanvasValidateRequest) -> Dict[str, Any]:
    """Validate an ad-hoc canvas graph without executing (Wave 8).

    Additive endpoint (no legacy route shadowed). Returns
    ``{"data": {valid, issues, cycles_found, execution_order,
    node_count, edge_count, summary}}`` mirroring the W2 dry-run
    summariser fields. Per-edge port-pair issues
    (``code: type_mismatch_port``) appear when
    ``WORKFLOW_PER_PORT_VALIDATION`` is on; ``strict=true`` promotes
    orphan/missing-node/per-port warnings to errors.
    """
    graph: Dict[str, Any] = {
        "name": req.name,
        "nodes": [n.model_dump(exclude_none=True) for n in req.nodes],
        "edges": req.edges,
    }
    return {"data": _validate_canvas_graph(graph, strict=req.strict)}


@router.get("/job/{job_id}")
def graph_job_status(job_id: str) -> Dict[str, Any]:
    """Return graph-run job status, progress, result_refs, outputs (when done)."""
    record: JobRecord | None = get_job_service().get(job_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"Job not found: {job_id}")
    return {"data": _graph_job_payload(record)}


def _frontend_job_status(status: Optional[str]) -> str:
    """Map internal job status to the execute/poll contract the UI expects."""
    mapped = (status or "queued").lower()
    return "queued" if mapped in {"pending", "queued"} else mapped


def _normalize_execution_steps(raw_steps: Any) -> List[Dict[str, Any]]:
    """Map runner trace/step entries to the panel's {id,label,status} shape."""
    steps: List[Dict[str, Any]] = []
    if not isinstance(raw_steps, list):
        return steps
    for entry in raw_steps:
        if not isinstance(entry, dict):
            continue
        node_id = entry.get("node_id") or entry.get("id")
        if not node_id:
            continue
        event_type = str(entry.get("event_type") or "")
        if entry.get("status"):
            step_status = str(entry["status"])
        elif event_type.endswith("exited") or event_type.endswith("completed"):
            step_status = "completed"
        elif event_type.endswith("entered") or event_type.endswith("started"):
            step_status = "running"
        else:
            step_status = "completed"
        steps.append(
            {
                "id": str(node_id),
                "label": str(entry.get("label") or node_id),
                "status": step_status,
                "duration_ms": entry.get("duration_ms"),
                "enabled": entry.get("enabled", True),
            }
        )
    return steps


@router.post("/execute", status_code=202)
def execute_workflow(req: WorkflowExecuteRequest) -> Dict[str, Any]:
    """Submit a YAML workflow run as a background job (202 {execution_id}).

    Thin delegate to the existing dynamic-run job submission
    (``routes/dynamic.py::_submit_dynamic_run`` → DynamicWorkflowRunner);
    ``workflow_id`` is resolved by the dynamic runner (e.g.
    ``three_d_asset_pipeline``) and ``inputs`` become run overrides.
    Poll ``GET /workflows/executions/{execution_id}`` for status/outputs —
    the contract the 3D Asset Pipeline panel already calls.
    """
    from app.modules.workflows.routes.dynamic import _submit_dynamic_run

    _pep_enforce_or_403("workflow.start", req.workflow_id)
    record: JobRecord = _submit_dynamic_run(
        workflow=req.workflow or req.workflow_id,
        config=req.config,
        workflow_id=req.workflow_id,
        overrides=req.inputs or {},
        timeout=req.timeout,
        static=None,
        trace_db=False,
    )
    return {
        "execution_id": record.id,
        "job_id": record.id,
        "status": _frontend_job_status(record.status),
        "workflow_id": req.workflow_id,
    }


@router.get("/executions/{execution_id}")
def get_execution(execution_id: str) -> Dict[str, Any]:
    """Return one execution's status/outputs by job (execution) id.

    Shape matches the panel poller: top-level ``status``/``outputs``/
    ``steps``/``error`` plus the raw job ``result`` when completed.
    """
    record: JobRecord | None = get_job_service().get(execution_id)
    if record is None:
        raise HTTPException(
            status_code=404, detail=f"Execution not found: {execution_id}"
        )
    result: Optional[Dict[str, Any]] = None
    if record.status == "completed":
        result = _read_graph_result(record.id)
    outputs: Dict[str, Any] = {}
    raw_steps: Any = None
    if isinstance(result, dict):
        outputs = result.get("outputs") or {}
        raw_steps = result.get("steps")
    return {
        "execution_id": record.id,
        "job_id": record.id,
        "status": _frontend_job_status(record.status),
        "progress": record.progress,
        "outputs": outputs,
        "steps": _normalize_execution_steps(raw_steps),
        "error": record.error,
        "result": result,
    }


def _strict_validation_gate_enabled() -> bool:
    """Wave 8 gate (default OFF): honour ``validate_first`` on run submits."""
    from common_lib.modules.workflows.feature_flags import (
        is_workflow_strict_validation_gate_enabled,
    )

    return is_workflow_strict_validation_gate_enabled()


def _validate_canvas_graph(
    graph: Dict[str, Any], strict: bool = False
) -> Dict[str, Any]:
    """Thin delegate to the common_lib canvas-validation helper (Wave 8)."""
    from common_lib.modules.workflows.canvas_validation import validate_canvas_graph

    return validate_canvas_graph(graph, strict=strict)


def _enforce_strict_validation_gate(graph: Dict[str, Any]) -> None:
    """Reject (422) when the Wave 8 gate is on and strict validation fails.

    No-op unless ``WORKFLOW_STRICT_VALIDATION_GATE`` is enabled — the
    caller decides invocation via its additive ``validate_first`` field.
    A ``validation_unavailable`` result also rejects: the caller
    explicitly asked for validation, so silently submitting would be a
    false pass (fail-closed for an opt-in request).
    """
    if not _strict_validation_gate_enabled():
        return
    result = _validate_canvas_graph(graph, strict=True)
    if not result.get("valid"):
        raise HTTPException(
            status_code=422,
            detail={
                "error": "validation_failed",
                "valid": False,
                "issues": result.get("issues", []),
                "cycles_found": result.get("cycles_found", []),
                "validation_unavailable": bool(result.get("validation_unavailable")),
            },
        )


def _submit_graph_run(
    nodes: List[Dict[str, Any]],
    edges: List[Dict[str, Any]] | None,
    inputs: Dict[str, Any],
) -> JobRecord:
    """Register executors (idempotent) and submit a graph-run job."""
    ensure_workflow_executors_registered()
    return owned_job_service().submit(
        kind=GRAPH_RUN_KIND,
        params={
            "nodes": nodes,
            "edges": edges or [],
            "inputs": inputs or {},
            "outputs_def": {},
            "halt_on_failure": False,
        },
        timeout=float(GRAPH_RUN_TIMEOUT),
    )


def _read_graph_result(job_id: str) -> Optional[Dict[str, Any]]:
    """Read the persisted result.json artifact for a graph-run job."""
    candidate: Path = job_dir(job_id) / "result.json"
    try:
        if candidate.is_file():
            raw: Any = json.loads(candidate.read_text(encoding="utf-8"))
            return raw if isinstance(raw, dict) else {"value": raw}
    except Exception as exc:  # noqa: BLE001
        logger.warning("workflows: could not read result for job %s: %s", job_id, exc)
    return None


def _graph_job_payload(record: JobRecord) -> Dict[str, Any]:
    """Serialize a graph-run job record plus outputs (when completed)."""
    payload: Dict[str, Any] = record.to_dict()
    if record.status == "completed":
        result: Optional[Dict[str, Any]] = _read_graph_result(record.id)
        if result is not None:
            payload["result"] = result
    return payload


def _node_sse_events_enabled() -> bool:
    """Wave 2 gate (default OFF): emit stored per-node events in job mode."""
    from common_lib.modules.workflows.feature_flags import (
        is_workflow_node_sse_events_enabled,
    )

    return is_workflow_node_sse_events_enabled()


def _node_events_since(result: Any, cursor: int):
    """Thin delegate to the shared envelope cursor helper (common_lib)."""
    from common_lib.modules.workflows.node_events import node_events_since

    return node_events_since(result, cursor)


async def _poll_graph_job_sse(job_id: str) -> AsyncGenerator[str, None]:
    """Yield SSE progress events backed by graph-run job progress.

    Wave 2 (flag ``WORKFLOW_NODE_SSE_EVENTS``, default OFF): when on, the
    stored per-node envelope events (``result["node_events"]`` written by
    ``job_executors._run_graph_async``) are emitted by cursor — no
    duplicates across polls, always before the terminal event. Legacy
    ``progress{percent}`` and terminal events are unchanged either way.
    """
    deadline: float = time.time() + float(GRAPH_RUN_TIMEOUT) + 30.0
    last_progress: float = -1.0
    node_cursor: int = 0
    yield f"data: {json.dumps({'event_type': 'workflow.started', 'job_id': job_id})}\n\n"
    while True:
        record: JobRecord | None = get_job_service().get(job_id)
        if record is None:
            yield f"data: {json.dumps({'event_type': 'workflow.failed', 'job_id': job_id, 'error': 'job not found'})}\n\n"
            return
        if record.progress != last_progress:
            last_progress = record.progress
            yield f"data: {json.dumps({'event_type': 'progress', 'job_id': job_id, 'percent': record.progress, 'status': record.status})}\n\n"
        if _node_sse_events_enabled():
            result_snapshot = _read_graph_result(job_id)
            if result_snapshot is not None:
                fresh_events, node_cursor = _node_events_since(
                    result_snapshot, node_cursor
                )
                for node_event in fresh_events:
                    yield f"data: {json.dumps(node_event, default=str)}\n\n"
        if record.status in TERMINAL_STATUSES:
            if record.status == "completed":
                result: Optional[Dict[str, Any]] = _read_graph_result(job_id)
                final: Dict[str, Any] = {
                    "event_type": "workflow.completed",
                    "job_id": job_id,
                    "outputs": (result or {}).get("outputs", {}),
                }
                yield f"data: {json.dumps(final, default=str)}\n\n"
            else:
                yield f"data: {json.dumps({'event_type': 'workflow.failed', 'job_id': job_id, 'error': record.error or record.status})}\n\n"
            return
        if time.time() > deadline:
            yield f"data: {json.dumps({'event_type': 'workflow.failed', 'job_id': job_id, 'error': 'progress poll timed out'})}\n\n"
            return
        await asyncio.sleep(0.5)


@router.post("/generate-template")
async def generate_template(request: TemplateGenerationRequest):
    return workflow_service.generate_template(
        prompt=request.prompt,
        category=request.category,
        context=request.context,
        options=request.options,
    )


@router.post("/run-stream")
async def run_workflow_stream(
    nodes: List[Dict[str, Any]] = [],
    edges: List[Dict[str, Any]] = None,
    inputs: Dict[str, Any] = {},
    validate_first: bool = False,
):
    """Submit an ad-hoc graph run as a background job; stream job-backed SSE.

    Wave 8 (additive): ``validate_first=true`` + flag
    ``WORKFLOW_STRICT_VALIDATION_GATE`` on → strict validation before
    submission, 422 on errors (no job submitted).
    """
    _pep_enforce_or_403("workflow.resume", "*")
    if validate_first:
        _enforce_strict_validation_gate({"nodes": nodes or [], "edges": edges or []})
    record: JobRecord = _submit_graph_run(
        nodes=nodes, edges=edges or [], inputs=inputs or {}
    )

    async def sse_wrapper() -> AsyncGenerator[str, None]:
        async for chunk in _poll_graph_job_sse(record.id):
            yield chunk

    return StreamingResponse(sse_wrapper(), media_type="text/event-stream")
