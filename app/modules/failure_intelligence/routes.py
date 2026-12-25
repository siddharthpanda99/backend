"""Failure Intelligence API routes — thin transport layer.

Rule 16: route handlers parse input, call ONE service method, shape output.
No business logic, no direct DB queries.
Rule 04: absolute imports only.
Rule 13 / G9: every handler is gated by the master flag failure_intelligence.enabled
(fail-closed, OFF by default) checked at the entry point.
Rule 10: typed domain errors are translated to HTTP at this boundary.
Rule 11: structured start/completed/failed logging on every handler.
"""

from __future__ import annotations

import logging
from typing import Any, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from common_lib.modules.failure_intelligence.exceptions import (
    AutonomyGuardrailError,
    AutonomyTaskNotFoundError,
    CompensationActionError,
    CompensationActionNotFoundError,
    CompensationExecutionError,
    FeatureDisabledError,
    FailureClassificationError,
    FailureIntelligenceError,
    FailureRecordNotFoundError,
)
from common_lib.modules.failure_intelligence.feature_flags import (
    is_failure_intelligence_enabled,
)
from common_lib.modules.failure_intelligence.service import (
    FailureIntelligenceService,
    get_failure_intelligence_service,
)

logger = logging.getLogger(__name__)

# The router carries no prefix of its own: the mount prefix
# (/api/v1/failure-intelligence) is supplied by ROUTER_DEFINITIONS + api_prefix.
# Setting both would double the /api/v1/ segment.
router = APIRouter(tags=["failure_intelligence"])

_service: FailureIntelligenceService = get_failure_intelligence_service()


# ---------------------------------------------------------------------------
# Feature flag gate (rule 13 / G9): fail-closed, OFF by default.
# ---------------------------------------------------------------------------


def _require_enabled() -> None:
    """Reject every request when the master flag is off (fail-closed).

    Checked at the entry point, before any service work, per rule 13.
    The service methods re-check internally (defense in depth).
    """
    if not is_failure_intelligence_enabled():
        raise HTTPException(
            status_code=503,
            detail={
                "code": "feature_disabled",
                "message": "Failure Intelligence is disabled by feature flag failure_intelligence.enabled",
                "details": {"flag_name": "failure_intelligence.enabled"},
            },
        )


# ---------------------------------------------------------------------------
# Error translation (rule 10): typed domain errors -> HTTP at the boundary.
# ---------------------------------------------------------------------------


def _http_error(exc: Exception) -> HTTPException:
    """Map a failure_intelligence domain error to an HTTPException."""
    if isinstance(exc, FailureRecordNotFoundError):
        status, code = 404, "not_found"
    elif isinstance(exc, FailureClassificationError):
        status, code = 400, "invalid_request"
    elif isinstance(exc, CompensationActionNotFoundError):
        status, code = 404, "not_found"
    elif isinstance(exc, CompensationExecutionError):
        status, code = 500, "compensation_execution_error"
    elif isinstance(exc, AutonomyTaskNotFoundError):
        status, code = 404, "not_found"
    elif isinstance(exc, AutonomyGuardrailError):
        status, code = 403, "guardrail_violation"
    elif isinstance(exc, FeatureDisabledError):
        status, code = 503, "feature_disabled"
    elif isinstance(exc, FailureIntelligenceError):
        status, code = 500, "failure_intelligence_error"
    else:
        status, code = 500, "internal_error"
    return HTTPException(
        status_code=status,
        detail={
            "code": code,
            "message": str(exc),
            "details": getattr(exc, "details", {}) or {},
        },
    )


# ---------------------------------------------------------------------------
# Request models
# ---------------------------------------------------------------------------


class FailureRecordCreateRequest(BaseModel):
    task_id: str = Field(..., min_length=1)
    error_class: str = Field(..., min_length=1)
    error_message: str = Field(..., min_length=1)
    trace_id: Optional[str] = None
    session_id: Optional[str] = None
    failure_type: str = Field(default="unknown", max_length=64)
    severity: str = Field(default="medium", max_length=32)
    recoverability: str = Field(default="retryable", max_length=32)
    context: dict[str, Any] = Field(default_factory=dict)
    stack_trace_ref: Optional[str] = None
    tenant_id: str = Field(default="default", max_length=128)


