"""Assumption Register API Router — Thin Transport Layer.

Mounted at ``/api/v1/assumption-register`` (the prefix is supplied by the
router registry in ``Backend/app/core/routers.py``; this file deliberately
carries no prefix of its own so the registry prefix is not doubled).

Endpoints:
    POST /assumptions/create                 create a new assumption
    GET  /assumptions/{assumption_id}        get one assumption by id
    GET  /assumptions                        list assumptions for a tenant
    POST /assumptions/{assumption_id}/propagate   §13.2 propagate an assumption change
    POST /assumptions/{assumption_id}/resolve     mark an assumption as resolved (validated)

Every handler is gated by the master flag ``assumption_register.enabled``
(fail-closed, OFF by default) and delegates to ``AssumptionRegisterService``.
Service-layer exceptions are translated to HTTP responses at the boundary
(rule 07 / rule 10).
"""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Path, Query, status
from pydantic import BaseModel, Field

from common_lib.modules.assumption_register.exceptions import (
    AssumptionRegisterError,
    InvalidArgumentError,
    ValidationError,
)
from common_lib.modules.assumption_register.feature_flags import (
    ASSUMPTION_REGISTER_ENABLED,
    is_enabled,
)
from common_lib.modules.assumption_register.service import AssumptionRegisterService

router = APIRouter(prefix="", tags=["assumption_register"])

_MASTER_FLAG = "assumption_register.enabled"


def _require_master_enabled() -> None:
    """Fail-closed gate on the master flag.

    Raises HTTP 403 when ``assumption_register.enabled`` is OFF or unknown.
    Checked at the entry point of every handler (rule 13).
    """
    if not is_enabled(_MASTER_FLAG):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "assumption_register is disabled: master flag "
                "assumption_register.enabled is OFF."
            ),
        )


def _service() -> AssumptionRegisterService:
    return AssumptionRegisterService()


# ── Schemas ───────────────────────────────────────────────────────────────────


class AssumptionCreateRequest(BaseModel):
    statement: str = Field(..., min_length=1, description="The assumption statement.")
    origin: str = Field(default="", description="Origin of the assumption.")
    confidence: str = Field(default="medium", description="high | medium | low")
    evidence: str = Field(default="", description="Supporting evidence.")
    validation_status: str = Field(
        default="pending",
        description="pending | validated | invalidated | partially_validated",
    )
    impact_if_false: str = Field(
        default="", description="Impact if the assumption is false."
    )
    dependent_tasks: Optional[list[str]] = Field(
        default=None, description="Dependent task ids."
    )
    dependent_decisions: Optional[list[str]] = Field(
        default=None, description="Dependent decision ids."
    )
    expiry_condition: str = Field(
        default="", description="Revalidation condition / expiry rule."
    )
    expires_at: Optional[str] = Field(
        default=None, description="Optional expiry timestamp (ISO 8601)."
    )
    tenant_id: str = Field(default="default", description="Tenant id.")


class AssumptionRead(BaseModel):
    id: str
    tenant_id: str
    statement: str
    origin: str
    confidence: str
    evidence: str
    validation_status: str
    impact_if_false: str
    dependent_tasks: list[str]
    dependent_decisions: list[str]
    expiry_condition: str
    expires_at: Optional[str] = None
    created_at: str
    updated_at: str


class AssumptionListResponse(BaseModel):
    assumptions: list[AssumptionRead]
    total: int


class AssumptionPropagateRequest(BaseModel):
    tenant_id: str = Field(default="default", description="Tenant id.")
    new_validation_status: Optional[str] = Field(
        default=None, description="New validation status."
    )
    new_confidence: Optional[str] = Field(
        default=None, description="New confidence level."
    )
    new_evidence: Optional[str] = Field(
        default=None, description="New supporting evidence."
    )


class AssumptionPropagateResponse(BaseModel):
    assumption_id: str
    tenant_id: str
    changed_fields: list[str]
    previous_validation_status: str
    new_validation_status: str
    previous_confidence: str
    new_confidence: str
    dependent_tasks: list[str]
    dependent_decisions: list[str]
    dependent_count: int
    reassessment_required: bool
    stale_context_invalidated: bool
    material_change: bool
    replan_triggered: bool
    recommendations: list[str]


class AssumptionResolveRequest(BaseModel):
    tenant_id: str = Field(default="default", description="Tenant id.")


class AssumptionResolveResponse(BaseModel):
    assumption_id: str
    validator: str
    validation_result: str
    notes: str
    validated_at: str


