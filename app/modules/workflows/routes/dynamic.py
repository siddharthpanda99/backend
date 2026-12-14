"""
Dynamic Workflow Execution API — Run any YAML workflow + data-config pair.

Execution model: runs are dispatched as background jobs via the jobs module
(``common_lib.modules.core_infrastructure.jobs``) so long workflow work never blocks the FastAPI
event loop.

Endpoints:
    POST /api/v1/workflows/dynamic/run          — Submit run, 202 {job_id}
    GET  /api/v1/workflows/dynamic/job/{job_id} — Job status + result
    POST /api/v1/workflows/dynamic/run-stream   — SSE progress backed by job progress
    WS   /api/v1/workflows/dynamic/ws/run-stream — WS progress backed by job progress
    GET  /api/v1/workflows/dynamic/workflows    — List available workflows
    GET  /api/v1/workflows/dynamic/configs      — List available data-configs
    POST /api/v1/workflows/dynamic/validate     — Validate workflow + config merge (dry run)
"""

import asyncio
import dataclasses
import json
import logging
import time
from pathlib import Path
from typing import Any, Dict, Optional, AsyncGenerator
from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from common_lib.modules.core_infrastructure.jobs.artifacts import job_dir
from common_lib.modules.core_infrastructure.jobs.models import JobRecord
from common_lib.modules.core_infrastructure.jobs.service import get_job_service

from app.modules.jobs.actor import capture_job_actor, owned_job_service
from common_lib.modules.workflows.job_executors import (
    DYNAMIC_RUN_KIND,
    ensure_workflow_executors_registered,
)

logger = logging.getLogger(__name__)

router = APIRouter()

TERMINAL_STATUSES = ("completed", "failed", "cancelled")


class DynamicRunRequest(BaseModel):
    """Request body for dynamic workflow execution."""

    workflow: Optional[str] = Field(
        None,
        description="Workflow YAML path, dict content, or workflow_id from registry",
    )
    config: Optional[str] = Field(
        None,
        description="Data-config YAML path or dict content",
    )
    workflow_id: Optional[str] = Field(
        None,
        description="Workflow ID from registry (alternative to workflow field)",
    )
    overrides: Optional[Dict[str, Any]] = Field(
        None,
        description="Runtime parameter overrides (applied last, highest priority)",
    )
    timeout: int = Field(600, description="Max execution time in seconds")
    static: Optional[bool] = Field(
        None,
        description="True for deterministic static execution (no discovery/registry); False for full engine; None for preset detection",
    )
    trace_db: bool = Field(
        False,
        description="When running in static mode, persist trace events to observability DB",
    )
    validate_first: bool = Field(
        False,
        description="Wave 8 (additive): when true AND the WORKFLOW_STRICT_VALIDATION_GATE flag is on, strictly validate the merged workflow before submitting; validation errors reject with 422 and no job is submitted. Absent/false or flag OFF = legacy submission exactly.",
    )


class DynamicValidateRequest(BaseModel):
    """Request body for dry-run validation."""

    workflow: Optional[str] = None
    config: Optional[str] = None
    workflow_id: Optional[str] = None
    overrides: Optional[Dict[str, Any]] = None


def _get_runner():
    from common_lib.modules.workflows.dynamic_runner import get_dynamic_runner

    return get_dynamic_runner()


def _node_sse_events_enabled() -> bool:
    """Wave 2 gate (default OFF): emit stored per-node events in job mode."""
    from common_lib.modules.workflows.feature_flags import (
        is_workflow_node_sse_events_enabled,
    )

    return is_workflow_node_sse_events_enabled()


def _dry_run_validation_enabled() -> bool:
    """Wave 2 gate (default OFF): additive dry-run validate fields."""
    from common_lib.modules.workflows.feature_flags import (
        is_workflow_dry_run_validation_enabled,
    )

    return is_workflow_dry_run_validation_enabled()


def _strict_validation_gate_enabled() -> bool:
    """Wave 8 gate (default OFF): honour ``validate_first`` on run submits."""
    from common_lib.modules.workflows.feature_flags import (
        is_workflow_strict_validation_gate_enabled,
    )

    return is_workflow_strict_validation_gate_enabled()