class FailureResolveRequest(BaseModel):
    resolution: str = Field(..., min_length=1)
    resolved_by: Optional[str] = None


class CompensationPlanRequest(BaseModel):
    failure_record_id: str = Field(..., min_length=1)
    compensation_type: str = Field(default="retry", max_length=32)


class AutonomyCreateRequest(BaseModel):
    task_definition: dict[str, Any] = Field(default_factory=dict)
    tenant_id: str = Field(default="default", max_length=128)


# ---------------------------------------------------------------------------
# Handlers — each: gate flag -> call service -> shape response -> translate errors.
# ---------------------------------------------------------------------------


@router.post("/failure/record", summary="Record a classified failure")
def record_failure(payload: FailureRecordCreateRequest) -> dict[str, Any]:
    _require_enabled()
    logger.info(
        "failure_intelligence.failure.record.started",
        extra={
            "service": "failure_intelligence",
            "event": "failure.record.started",
            "task_id": payload.task_id,
        },
    )
    try:
        result = _service.record_failure(
            task_id=payload.task_id,
            error_class=payload.error_class,
            error_message=payload.error_message,
            trace_id=payload.trace_id,
            session_id=payload.session_id,
            failure_type=payload.failure_type,
            severity=payload.severity,
            recoverability=payload.recoverability,
            context=payload.context,
            stack_trace_ref=payload.stack_trace_ref,
            tenant_id=payload.tenant_id,
        )
        logger.info(
            "failure_intelligence.failure.record.completed",
            extra={
                "service": "failure_intelligence",
                "event": "failure.record.completed",
                "failure_id": result.get("id"),
                "status": "success",
            },
        )
        return result
    except Exception as exc:  # noqa: BLE001 — translate at the boundary
        logger.error(
            "failure_intelligence.failure.record.failed",
            extra={
                "service": "failure_intelligence",
                "event": "failure.record.failed",
                "error_class": exc.__class__.__name__,
                "error_message": str(exc),
                "status": "failure",
            },
        )
        raise _http_error(exc) from exc


@router.post("/failure/{failure_id}/classify", summary="Re-classify a recorded failure")
def classify_failure(failure_id: str) -> dict[str, Any]:
    _require_enabled()
    logger.info(
        "failure_intelligence.failure.classify.started",
        extra={
            "service": "failure_intelligence",
            "event": "failure.classify.started",
            "failure_id": failure_id,
        },
    )
    try:
        result = _service.classify_failure(failure_id)
        logger.info(
            "failure_intelligence.failure.classify.completed",
            extra={
                "service": "failure_intelligence",
                "event": "failure.classify.completed",
                "failure_id": failure_id,
                "status": "success",
            },
        )
        return result
    except Exception as exc:  # noqa: BLE001
        logger.error(
            "failure_intelligence.failure.classify.failed",
            extra={
                "service": "failure_intelligence",
                "event": "failure.classify.failed",
                "failure_id": failure_id,
                "error_class": exc.__class__.__name__,
                "error_message": str(exc),
                "status": "failure",
            },
        )
        raise _http_error(exc) from exc


@router.get("/failure/{failure_id}", summary="Get a failure record by id")
def get_failure_record(failure_id: str) -> dict[str, Any]:
    _require_enabled()
    try:
        result = _service.get_failure_record(failure_id)
        if result is None:
            raise HTTPException(
                status_code=404,
                detail={
                    "code": "not_found",
                    "message": f"Failure record {failure_id} not found",
                },
            )
        return result
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise _http_error(exc) from exc


@router.get("/failures", summary="List failure records")
def list_failure_records(
    task_id: Optional[str] = None,
    failure_type: Optional[str] = None,
    severity: Optional[str] = None,
    recoverability: Optional[str] = None,
    tenant_id: Optional[str] = None,
    page: int = 1,
    page_size: int = 50,
) -> dict[str, Any]:
    _require_enabled()
    try:
        return _service.list_failure_records(
            task_id=task_id,
            failure_type=failure_type,
            severity=severity,
            recoverability=recoverability,
            tenant_id=tenant_id,
            page=page,
            page_size=page_size,
        )
    except Exception as exc:  # noqa: BLE001
        raise _http_error(exc) from exc


