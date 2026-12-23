"""Hierarchical Planning — REST API routes.

Mounted at /api/v1/planning. All logic delegates to
common_lib.modules.hierarchical_planning (thin-router convention, rule 07).
Feature-gated by hierarchical_planning.enabled (OFF by default, rule 13).
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from common_lib.modules.hierarchical_planning.exceptions import (
    HierarchicalPlanningDependencyError,
    HierarchicalPlanningError,
    HierarchicalPlanningExecutionError,
    HierarchicalPlanningFeatureDisabledError,
    HierarchicalPlanningNotFoundError,
    HierarchicalPlanningValidationError,
)
from common_lib.modules.hierarchical_planning.feature_flags import (
    HIERARCHICAL_PLANNING_DECOMPOSITION,
    HIERARCHICAL_PLANNING_ENABLED,
    HIERARCHICAL_PLANNING_EXECUTION,
    HIERARCHICAL_PLANNING_REPLANNING,
    _flag_enabled,
    master_enabled,
)
from common_lib.modules.hierarchical_planning.service import HierarchicalPlanningService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/planning", tags=["hierarchical_planning"])


def _service() -> HierarchicalPlanningService:
    return HierarchicalPlanningService()


def _require_enabled(operation: str) -> None:
    """Fail-closed master flag check (rule 13)."""
    if not master_enabled():
        raise HierarchicalPlanningFeatureDisabledError(
            HIERARCHICAL_PLANNING_ENABLED,
            details={"operation": operation},
        )


def _require_subflag(flag_name: str, operation: str) -> None:
    """Require master flag + sub-flag (rule 13)."""
    _require_enabled(operation)
    if not _flag_enabled(flag_name):
        raise HierarchicalPlanningFeatureDisabledError(
            flag_name, details={"operation": operation}
        )


# ── Request schemas ───────────────────────────────────────────────


class DecomposeRequest(BaseModel):
    objective_id: str = Field(..., description="Root objective to decompose.")
    subtasks: List[Dict[str, Any]] = Field(
        default_factory=list, description="Subtask entries."
    )


class ExecuteDAGRequest(BaseModel):
    objective_id: str = Field(..., description="Root objective to execute.")


class ReplanRequest(BaseModel):
    objective_id: str = Field(..., description="Root objective to re-plan.")
    trigger_reason: str = Field(
        default="conditions_changed", description="Why re-plan."
    )
    new_constraints: Optional[Dict[str, Any]] = Field(
        default=None, description="New constraints."
    )


# ── Exception translation ─────────────────────────────────────────


def _translate_error(exc: Exception) -> HTTPException:
    """Map typed module exceptions to HTTP status codes (rule 10)."""
    if isinstance(exc, HierarchicalPlanningFeatureDisabledError):
        return HTTPException(status_code=503, detail=exc.message)
    if isinstance(exc, HierarchicalPlanningNotFoundError):
        return HTTPException(status_code=404, detail=exc.message)
    if isinstance(exc, HierarchicalPlanningValidationError):
        return HTTPException(status_code=400, detail=exc.message)
    if isinstance(exc, HierarchicalPlanningDependencyError):
        return HTTPException(status_code=409, detail=exc.message)
    if isinstance(exc, HierarchicalPlanningExecutionError):
        return HTTPException(status_code=500, detail=exc.message)
    if isinstance(exc, HierarchicalPlanningError):
        return HTTPException(status_code=500, detail=exc.message)
    return HTTPException(status_code=500, detail=str(exc))


# ── Endpoints ─────────────────────────────────────────────────────


@router.post("/plan/decompose", tags=["Hierarchical Planning"])
def decompose_objective(req: DecomposeRequest) -> Dict[str, Any]:
    """Decompose an objective into a subtask tree.

    Gated by ``hierarchical_planning.decomposition`` (sub-flag; master must be on).
    """
    _require_subflag(HIERARCHICAL_PLANNING_DECOMPOSITION, "decompose_objective")
    try:
        return _service().decompose_objective(
            objective_id=req.objective_id,
            subtasks=req.subtasks,
        )
    except HierarchicalPlanningError as exc:
        raise _translate_error(exc) from exc


@router.get("/plan/{objective_id}", tags=["Hierarchical Planning"])
def get_objective(objective_id: str) -> Dict[str, Any]:
    """Return one objective by id.

    Raises 404 when the objective does not exist.
    """
    _require_enabled("get_objective")
    try:
        return _service().get_objective(objective_id=objective_id)
    except HierarchicalPlanningError as exc:
        raise _translate_error(exc) from exc


@router.put("/plan/{objective_id}", tags=["Hierarchical Planning"])
def update_objective(objective_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Partially update one objective.

    Raises 404 when the objective does not exist.
    """
    _require_enabled("update_objective")
    try:
        return _service().update_objective(objective_id=objective_id, payload=payload)
    except HierarchicalPlanningError as exc:
        raise _translate_error(exc) from exc


@router.delete("/plan/{objective_id}", tags=["Hierarchical Planning"])
def delete_objective(objective_id: str) -> Dict[str, Any]:
    """Delete one objective and its related tasks, edges, executions, replans.

    Raises 404 when the objective does not exist.
    """
    _require_enabled("delete_objective")
    try:
        return _service().delete_objective(objective_id=objective_id)
    except HierarchicalPlanningError as exc:
        raise _translate_error(exc) from exc


@router.get("/plans", tags=["Hierarchical Planning"])
def list_objectives(
    status: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
) -> Dict[str, Any]:
    """List objectives, optionally filtered by status."""
    _require_enabled("list_objectives")
    try:
        return _service().list_objectives(status=status, limit=limit, offset=offset)
    except HierarchicalPlanningError as exc:
        raise _translate_error(exc) from exc


@router.post("/dag/execute", tags=["Hierarchical Planning"])
def execute_dag(req: ExecuteDAGRequest) -> Dict[str, Any]:
    """Execute the objective's task DAG in dependency order.

    Gated by ``hierarchical_planning.execution`` (sub-flag; master must be on).
    """
    _require_subflag(HIERARCHICAL_PLANNING_EXECUTION, "execute_dag")
    try:
        return _service().execute_dag(objective_id=req.objective_id)
    except HierarchicalPlanningError as exc:
        raise _translate_error(exc) from exc


@router.post("/plan/replan", tags=["Hierarchical Planning"])
def replan_objective(req: ReplanRequest) -> Dict[str, Any]:
    """Re-plan an objective mid-execution.

    Gated by ``hierarchical_planning.replanning`` (sub-flag; master must be on).
    """
    _require_subflag(HIERARCHICAL_PLANNING_REPLANNING, "replan")
    try:
        return _service().replan(
            objective_id=req.objective_id,
            trigger_reason=req.trigger_reason,
            new_constraints=req.new_constraints,
        )
    except HierarchicalPlanningError as exc:
        raise _translate_error(exc) from exc
