"""Workflow Evolution API routes — thin transport layer.

Purely additive (G4): all business logic lives in
``common_lib.modules.workflow_evolution.service``; this router only parses
input, delegates to the service, shapes Pydantic responses, and translates
typed domain exceptions to HTTP (rules 07, 10, 15).

Every endpoint is feature-gated by the master flag
``workflow_evolution.enabled`` (fail-closed, OFF by default, rule 13 /
G9), checked at the entry point before any sub-capability flag is
evaluated. Sub-capability flags (node substitution / safe promotion /
Pareto optimization) are enforced inside the service layer as defense in
depth.

Cross-module access to the workflows engine goes through
``integration/ports/workflows`` inside the service (rule 06 / G2) — this
router never imports ``common_lib.modules.workflows`` directly.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from common_lib.modules.workflow_evolution.exceptions import (
    InvalidNodeOperationError,
    InvalidTransitionError,
    ParetoOptimizationError,
    ValidationFailedError,
    WorkflowEvolutionError,
    WorkflowNotFoundError,
)
from common_lib.modules.workflow_evolution.feature_flags import (
    WORKFLOW_EVOLUTION_ENABLED_FLAG,
    is_workflow_evolution_enabled,
    is_workflow_node_substitution_enabled,
    is_workflow_pareto_optimization_enabled,
    is_workflow_safe_promotion_enabled,
)
from common_lib.modules.workflow_evolution.service import WorkflowEvolutionService

router = APIRouter(prefix="/api/v1/workflow-evolution", tags=["workflow_evolution"])

_service = WorkflowEvolutionService()


# ---------------------------------------------------------------------------
# Feature flag — master switch, fail-closed, OFF by default (rule 13 / G9)
# ---------------------------------------------------------------------------


def _require_enabled() -> None:
    """Fail-closed master guard: 503 until ``workflow_evolution.enabled`` is on."""
    if not is_workflow_evolution_enabled():
        raise HTTPException(
            status_code=503,
            detail="Workflow Evolution is disabled (workflow_evolution.enabled=off)",
        )


# ---------------------------------------------------------------------------
# Exception translation (rule 10: typed errors -> HTTP at the boundary)
# ---------------------------------------------------------------------------


def _http_error(exc: Exception) -> HTTPException:
    """Map a workflow_evolution domain error to an HTTPException."""
    if isinstance(exc, HTTPException):
        raise exc
    if isinstance(exc, WorkflowNotFoundError):
        status = 404
    elif isinstance(exc, InvalidNodeOperationError):
        status = 400
    elif isinstance(exc, ValidationFailedError):
        status = 422
    elif isinstance(exc, InvalidTransitionError):
        status = 409
    elif isinstance(exc, ParetoOptimizationError):
        status = 422
    else:
        status = 500
    detail = exc.message if isinstance(exc, WorkflowEvolutionError) else str(exc)
    return HTTPException(status_code=status, detail=detail)


# ---------------------------------------------------------------------------
# Request / response schemas (API contract; mirrors service return shape)
# ---------------------------------------------------------------------------


class NodeSubstituteRequest(BaseModel):
    workflow_id: str = Field(..., min_length=1)
    old_node_id: str = Field(..., min_length=1)
    new_node_definition: dict[str, Any] = Field(default_factory=dict)
    actor: str = Field(default="system", max_length=128)
    change_note: str = Field(default="", max_length=512)


class NodeSubstituteResponse(BaseModel):
    workflow: dict[str, Any]


class NodeFuseRequest(BaseModel):
    workflow_id: str = Field(..., min_length=1)
    node_ids: list[str] = Field(..., min_length=2)
    fused_definition: dict[str, Any] = Field(default_factory=dict)
    actor: str = Field(default="system", max_length=128)
    change_note: str = Field(default="", max_length=512)


class NodeFuseResponse(BaseModel):
    workflow: dict[str, Any]


class NodeEliminateRequest(BaseModel):
    workflow_id: str = Field(..., min_length=1)
    node_id: str = Field(..., min_length=1)
    actor: str = Field(default="system", max_length=128)
    change_note: str = Field(default="", max_length=512)


class NodeEliminateResponse(BaseModel):
    workflow: dict[str, Any]


class WorkflowTransitionRequest(BaseModel):
    workflow_id: str = Field(..., min_length=1)
    actor: str = Field(default="system", max_length=128)
    reason: str = Field(default="", max_length=512)


class WorkflowTransitionResponse(BaseModel):
    workflow: dict[str, Any]


class ParetoOptimizeRequest(BaseModel):
    workflow_id: str = Field(..., min_length=1)
    objectives: list[str] = Field(..., min_length=1)
    actor: str = Field(default="system", max_length=128)
    max_candidates: int = Field(default=64, ge=1, le=1000)


class ParetoOptimizeResponse(BaseModel):
    front: dict[str, Any]


# ---------------------------------------------------------------------------
# Node substitution / fusion / elimination (gated by node substitution flag)
# ---------------------------------------------------------------------------


@router.post("/node/substitute", response_model=NodeSubstituteResponse)
async def substitute_node(request: NodeSubstituteRequest) -> NodeSubstituteResponse:
    """Replace a node in a workflow and rewire its edges."""
    _require_enabled()
    if not is_workflow_node_substitution_enabled():
        raise HTTPException(
            status_code=503,
            detail="Workflow node substitution is disabled",
        )
    try:
        result = _service.substitute_node(
            workflow_id=request.workflow_id,
            old_node_id=request.old_node_id,
            new_node_definition=request.new_node_definition,
            actor=request.actor,
            change_note=request.change_note,
        )
        return NodeSubstituteResponse(workflow=result)
    except Exception as exc:  # noqa: BLE001 — translate all domain errors to HTTP
        raise _http_error(exc)


@router.post("/nodes/fuse", response_model=NodeFuseResponse)
async def fuse_nodes(request: NodeFuseRequest) -> NodeFuseResponse:
    """Merge multiple nodes into a single fused node."""
    _require_enabled()
    if not is_workflow_node_substitution_enabled():
        raise HTTPException(
            status_code=503,
            detail="Workflow node substitution is disabled",
        )
    try:
        result = _service.fuse_nodes(
            workflow_id=request.workflow_id,
            node_ids=request.node_ids,
            fused_definition=request.fused_definition,
            actor=request.actor,
            change_note=request.change_note,
        )
        return NodeFuseResponse(workflow=result)
    except Exception as exc:  # noqa: BLE001 — translate all domain errors to HTTP
        raise _http_error(exc)


@router.post("/node/{node_id}/eliminate", response_model=NodeEliminateResponse)
async def eliminate_node(
    node_id: str, request: NodeEliminateRequest
) -> NodeEliminateResponse:
    """Remove a node and bypass its edges."""
    _require_enabled()
    if not is_workflow_node_substitution_enabled():
        raise HTTPException(
            status_code=503,
            detail="Workflow node substitution is disabled",
        )
    try:
        result = _service.eliminate_node(
            workflow_id=request.workflow_id,
            node_id=node_id,
            actor=request.actor,
            change_note=request.change_note,
        )
        return NodeEliminateResponse(workflow=result)
    except Exception as exc:  # noqa: BLE001 — translate all domain errors to HTTP
        raise _http_error(exc)


# ---------------------------------------------------------------------------
# Safe promotion (gated by safe promotion flag)
# ---------------------------------------------------------------------------


@router.post(
    "/workflow/{workflow_id}/submit-for-review",
    response_model=WorkflowTransitionResponse,
)
async def submit_for_review(
    workflow_id: str, request: WorkflowTransitionRequest
) -> WorkflowTransitionResponse:
    """Transition DRAFT -> IN_REVIEW."""
    _require_enabled()
    if not is_workflow_safe_promotion_enabled():
        raise HTTPException(
            status_code=503,
            detail="Workflow safe promotion is disabled",
        )
    try:
        result = _service.submit_for_review(
            workflow_id=workflow_id,
            actor=request.actor,
            reason=request.reason,
        )
        return WorkflowTransitionResponse(workflow=result)
    except Exception as exc:  # noqa: BLE001 — translate all domain errors to HTTP
        raise _http_error(exc)


@router.post(
    "/workflow/{workflow_id}/approve", response_model=WorkflowTransitionResponse
)
async def approve(
    workflow_id: str, request: WorkflowTransitionRequest
) -> WorkflowTransitionResponse:
    """Transition IN_REVIEW -> APPROVED."""
    _require_enabled()
    if not is_workflow_safe_promotion_enabled():
        raise HTTPException(
            status_code=503,
            detail="Workflow safe promotion is disabled",
        )
    try:
        result = _service.approve(
            workflow_id=workflow_id,
            actor=request.actor,
            reason=request.reason,
        )
        return WorkflowTransitionResponse(workflow=result)
    except Exception as exc:  # noqa: BLE001 — translate all domain errors to HTTP
        raise _http_error(exc)


@router.post(
    "/workflow/{workflow_id}/reject", response_model=WorkflowTransitionResponse
)
async def reject(
    workflow_id: str, request: WorkflowTransitionRequest
) -> WorkflowTransitionResponse:
    """Transition IN_REVIEW -> REJECTED."""
    _require_enabled()
    if not is_workflow_safe_promotion_enabled():
        raise HTTPException(
            status_code=503,
            detail="Workflow safe promotion is disabled",
        )
    try:
        result = _service.reject(
            workflow_id=workflow_id,
            actor=request.actor,
            reason=request.reason,
        )
        return WorkflowTransitionResponse(workflow=result)
    except Exception as exc:  # noqa: BLE001 — translate all domain errors to HTTP
        raise _http_error(exc)


@router.post(
    "/workflow/{workflow_id}/publish", response_model=WorkflowTransitionResponse
)
async def publish(
    workflow_id: str, request: WorkflowTransitionRequest
) -> WorkflowTransitionResponse:
    """Transition APPROVED -> PUBLISHED."""
    _require_enabled()
    if not is_workflow_safe_promotion_enabled():
        raise HTTPException(
            status_code=503,
            detail="Workflow safe promotion is disabled",
        )
    try:
        result = _service.publish(
            workflow_id=workflow_id,
            actor=request.actor,
            reason=request.reason,
        )
        return WorkflowTransitionResponse(workflow=result)
    except Exception as exc:  # noqa: BLE001 — translate all domain errors to HTTP
        raise _http_error(exc)


@router.post(
    "/workflow/{workflow_id}/unpublish", response_model=WorkflowTransitionResponse
)
async def unpublish(
    workflow_id: str, request: WorkflowTransitionRequest
) -> WorkflowTransitionResponse:
    """Transition PUBLISHED -> DRAFT."""
    _require_enabled()
    if not is_workflow_safe_promotion_enabled():
        raise HTTPException(
            status_code=503,
            detail="Workflow safe promotion is disabled",
        )
    try:
        result = _service.unpublish(
            workflow_id=workflow_id,
            actor=request.actor,
            reason=request.reason,
        )
        return WorkflowTransitionResponse(workflow=result)
    except Exception as exc:  # noqa: BLE001 — translate all domain errors to HTTP
        raise _http_error(exc)


# ---------------------------------------------------------------------------
# Pareto optimization (gated by Pareto flag)
# ---------------------------------------------------------------------------


@router.post("/pareto/optimize", response_model=ParetoOptimizeResponse)
async def pareto_optimize(request: ParetoOptimizeRequest) -> ParetoOptimizeResponse:
    """Compute the Pareto-optimal front over candidate node configurations."""
    _require_enabled()
    if not is_workflow_pareto_optimization_enabled():
        raise HTTPException(
            status_code=503,
            detail="Workflow Pareto optimization is disabled",
        )
    try:
        result = _service.compute_pareto_front(
            workflow_id=request.workflow_id,
            objectives=request.objectives,
            actor=request.actor,
            max_candidates=request.max_candidates,
        )
        return ParetoOptimizeResponse(front=result)
    except Exception as exc:  # noqa: BLE001 — translate all domain errors to HTTP
        raise _http_error(exc)


@router.get("/pareto/{workflow_id}/front", response_model=ParetoOptimizeResponse)
async def pareto_front(workflow_id: str) -> ParetoOptimizeResponse:
    """Return the most recent Pareto front for a workflow."""
    _require_enabled()
    if not is_workflow_pareto_optimization_enabled():
        raise HTTPException(
            status_code=503,
            detail="Workflow Pareto optimization is disabled",
        )
    try:
        result = _service.get_pareto_front(workflow_id=workflow_id)
        if result is None:
            raise WorkflowNotFoundError(
                f"No Pareto front found for workflow {workflow_id}",
                workflow_id=workflow_id,
            )
        return ParetoOptimizeResponse(front=result)
    except Exception as exc:  # noqa: BLE001 — translate all domain errors to HTTP
        raise _http_error(exc)


__all__ = ["router"]