@router.post("/failure/{failure_id}/resolve", summary="Mark a failure as resolved")
def resolve_failure(failure_id: str, payload: FailureResolveRequest) -> dict[str, Any]:
    _require_enabled()
    try:
        result = _service.resolve_failure(
            failure_id=failure_id,
            resolution=payload.resolution,
            resolved_by=payload.resolved_by,
        )
        if result is None:
            raise HTTPException(
                status_code=404,
                detail={
                    "code": "not_found",
                    "message": f"Failure record {failure_id} not found",
                },
            )
        return result
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise _http_error(exc) from exc


@router.post("/compensation/plan", summary="Plan a compensation action")
def plan_compensation(payload: CompensationPlanRequest) -> dict[str, Any]:
    _require_enabled()
    try:
        return _service.plan_compensation(
            failure_record_id=payload.failure_record_id,
            compensation_type=payload.compensation_type,
        )
    except Exception as exc:  # noqa: BLE001
        raise _http_error(exc) from exc


@router.post(
    "/compensation/{compensation_id}/execute", summary="Execute a planned compensation"
)
def execute_compensation(compensation_id: str) -> dict[str, Any]:
    _require_enabled()
    try:
        return _service.execute_compensation(compensation_id)
    except Exception as exc:  # noqa: BLE001
        raise _http_error(exc) from exc


@router.get(
    "/compensation/{compensation_id}", summary="Get a compensation action by id"
)
def get_compensation_action(compensation_id: str) -> dict[str, Any]:
    _require_enabled()
    try:
        result = _service.get_compensation_action(compensation_id)
        if result is None:
            raise HTTPException(
                status_code=404,
                detail={
                    "code": "not_found",
                    "message": f"Compensation action {compensation_id} not found",
                },
            )
        return result
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise _http_error(exc) from exc


@router.post("/autonomy/create", summary="Create a long-horizon autonomous task")
def create_autonomous_task(payload: AutonomyCreateRequest) -> dict[str, Any]:
    _require_enabled()
    try:
        return _service.create_autonomous_task(
            task_definition=payload.task_definition,
            tenant_id=payload.tenant_id,
        )
    except Exception as exc:  # noqa: BLE001
        raise _http_error(exc) from exc


@router.post(
    "/autonomy/{task_id}/execute-step", summary="Execute the next autonomous step"
)
def execute_autonomous_step(task_id: str) -> dict[str, Any]:
    _require_enabled()
    try:
        return _service.execute_autonomous_step(task_id)
    except Exception as exc:  # noqa: BLE001
        raise _http_error(exc) from exc


@router.get("/autonomy/{task_id}/state", summary="Get autonomous task state")
def get_autonomy_state(task_id: str) -> dict[str, Any]:
    _require_enabled()
    try:
        result = _service.get_autonomy_state(task_id)
        if result is None:
            raise HTTPException(
                status_code=404,
                detail={
                    "code": "not_found",
                    "message": f"Autonomy task {task_id} not found",
                },
            )
        return result
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise _http_error(exc) from exc


@router.post("/autonomy/{task_id}/pause", summary="Pause an autonomous task")
def pause_autonomous_task(task_id: str) -> dict[str, Any]:
    _require_enabled()
    try:
        result = _service.pause_autonomous_task(task_id)
        if result is None:
            raise HTTPException(
                status_code=404,
                detail={
                    "code": "not_found",
                    "message": f"Autonomy task {task_id} not found",
                },
            )
        return result
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise _http_error(exc) from exc


@router.post("/autonomy/{task_id}/resume", summary="Resume an autonomous task")
def resume_autonomous_task(task_id: str) -> dict[str, Any]:
    _require_enabled()
    try:
        result = _service.resume_autonomous_task(task_id)
        if result is None:
            raise HTTPException(
                status_code=404,
                detail={
                    "code": "not_found",
                    "message": f"Autonomy task {task_id} not found",
                },
            )
        return result
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise _http_error(exc) from exc


@router.post("/autonomy/{task_id}/cancel", summary="Cancel an autonomous task")
def cancel_autonomous_task(task_id: str) -> dict[str, Any]:
    _require_enabled()
    try:
        result = _service.cancel_autonomous_task(task_id)
        if result is None:
            raise HTTPException(
                status_code=404,
                detail={
                    "code": "not_found",
                    "message": f"Autonomy task {task_id} not found",
                },
            )
        return result
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise _http_error(exc) from exc
