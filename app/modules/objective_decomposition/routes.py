"""Objective Decomposition — REST API routes.

Mounted at ``/api/v1/objective-decomposition``. All logic delegates to
``common_lib.modules.objective_decomposition`` (thin-router convention,
rule 07). Feature-flag gated by ``objective_decomposition.enabled`` (OFF by
default, fail-closed, rule 13).
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from common_lib.modules.objective_decomposition.service import (
    ObjectiveDecompositionService,
)
from common_lib.modules.objective_decomposition.feature_flags import (
    ENABLED_FLAG,
    is_enabled,
)
from common_lib.modules.objective_decomposition.exceptions import (
    FeatureDisabledError,
    ObjectiveDecompositionNotFoundError,
    ObjectiveDecompositionValidationError,
    ObjectiveDecompositionError,
)
from common_lib.modules.objective_decomposition.schemas import (
    ObjectiveDecompositionRead,
    DecompositionTreeRead,
    ObjectiveDecompositionList,
)

logger = logging.getLogger(__name__)

router = APIRouter()

FLAG_NAME = ENABLED_FLAG  # "objective_decomposition.enabled"


def _require_enabled() -> None:
    """Fail-closed feature-flag check at the route entry point (rule 13)."""
    if not is_enabled(FLAG_NAME):
        logger.info(
            "objective_decomposition.route.disabled",
            extra={"flag": FLAG_NAME, "status": "disabled"},
        )
        raise FeatureDisabledError(FLAG_NAME)


def _service() -> ObjectiveDecompositionService:
    return ObjectiveDecompositionService()


def _translate_exc(exc: Exception) -> HTTPException:
    """Translate module exceptions to HTTP errors (rule 10 boundary)."""
    if isinstance(exc, FeatureDisabledError):
        return HTTPException(status_code=503, detail=exc.message)
    if isinstance(exc, ObjectiveDecompositionNotFoundError):
        return HTTPException(status_code=404, detail=exc.message)
    if isinstance(exc, ObjectiveDecompositionValidationError):
        return HTTPException(status_code=400, detail=exc.message)
    if isinstance(exc, ObjectiveDecompositionError):
        return HTTPException(status_code=400, detail=exc.message)
    return HTTPException(status_code=500, detail=str(exc))


# ── Request / response schemas ────────────────────────────────────────────


class DecomposeRequest(BaseModel):
    objective_id: str = Field(..., min_length=1, max_length=256)
    parent_objective_id: Optional[str] = Field(default=None, max_length=256)
    description: str = Field(default="", max_length=4000)


class TaskCreateRequest(BaseModel):
    objective_id: str = Field(..., min_length=1, max_length=256)
    parent_objective_id: Optional[str] = Field(default=None, max_length=256)
    description: str = Field(default="", max_length=4000)


class UpdateDecompositionRequest(BaseModel):
    status: Optional[str] = Field(default=None, max_length=32)
    description: Optional[str] = Field(default=None, max_length=4000)
    completed_at: Optional[str] = Field(default=None, max_length=64)


class DecompositionActionResponse(BaseModel):
    decomposition_id: str
    ok: bool = True


# ── Objective routes ─────────────────────────────────────────────────────


@router.post("/objective/analyze", response_model=ObjectiveDecompositionRead)
def objective_analyze(payload: DecomposeRequest) -> Any:
    """Analyze an objective: create a root decomposition record."""
    _require_enabled()
    try:
        return _service().create_decomposition(
            objective_id=payload.objective_id,
            parent_objective_id=payload.parent_objective_id,
            description=payload.description,
        )
    except Exception as exc:  # noqa: BLE001 — translate at the boundary
        raise _translate_exc(exc) from exc


@router.get("/objective/{objective_id}", response_model=DecompositionTreeRead)
def objective_get(objective_id: str) -> Any:
    """Return the full decomposition tree for an objective."""
    _require_enabled()
    try:
        return _service().get_decomposition_tree(objective_id=objective_id)
    except Exception as exc:
        raise _translate_exc(exc) from exc


@router.put("/objective/{objective_id}", response_model=DecompositionActionResponse)
def objective_update(objective_id: str, payload: UpdateDecompositionRequest) -> Any:
    """Update an objective decomposition record."""
    _require_enabled()
    try:
        return _service().update_decomposition(
            decomposition_id=objective_id,
            status=payload.status,
            description=payload.description,
            completed_at=payload.completed_at,
        )
    except Exception as exc:
        raise _translate_exc(exc) from exc


@router.delete("/objective/{objective_id}", response_model=DecompositionActionResponse)
def objective_delete(objective_id: str) -> Any:
    """Delete an objective decomposition record."""
    _require_enabled()
    try:
        return _service().delete_decomposition(decomposition_id=objective_id)
    except Exception as exc:
        raise _translate_exc(exc) from exc


@router.get("/objectives", response_model=ObjectiveDecompositionList)
def objectives_list(
    objective_id: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> Any:
    """List decomposition records, optionally filtered by objective id."""
    _require_enabled()
    try:
        return _service().list_decompositions(
            objective_id=objective_id, limit=limit, offset=offset
        )
    except Exception as exc:
        raise _translate_exc(exc) from exc


# ── Task routes ──────────────────────────────────────────────────────────


@router.post("/task/create", response_model=ObjectiveDecompositionRead)
def task_create(payload: TaskCreateRequest) -> Any:
    """Create a task (decomposition record)."""
    _require_enabled()
    try:
        return _service().create_decomposition(
            objective_id=payload.objective_id,
            parent_objective_id=payload.parent_objective_id,
            description=payload.description,
        )
    except Exception as exc:
        raise _translate_exc(exc) from exc


@router.get("/task/{task_id}", response_model=DecompositionTreeRead)
def task_get(task_id: str) -> Any:
    """Return the decomposition tree for a task/objective."""
    _require_enabled()
    try:
        return _service().get_decomposition_tree(objective_id=task_id)
    except Exception as exc:
        raise _translate_exc(exc) from exc


@router.put("/task/{task_id}", response_model=DecompositionActionResponse)
def task_update(task_id: str, payload: UpdateDecompositionRequest) -> Any:
    """Update a task decomposition record."""
    _require_enabled()
    try:
        return _service().update_decomposition(
            decomposition_id=task_id,
            status=payload.status,
            description=payload.description,
            completed_at=payload.completed_at,
        )
    except Exception as exc:
        raise _translate_exc(exc) from exc


@router.delete("/task/{task_id}", response_model=DecompositionActionResponse)
def task_delete(task_id: str) -> Any:
    """Delete a task decomposition record."""
    _require_enabled()
    try:
        return _service().delete_decomposition(decomposition_id=task_id)
    except Exception as exc:
        raise _translate_exc(exc) from exc


@router.get("/tasks", response_model=ObjectiveDecompositionList)
def tasks_list(
    objective_id: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> Any:
    """List task decompositions."""
    _require_enabled()
    try:
        return _service().list_decompositions(
            objective_id=objective_id, limit=limit, offset=offset
        )
    except Exception as exc:
        raise _translate_exc(exc) from exc


# ── Decomposition / DAG routes ───────────────────────────────────────────


@router.post("/decompose", response_model=ObjectiveDecompositionRead)
def decompose(payload: DecomposeRequest) -> Any:
    """Decompose an objective into subtasks (create a decomposition record)."""
    _require_enabled()
    try:
        return _service().create_decomposition(
            objective_id=payload.objective_id,
            parent_objective_id=payload.parent_objective_id,
            description=payload.description,
        )
    except Exception as exc:
        raise _translate_exc(exc) from exc


@router.get("/decomposition/{objective_id}", response_model=DecompositionTreeRead)
def decomposition_get(objective_id: str) -> Any:
    """Return the decomposition tree for an objective."""
    _require_enabled()
    try:
        return _service().get_decomposition_tree(objective_id=objective_id)
    except Exception as exc:
        raise _translate_exc(exc) from exc


@router.get("/dag/execution-status")
def dag_execution_status() -> Dict[str, Any]:
    """Return DAG execution status (read-only summary)."""
    _require_enabled()
    try:
        summary = _service().list_decompositions(limit=1, offset=0)
        return {
            "status": "ok",
            "flag": FLAG_NAME,
            "objective_decomposition": summary,
        }
    except Exception as exc:
        raise _translate_exc(exc) from exc


__all__ = ["router"]