# ── Handlers ──────────────────────────────────────────────────────────────────


@router.post(
    "/assumptions/create",
    response_model=AssumptionRead,
    status_code=status.HTTP_200_OK,
)
def create_assumption(payload: AssumptionCreateRequest) -> AssumptionRead:
    """Create a new assumption register entry."""
    _require_master_enabled()
    try:
        svc = _service()
        result = svc.create_assumption(
            statement=payload.statement,
            origin=payload.origin,
            confidence=payload.confidence,
            evidence=payload.evidence,
            validation_status=payload.validation_status,
            impact_if_false=payload.impact_if_false,
            dependent_tasks=payload.dependent_tasks,
            dependent_decisions=payload.dependent_decisions,
            expiry_condition=payload.expiry_condition,
            expires_at=payload.expires_at,
            tenant_id=payload.tenant_id,
        )
        if isinstance(result, dict) and "error" in result:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail=result["error"]
            )
        return AssumptionRead.model_validate(result)
    except InvalidArgumentError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    except ValidationError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except AssumptionRegisterError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)
        )


@router.get("/assumptions/{assumption_id}", response_model=AssumptionRead)
def get_assumption(
    assumption_id: str = Path(
        ..., description="Assumption id (ar_…) returned by create."
    ),
    tenant_id: str = Query(default="default", description="Tenant id."),
) -> AssumptionRead:
    """Get one assumption by id."""
    _require_master_enabled()
    try:
        svc = _service()
        result = svc.get_assumption(assumption_id=assumption_id, tenant_id=tenant_id)
        if result is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Assumption not found"
            )
        return AssumptionRead.model_validate(result)
    except InvalidArgumentError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    except AssumptionRegisterError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)
        )


@router.get("/assumptions", response_model=AssumptionListResponse)
def list_assumptions(
    tenant_id: str = Query(default="default", description="Tenant id."),
    validation_status: Optional[str] = Query(
        default=None, description="Filter by validation status."
    ),
    confidence: Optional[str] = Query(
        default=None, description="Filter by confidence."
    ),
    limit: int = Query(default=50, ge=1, le=200, description="Max items to return."),
    offset: int = Query(default=0, ge=0, description="Pagination offset."),
) -> AssumptionListResponse:
    """List assumptions for a tenant, newest first."""
    _require_master_enabled()
    try:
        svc = _service()
        items = svc.list_assumptions(
            tenant_id=tenant_id,
            validation_status=validation_status,
            confidence=confidence,
            limit=limit,
            offset=offset,
        )
        return AssumptionListResponse(
            assumptions=[AssumptionRead.model_validate(item) for item in items],
            total=len(items),
        )
    except AssumptionRegisterError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)
        )


@router.post(
    "/assumptions/{assumption_id}/propagate",
    response_model=AssumptionPropagateResponse,
)
def propagate_assumption_change(
    assumption_id: str = Path(..., description="Assumption id (ar_…) to update."),
    payload: AssumptionPropagateRequest = ...,
) -> AssumptionPropagateResponse:
    """Propagate an assumption change to its dependents (§13.2)."""
    _require_master_enabled()
    try:
        svc = _service()
        result = svc.propagate_assumption_change(
            assumption_id=assumption_id,
            tenant_id=payload.tenant_id,
            new_validation_status=payload.new_validation_status,
            new_confidence=payload.new_confidence,
            new_evidence=payload.new_evidence,
        )
        if result is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Assumption not found"
            )
        return AssumptionPropagateResponse.model_validate(result)
    except InvalidArgumentError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    except AssumptionRegisterError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)
        )


@router.post(
    "/assumptions/{assumption_id}/resolve",
    response_model=AssumptionResolveResponse,
)
def resolve_assumption(
    assumption_id: str = Path(..., description="Assumption id (ar_…) to resolve."),
    payload: AssumptionResolveRequest = ...,
) -> AssumptionResolveResponse:
    """Mark an assumption as resolved (validated)."""
    _require_master_enabled()
    try:
        svc = _service()
        result = svc.record_validation(
            assumption_id=assumption_id,
            validator="api",
            validation_result="passed",
            notes="Resolved via assumption-register API",
            tenant_id=payload.tenant_id,
        )
        if result is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Assumption not found"
            )
        return AssumptionResolveResponse.model_validate(result)
    except InvalidArgumentError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    except ValidationError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except AssumptionRegisterError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)
        )