def _load_merged_dynamic_graph(
    workflow: Any | None,
    config: Any | None,
    workflow_id: Optional[str],
    overrides: Optional[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    """Load + merge a dynamic workflow exactly like ``POST /validate``.

    Returns the merged graph, or ``None`` when the graph cannot be built
    (workflow unresolved, or load/merge raised) — callers then degrade to
    the legacy submission path with a warning, mirroring the Wave 8 HTTP
    gate precedent: the gate is an opt-in extra check, not a new failure
    mode for unresolvable workflows, whose existing error surfaces at job
    execution as before. A ``None`` here is NOT a validation failure; an
    unavailable validator is signalled separately by
    :func:`validate_canvas_graph` (``valid=False``).
    """
    try:
        runner = _get_runner()
        wf = runner.load_workflow(workflow or workflow_id, workflow_id)
        if not wf:
            logger.warning(
                "strict validation gate: workflow %s could not be loaded; "
                "proceeding with legacy submission",
                workflow or workflow_id,
            )
            return None
        cfg = runner.load_config(config)
        merged = runner.merge(wf, cfg, overrides)
    except Exception as exc:  # noqa: BLE001 — degrade to legacy path (see docstring)
        logger.warning(
            "strict validation gate: load/merge failed (%s); proceeding "
            "with legacy submission",
            exc,
        )
        return None
    return merged


def _strict_validation_failure_detail(
    merged: Dict[str, Any],
) -> Optional[Dict[str, Any]]:
    """Strict-validate ``merged``; return the 422-shaped detail or ``None``.

    ``validation_unavailable`` results (``valid`` is False) are failures
    here: the caller explicitly asked for validation, so silently
    submitting would be a false pass (fail-closed, per the W8 HTTP gate).
    """
    from common_lib.modules.workflows.canvas_validation import validate_canvas_graph

    result = validate_canvas_graph(merged, strict=True)
    if result.get("valid"):
        return None
    return {
        "error": "validation_failed",
        "valid": False,
        "issues": result.get("issues", []),
        "cycles_found": result.get("cycles_found", []),
        "validation_unavailable": bool(result.get("validation_unavailable")),
    }


def _enforce_dynamic_validation_gate(req: DynamicRunRequest) -> None:
    """Wave 8 strict pre-run gate for dynamic HTTP submits (opt-in).

    Loads + merges the workflow exactly like ``POST /validate`` and runs
    the common_lib canvas validator in strict mode. Load/merge failures
    degrade to the legacy path (log + proceed) — see
    :func:`_load_merged_dynamic_graph`. The WS run-stream submit path
    uses the same shared helpers via :func:`_ws_strict_validation_failure`.
    """
    if not getattr(req, "validate_first", False):
        return
    if not _strict_validation_gate_enabled():
        return
    merged = _load_merged_dynamic_graph(
        req.workflow or req.workflow_id, req.config, req.workflow_id, req.overrides
    )
    if merged is None:
        return
    failure = _strict_validation_failure_detail(merged)
    if failure is not None:
        raise HTTPException(status_code=422, detail=failure)


def _ws_strict_validation_failure(
    *,
    workflow: Any | None,
    config: Any | None,
    workflow_id: Optional[str],
    overrides: Optional[Dict[str, Any]],
    validate_first: bool,
) -> Optional[Dict[str, Any]]:
    """Wave 8 tail: WS run-stream variant of the dynamic HTTP gate.

    Returns the failure detail dict (same fields as the HTTP 422 body)
    when ``validate_first`` is true AND ``WORKFLOW_STRICT_VALIDATION_GATE``
    is on AND strict validation fails (including
    ``validation_unavailable`` — fail-closed). Returns ``None`` to
    proceed with the legacy submission exactly: no ``validate_first``,
    flag OFF, a valid graph, or a graph that cannot be loaded/merged
    (load/merge failures degrade to legacy with a warning, exactly as
    the HTTP gate does — see :func:`_load_merged_dynamic_graph`).
    """
    if not validate_first:
        return None
    if not _strict_validation_gate_enabled():
        return None
    merged = _load_merged_dynamic_graph(workflow, config, workflow_id, overrides)
    if merged is None:
        return None
    return _strict_validation_failure_detail(merged)


def _node_events_since(result: Any, cursor: int):
    """Thin delegate to the shared envelope cursor helper (common_lib)."""
    from common_lib.modules.workflows.node_events import node_events_since

    return node_events_since(result, cursor)


def _submit_dynamic_run(
    workflow: Any | None,
    config: Any | None,
    workflow_id: Optional[str],
    overrides: Optional[Dict[str, Any]],
    timeout: int,
    static: Optional[bool] = None,
    trace_db: bool = False,
) -> JobRecord:
    """Register executors (idempotent) and submit a dynamic-run job."""
    ensure_workflow_executors_registered()
    return owned_job_service().submit(
        kind=DYNAMIC_RUN_KIND,
        params={
            "workflow": workflow,
            "config": config,
            "workflow_id": workflow_id,
            "overrides": overrides or {},
            "timeout": timeout,
            "static": static,
            "trace_db": trace_db,
        },
        timeout=float(timeout),
    )


def _read_job_result(job_id: str) -> Optional[Dict[str, Any]]:
    """Read the persisted result.json artifact for a job, if present."""
    candidate: Path = job_dir(job_id) / "result.json"
    try:
        if candidate.is_file():
            raw: Any = json.loads(candidate.read_text(encoding="utf-8"))
            return raw if isinstance(raw, dict) else {"value": raw}
    except Exception as exc:  # noqa: BLE001
        logger.warning("dynamic: could not read result for job %s: %s", job_id, exc)
    return None


def _job_status_payload(record: JobRecord) -> Dict[str, Any]:
    """Serialize a job record plus its result artifact (when completed)."""
    payload: Dict[str, Any] = record.to_dict()
    if record.status == "completed":
        result: Optional[Dict[str, Any]] = _read_job_result(record.id)
        if result is not None:
            payload["result"] = result
    return payload


async def _poll_job_sse(job_id: str, timeout: int) -> AsyncGenerator[str, None]:
    """Yield SSE progress events backed by job progress until terminal.

    Wave 2 (flag ``WORKFLOW_NODE_SSE_EVENTS``, default OFF): when on, the
    stored per-node envelope events (``result["node_events"]`` written by
    the job executor) are emitted by cursor — no duplicates across polls,
    always before the terminal event. Legacy ``progress{percent}`` and
    terminal events are emitted exactly as before either way.
    """
    deadline: float = time.time() + float(timeout) + 30.0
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
            result_snapshot = _read_job_result(job_id)
            if result_snapshot is not None:
                fresh_events, node_cursor = _node_events_since(
                    result_snapshot, node_cursor
                )
                for node_event in fresh_events:
                    yield f"data: {json.dumps(node_event, default=str)}\n\n"
        if record.status in TERMINAL_STATUSES:
            if record.status == "completed":
                result: Optional[Dict[str, Any]] = _read_job_result(job_id)
                yield f"data: {json.dumps({'event_type': 'workflow.completed', 'job_id': job_id, 'result': result or {}}, default=str)}\n\n"
            else:
                yield f"data: {json.dumps({'event_type': 'workflow.failed', 'job_id': job_id, 'error': record.error or record.status})}\n\n"
            return
        if time.time() > deadline:
            yield f"data: {json.dumps({'event_type': 'workflow.failed', 'job_id': job_id, 'error': 'progress poll timed out'})}\n\n"
            return
        await asyncio.sleep(0.5)


# NOTE: capture_job_actor is attached endpoint-level on the HTTP submit routes
# only — this router also declares a websocket route, and FastAPI does not
# inject Request-backed dependencies into WebSocket route deps (it raises at
# request time). The WS handler below therefore submits un-stamped
# (user_id="").
@router.post("/run", status_code=202, dependencies=[Depends(capture_job_actor)])
def dynamic_run(req: DynamicRunRequest):
    """
    Submit a YAML workflow + data-config run as a background job.

    Returns 202 ``{job_id}`` immediately — the run executes on a jobs worker
    thread, never on the event loop. Poll ``GET /job/{job_id}`` for status
    and the result artifact ref.

    Wave 8 (additive): ``validate_first=true`` + flag on → strict
    validation first; errors → 422, no job submitted.
    """
    _enforce_dynamic_validation_gate(req)
    record: JobRecord = _submit_dynamic_run(
        workflow=req.workflow or req.workflow_id,
        config=req.config,
        workflow_id=req.workflow_id,
        overrides=req.overrides,
        timeout=req.timeout,
        static=req.static,
        trace_db=req.trace_db,
    )
    return {"job_id": record.id, "status": record.status}


@router.get("/job/{job_id}")
def dynamic_job_status(job_id: str):
    """Return job status, progress, result_refs, and the result (when done)."""
    record: JobRecord | None = get_job_service().get(job_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"Job not found: {job_id}")
    return {"data": _job_status_payload(record)}


@router.post("/run-stream", dependencies=[Depends(capture_job_actor)])
async def dynamic_run_stream(req: DynamicRunRequest):
    """
    Submit the run as a background job and stream SSE progress events backed
    by job progress, finishing with ``workflow.completed``/``workflow.failed``.

    Wave 8 (additive): ``validate_first=true`` + flag on → strict
    validation first; errors → 422, no job submitted.
    """
    _enforce_dynamic_validation_gate(req)
    record: JobRecord = _submit_dynamic_run(
        workflow=req.workflow or req.workflow_id,
        config=req.config,
        workflow_id=req.workflow_id,
        overrides=req.overrides,
        timeout=req.timeout,
        static=req.static,
        trace_db=req.trace_db,
    )
    return StreamingResponse(
        _poll_job_sse(record.id, req.timeout), media_type="text/event-stream"
    )


@router.get("/workflows")
def list_workflows(category: Optional[str] = None):
    """List all available YAML workflows from the registry."""
    runner = _get_runner()
    workflows = runner.list_workflows()
    if category:
        workflows = [
            w for w in workflows if w.get("category", "").lower() == category.lower()
        ]
    return {"data": workflows, "total": len(workflows)}


@router.get("/configs")
def list_configs(workflow_id: Optional[str] = None):
    """List all available data-configs, optionally filtered by workflow_id."""
    runner = _get_runner()
    configs = runner.list_configs(workflow_id=workflow_id)
    return {"data": configs, "total": len(configs)}


# ═══════════════════════════════════════════════════════════════════════════
# WebSocket Streaming Endpoint
# ═══════════════════════════════════════════════════════════════════════════


@router.websocket("/ws/run-stream")
async def dynamic_ws_run_stream(websocket: WebSocket):
    """
    WebSocket endpoint for real-time workflow execution progress.

    Execution runs as a background job (off the event loop); this socket only
    polls job progress and forwards it. Clients get coarse ``progress`` +
    terminal ``result``/``error``; with ``WORKFLOW_NODE_SSE_EVENTS`` on,
    stored per-node envelope events (``type: node_*``) are additionally
    forwarded by cursor before the terminal message.

    Protocol:
      Client → Server:
        { "type": "ping" }                                    — probe / keepalive
        { "type": "run", "workflow": ..., "config": ..., "params": {...} }  — execute
        { "type": "abort" }                                   — cancel running execution

      Server → Client:
        { "type": "pong", "ts": ... }                         — probe response
        { "type": "connected", "server": "..." }              — handshake
        { "type": "progress", "percent": 50, "message": "...", "phase": "..." } — progress
        { "type": "result", "status": "success", "data": {...} }               — final result
        { "type": "error", "message": "..." }                 — error

    Wave 8 tail (additive): a ``run`` message may carry
    ``"validate_first": true``. When true AND
    ``WORKFLOW_STRICT_VALIDATION_GATE`` is on, the merged graph is
    strictly validated before submission (same shared helpers as the
    HTTP dynamic gate; load/merge failures degrade to legacy with a
    warning). Validation errors (including an unavailable validator)
    send ``{type: "error", error: "validation_failed", valid: false,
    issues, cycles_found, validation_unavailable}`` — the HTTP 422 body
    fields plus ``type`` — and close the socket with code 1008
    (policy violation) without submitting any job.
    """
    await websocket.accept()
    logger.info("[WS] Client connected to /ws/run-stream")

    # Send handshake
    await websocket.send_json(
        {
            "type": "connected",
            "server": "dynamic-workflow",
            "ts": time.time(),
        }
    )

    running_task = None
    current_job_id: Optional[str] = None

    async def _forward_job(job_id: str) -> None:
        """Poll a background job and forward progress/result over WS."""
        nonlocal running_task
        start = time.time()
        last_progress: float = -1.0
        node_cursor: int = 0
        try:
            while True:
                record: JobRecord | None = get_job_service().get(job_id)
                if record is None:
                    await websocket.send_json(
                        {"type": "error", "message": f"Job not found: {job_id}"}
                    )
                    return
                if record.progress != last_progress:
                    last_progress = record.progress
                    await websocket.send_json(
                        {
                            "type": "progress",
                            "percent": record.progress,
                            "message": f"Job {record.status}",
                            "phase": record.status,
                            "job_id": job_id,
                        }
                    )
                if _node_sse_events_enabled():
                    result_snapshot = _read_job_result(job_id)
                    if result_snapshot is not None:
                        fresh_events, node_cursor = _node_events_since(
                            result_snapshot, node_cursor
                        )
                        for node_event in fresh_events:
                            await websocket.send_json(node_event)
                if record.status in TERMINAL_STATUSES:
                    elapsed = time.time() - start
                    if record.status == "completed":
                        await websocket.send_json(
                            {
                                "type": "result",
                                "status": "success",
                                "job_id": job_id,
                                "data": _read_job_result(job_id) or {},
                                "elapsed": round(elapsed, 2),
                            }
                        )
                    else:
                        await websocket.send_json(
                            {
                                "type": "error",
                                "message": record.error or record.status,
                                "job_id": job_id,
                            }
                        )
                    return
                await asyncio.sleep(0.5)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.error("[WS] Job forward error: %s", e)
            try:
                await websocket.send_json({"type": "error", "message": str(e)})
            except Exception:
                pass
        finally:
            running_task = None

    try:
        while True:
            raw = await websocket.receive_text()
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                await websocket.send_json({"type": "error", "message": "Invalid JSON"})
                continue

            msg_type = msg.get("type", "")

            # ── Ping / Probe ──
            if msg_type == "ping":
                await websocket.send_json(
                    {"type": "pong", "ts": msg.get("ts", time.time())}
                )
                continue

            # ── Abort ──
            if msg_type == "abort":
                if current_job_id:
                    get_job_service().cancel(current_job_id)
                    await websocket.send_json(
                        {
                            "type": "progress",
                            "percent": 0,
                            "message": "Aborted",
                            "phase": "cancelled",
                        }
                    )
                if running_task:
                    running_task.cancel()
                continue

            # ── Run Workflow (submit as background job) ──
            if msg_type == "run":
                workflow = msg.get("workflow") or msg.get("workflow_id")
                config = msg.get("config")
                params = msg.get("params") or msg.get("overrides")

                if not workflow:
                    await websocket.send_json(
                        {"type": "error", "message": "Missing 'workflow' field"}
                    )
                    continue

                # Wave 8 tail: strict pre-run gate (additive, opt-in).
                # Runs after the legacy missing-workflow check and BEFORE
                # any previous run is cancelled or a job is submitted, so
                # a rejected run leaves prior state untouched. No
                # ``validate_first`` / flag OFF / load-merge failure ⇒
                # legacy exactly (see _ws_strict_validation_failure).
                failure = _ws_strict_validation_failure(
                    workflow=workflow,
                    config=config,
                    workflow_id=msg.get("workflow_id"),
                    overrides=params if isinstance(params, dict) else None,
                    validate_first=bool(msg.get("validate_first", False)),
                )
                if failure is not None:
                    await websocket.send_json({"type": "error", **failure})
                    await websocket.close(code=1008, reason="validation_failed")
                    return

                # Cancel any previous run
                if current_job_id:
                    get_job_service().cancel(current_job_id)
                if running_task:
                    running_task.cancel()

                # WS submits are un-stamped: FastAPI can't resolve the HTTP
                # identity dependency inside a websocket handler.
                record = _submit_dynamic_run(
                    workflow=workflow,
                    config=config,
                    workflow_id=msg.get("workflow_id"),
                    overrides=params if isinstance(params, dict) else None,
                    timeout=int(msg.get("timeout", 600)),
                    static=msg.get("static"),
                    trace_db=bool(msg.get("trace_db", False)),
                )
                current_job_id = record.id
                await websocket.send_json(
                    {
                        "type": "progress",
                        "percent": 0,
                        "message": "Job submitted",
                        "phase": "queued",
                        "job_id": record.id,
                    }
                )
                running_task = asyncio.create_task(_forward_job(record.id))
                continue

            # Unknown message type
            await websocket.send_json(
                {"type": "error", "message": f"Unknown type: {msg_type}"}
            )

    except WebSocketDisconnect:
        logger.info("[WS] Client disconnected")
        if current_job_id:
            get_job_service().cancel(current_job_id)
    except Exception as e:
        logger.error("[WS] Error: %s", e)
        try:
            await websocket.close(code=1011, reason=str(e))
        except Exception:
            pass


# ── Wave 2 dry-run validation seams ────────────────────────────────────────────
# CanvasValidator lives in the orchestration module and has no
# integration/ports accessor; Backend transport may import common_lib
# directly (existing routes do), so the thin call lives here — keeping
# common_lib's cross-module guard unchanged. The validator instance is
# expensive to build (scans node-definition templates), hence the lazy
# module-level singleton.

_canvas_validator_singleton: Any = None


def _get_canvas_validator() -> Any:
    global _canvas_validator_singleton
    if _canvas_validator_singleton is None:
        from common_lib.modules.orchestration.workflow.canvas_validator import (
            CanvasValidator,
        )

        _canvas_validator_singleton = CanvasValidator()
    return _canvas_validator_singleton


def _serialize_validation_result(result: Any) -> Dict[str, Any]:
    """Serialize a CanvasValidator result (dataclass / dict / model)."""
    if isinstance(result, dict):
        return result
    if dataclasses.is_dataclass(result):
        return dataclasses.asdict(result)
    for method_name in ("model_dump", "to_dict"):
        method = getattr(result, method_name, None)
        if callable(method):
            dumped = method()
            if isinstance(dumped, dict):
                return dumped
    return {
        "valid": bool(getattr(result, "valid", False)),
        "issues": [],
        "node_count": getattr(result, "node_count", 0),
        "edge_count": getattr(result, "edge_count", 0),
        "cycles_found": list(getattr(result, "cycles_found", []) or []),
        "summary": str(getattr(result, "summary", "") or ""),
    }


def _validate_merged_workflow(merged: Dict[str, Any]) -> Dict[str, Any]:
    return _serialize_validation_result(_get_canvas_validator().validate(merged))


def _compute_merged_execution_order(merged: Dict[str, Any]) -> list:
    """Topological order via the existing WorkflowStateBuilder helper.

    Reuses ``WorkflowStateBuilder.from_workflow_yaml`` (which delegates to
    its Kahn ``_compute_execution_order``) — no second topo sort is written
    here. Edges are alias-normalised (``source``/``target`` → ``from``/``to``,
    the tolerant-loader aliases) and id-less nodes dropped before the call,
    matching that helper's input expectations.
    """
    from common_lib.modules.workflows.standard.state_builder import (
        WorkflowStateBuilder,
    )

    nodes = [
        n for n in (merged.get("nodes") or []) if isinstance(n, dict) and n.get("id")
    ]
    edges = []
    for edge in merged.get("edges") or []:
        if isinstance(edge, dict):
            edges.append(
                {
                    "from": edge.get("from") or edge.get("source"),
                    "to": edge.get("to") or edge.get("target"),
                }
            )
    normalized = {
        "id": merged.get("id", "unknown"),
        "nodes": nodes,
        "edges": edges,
    }
    state_def = WorkflowStateBuilder.from_workflow_yaml(normalized)
    return list(state_def.execution_order or [])


@router.post("/validate")
def dynamic_validate(req: DynamicValidateRequest):
    """
    Dry-run: merge workflow + config and return the resolved graph
    without executing. Useful for debugging parameter resolution.

    With ``WORKFLOW_DRY_RUN_VALIDATION`` on, the payload additionally
    carries ``dry_run: true``, ``validation`` (CanvasValidator result,
    including ``cycles_found``) and ``execution_order`` (topological).
    """
    runner = _get_runner()

    wf = runner.load_workflow(req.workflow or req.workflow_id, req.workflow_id)
    if not wf:
        raise HTTPException(
            status_code=404,
            detail=f"Workflow not found: {req.workflow or req.workflow_id}",
        )

    cfg = runner.load_config(req.config)
    merged = runner.merge(wf, cfg, req.overrides)

    data: Dict[str, Any] = {
        "workflow_id": merged.get("id"),
        "node_count": len(merged.get("nodes", [])),
        "edge_count": len(merged.get("edges", [])),
        "resolved_params": merged.get("metadata", {}).get("resolved_params", {}),
        "nodes": [
            {
                "id": n.get("id"),
                "type": n.get("type"),
                "properties": n.get("properties") or n.get("inputs", {}),
            }
            for n in merged.get("nodes", [])
        ],
        "edges": merged.get("edges", []),
    }

    # Wave 2 (additive, flag-gated): dry-run validation + execution order.
    # Legacy fields above are unchanged in both modes; validator/order
    # failures degrade to error fields inside ``data`` — never a 500 from
    # the validate endpoint (matches this route's existing style of
    # returning structured detail rather than crashing on bad graphs).
    if _dry_run_validation_enabled():
        data["dry_run"] = True
        try:
            data["validation"] = _validate_merged_workflow(merged)
        except Exception as exc:  # noqa: BLE001
            logger.warning("dynamic validate: validator failed: %s", exc)
            data["validation"] = {"valid": False, "error": str(exc), "issues": []}
        try:
            data["execution_order"] = _compute_merged_execution_order(merged)
        except Exception as exc:  # noqa: BLE001
            logger.warning("dynamic validate: execution order failed: %s", exc)
            data["execution_order"] = []
            data["execution_order_error"] = str(exc)

    return {"data": data}
