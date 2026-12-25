"""Risk Based Verification — REST API routes.

Mounted at /api/v1/verification. All logic delegates to
common_lib.modules.risk_based_verification (thin-router convention, rule 07).
Feature-gated by risk_based_verification.enabled (OFF by default, rule 13).
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from common_lib.modules.risk_based_verification.errors import (
    InvalidRiskFactorError,
    RiskAssessmentError,
    RiskBasedVerificationError,
    VerificationBudgetExceededError,
    VerificationPlanError,
)
from common_lib.modules.risk_based_verification.feature_flags import (
    is_risk_based_verification_enabled,
)
from common_lib.modules.risk_based_verification.schemas import (
    VerificationDimensionRead,
    VerificationEconomicsRead,
    VerificationMechanismRead,
    VerificationSummary,
)
from common_lib.modules.risk_based_verification.service import (
    RiskBasedVerificationService,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/verification", tags=["risk_based_verification"])


def _service() -> RiskBasedVerificationService:
    return RiskBasedVerificationService()


def _require_enabled(operation: str) -> None:
    """Fail-closed master flag check (rule 13). OFF by default."""
    if not is_risk_based_verification_enabled():
        raise RiskBasedVerificationError(
            "risk_based_verification.enabled is off",
            details={"operation": operation, "flag": "risk_based_verification.enabled"},
        )


def _translate_error(exc: Exception) -> HTTPException:
    """Map typed module exceptions to HTTP status codes (rule 10)."""
    if isinstance(exc, InvalidRiskFactorError):
        return HTTPException(status_code=400, detail=exc.message)
    if isinstance(exc, VerificationBudgetExceededError):
        return HTTPException(status_code=409, detail=exc.message)
    if isinstance(exc, VerificationPlanError):
        return HTTPException(status_code=409, detail=exc.message)
    if isinstance(exc, RiskAssessmentError):
        return HTTPException(status_code=500, detail=exc.message)
    if isinstance(exc, RiskBasedVerificationError):
        # Feature-disabled ("enabled is off") surfaces here; 503 is more apt.
        if "enabled is off" in str(exc):
            return HTTPException(status_code=503, detail=exc.message)
        return HTTPException(status_code=500, detail=exc.message)
    return HTTPException(status_code=500, detail=str(exc))


# ── Request bodies ──────────────────────────────────────────────────


class DimensionRecordRequest(BaseModel):
    task_id: str = Field(..., description="Task id the dimension covers.")
    dimension: str = Field(..., description="Verification dimension (§12.1).")
    status: str = Field(
        default="pending", description="passed | failed | pending | skipped."
    )
    score: Optional[float] = Field(default=None, description="Confidence score in 0-1.")
    notes: str = Field(default="", description="Human-readable notes.")
    evidence_refs: List[str] = Field(
        default_factory=list, description="Linked evidence ids."
    )
    verifier: str = Field(default="", description="Who/what verified this dimension.")
    tenant_id: str = Field(default="default", description="Caller-context tenant id.")


class MechanismApplyRequest(BaseModel):
    task_id: str = Field(..., description="Task id the mechanism covers.")
    mechanism: str = Field(..., description="Verification mechanism (§12.2).")
    result: str = Field(
        default="pending", description="passed | failed | pending | skipped."
    )
    details: str = Field(default="", description="Free-form result details.")
    duration_ms: int = Field(default=0, ge=0, description="Duration in milliseconds.")
    tenant_id: str = Field(default="default", description="Caller-context tenant id.")


class EconomicsRecordRequest(BaseModel):
    task_id: str = Field(..., description="Task id the economics covers.")
    defects_found: int = Field(default=0, ge=0, description="Defects found.")
    false_acceptance: int = Field(
        default=0, ge=0, description="False acceptances (defects missed)."
    )
    false_rejection: int = Field(
        default=0, ge=0, description="False rejections (valid work rejected)."
    )
    verification_cost: float = Field(
        default=0.0, ge=0.0, description="Estimated verification cost."
    )
    verification_latency_ms: int = Field(
        default=0, ge=0, description="Verification latency in ms."
    )
    reviewer_agreement: Optional[float] = Field(
        default=None, description="Reviewer agreement in 0-1."
    )
    defect_escape_rate: Optional[float] = Field(
        default=None, description="Defect escape rate in 0-1."
    )
    evidence_coverage: float = Field(
        default=0.0, ge=0.0, le=1.0, description="Evidence coverage in 0-1."
    )
    risk_reduction: Optional[float] = Field(
        default=None, description="Estimated risk reduction in 0-1."
    )
    tenant_id: str = Field(default="default", description="Caller-context tenant id.")


class SummaryRequest(BaseModel):
    task_id: str = Field(..., description="Task id to summarise.")
    tenant_id: str = Field(default="default", description="Caller-context tenant id.")
    assessment_id: Optional[str] = Field(
        default=None, description="Optional RiskAssessment row id (§12.3)."
    )


# ── §12.1 Verification dimensions ───────────────────────────────────


@router.post("/dimensions/record", tags=["risk_based_verification"])
def record_dimension(req: DimensionRecordRequest) -> Dict[str, Any]:
    """Persist one §12.1 verification dimension result for a task.

    Delegates to ``RiskBasedVerificationService.record_dimension_verification``.
    """
    _require_enabled("record_dimension_verification")
    try:
        return _service().record_dimension_verification(
            task_id=req.task_id,
            dimension=req.dimension,
            status=req.status,
            score=req.score,
            notes=req.notes,
            evidence_refs=req.evidence_refs,
            verifier=req.verifier,
            tenant_id=req.tenant_id,
        )
    except RiskBasedVerificationError as exc:
        raise _translate_error(exc) from exc


@router.get("/dimensions/{dimension_id}", tags=["risk_based_verification"])
def get_dimension(dimension_id: str) -> Dict[str, Any]:
    """Return one dimension record by id.

    Not yet backed by a service getter (the service lists dimensions by
    ``task_id`` only, via ``GET /dimensions``). Once a getter exists on the
    service, this handler can delegate to it.
    """
    raise HTTPException(
        status_code=501,
        detail=(
            "GET /dimensions/{dimension_id} is not yet backed by a service "
            "getter; use GET /dimensions?task_id=<task_id> to list dimensions"
        ),
    )


@router.get("/dimensions", tags=["risk_based_verification"])
def list_dimensions(
    task_id: str = Query(..., description="Task id to list dimensions for."),
    tenant_id: str = Query(default="default", description="Caller-context tenant id."),
    limit: int = Query(default=50, ge=1, le=200, description="Max rows to return."),
    offset: int = Query(default=0, ge=0, description="Rows to skip."),
) -> List[Dict[str, Any]]:
    """List §12.1 dimension results for a task, newest first.

    Delegates to ``RiskBasedVerificationService.list_dimension_verifications``.
    """
    _require_enabled("list_dimension_verifications")
    try:
        return _service().list_dimension_verifications(
            task_id=task_id, tenant_id=tenant_id, limit=limit, offset=offset
        )
    except RiskBasedVerificationError as exc:
        raise _translate_error(exc) from exc


# ── §12.2 Verification mechanisms ───────────────────────────────────


@router.post("/mechanisms/apply", tags=["risk_based_verification"])
def apply_mechanism(req: MechanismApplyRequest) -> Dict[str, Any]:
    """Persist one §12.2 verification mechanism application for a task.

    Delegates to ``RiskBasedVerificationService.apply_verification_mechanism``.
    """
    _require_enabled("apply_verification_mechanism")
    try:
        return _service().apply_verification_mechanism(
            task_id=req.task_id,
            mechanism=req.mechanism,
            result=req.result,
            details=req.details,
            duration_ms=req.duration_ms,
            tenant_id=req.tenant_id,
        )
    except RiskBasedVerificationError as exc:
        raise _translate_error(exc) from exc


@router.get("/mechanisms/{mechanism_id}", tags=["risk_based_verification"])
def get_mechanism(mechanism_id: str) -> Dict[str, Any]:
    """Return one mechanism record by id.

    Not yet backed by a service getter (the service lists mechanisms by
    ``task_id`` only, via ``GET /mechanisms``).
    """
    raise HTTPException(
        status_code=501,
        detail=(
            "GET /mechanisms/{mechanism_id} is not yet backed by a service "
            "getter; use GET /mechanisms?task_id=<task_id> to list mechanisms"
        ),
    )


@router.get("/mechanisms", tags=["risk_based_verification"])
def list_mechanisms(
    task_id: str = Query(..., description="Task id to list mechanisms for."),
    tenant_id: str = Query(default="default", description="Caller-context tenant id."),
    limit: int = Query(default=50, ge=1, le=200, description="Max rows to return."),
    offset: int = Query(default=0, ge=0, description="Rows to skip."),
) -> List[Dict[str, Any]]:
    """List §12.2 mechanism applications for a task, newest first.

    Delegates to ``RiskBasedVerificationService.list_verification_mechanisms``.
    """
    _require_enabled("list_verification_mechanisms")
    try:
        return _service().list_verification_mechanisms(
            task_id=task_id, tenant_id=tenant_id, limit=limit, offset=offset
        )
    except RiskBasedVerificationError as exc:
        raise _translate_error(exc) from exc


# ── §12.4 Verification economics ────────────────────────────────────


@router.post("/economics/record", tags=["risk_based_verification"])
def record_economics(req: EconomicsRecordRequest) -> Dict[str, Any]:
    """Persist one §12.4 verification economics measurement for a task.

    Delegates to ``RiskBasedVerificationService.record_verification_economics``.
    """
    _require_enabled("record_verification_economics")
    try:
        return _service().record_verification_economics(
            task_id=req.task_id,
            defects_found=req.defects_found,
            false_acceptance=req.false_acceptance,
            false_rejection=req.false_rejection,
            verification_cost=req.verification_cost,
            verification_latency_ms=req.verification_latency_ms,
            reviewer_agreement=req.reviewer_agreement,
            defect_escape_rate=req.defect_escape_rate,
            evidence_coverage=req.evidence_coverage,
            risk_reduction=req.risk_reduction,
            tenant_id=req.tenant_id,
        )
    except RiskBasedVerificationError as exc:
        raise _translate_error(exc) from exc


@router.get("/economics/{economics_id}", tags=["risk_based_verification"])
def get_economics(economics_id: str) -> Dict[str, Any]:
    """Return one economics record by id.

    Not yet backed by a service getter (the service lists economics by
    ``task_id`` only, via ``GET /economics``).
    """
    raise HTTPException(
        status_code=501,
        detail=(
            "GET /economics/{economics_id} is not yet backed by a service "
            "getter; use GET /economics?task_id=<task_id> to list economics"
        ),
    )


@router.get("/economics", tags=["risk_based_verification"])
def list_economics(
    task_id: str = Query(..., description="Task id to list economics for."),
    tenant_id: str = Query(default="default", description="Caller-context tenant id."),
    limit: int = Query(default=50, ge=1, le=200, description="Max rows to return."),
    offset: int = Query(default=0, ge=0, description="Rows to skip."),
) -> List[Dict[str, Any]]:
    """List §12.4 economics measurements for a task, newest first.

    Delegates to ``RiskBasedVerificationService.list_verification_economics``.
    """
    _require_enabled("list_verification_economics")
    try:
        return _service().list_verification_economics(
            task_id=task_id, tenant_id=tenant_id, limit=limit, offset=offset
        )
    except RiskBasedVerificationError as exc:
        raise _translate_error(exc) from exc


# ── Verification summary (aggregated §12 read) ──────────────────────


@router.post("/summary", tags=["risk_based_verification"])
def post_summary(req: SummaryRequest) -> Dict[str, Any]:
    """Return the aggregated §12 verification picture for one task.

    Delegates to ``RiskBasedVerificationService.get_verification_summary``.
    """
    _require_enabled("get_verification_summary")
    try:
        return _service().get_verification_summary(
            task_id=req.task_id,
            tenant_id=req.tenant_id,
            assessment_id=req.assessment_id,
        )
    except RiskBasedVerificationError as exc:
        raise _translate_error(exc) from exc


@router.get("/summary/{task_id}", tags=["risk_based_verification"])
def get_summary(
    task_id: str,
    tenant_id: str = Query(default="default", description="Caller-context tenant id."),
    assessment_id: Optional[str] = Query(
        default=None, description="Optional RiskAssessment row id (§12.3)."
    ),
) -> Dict[str, Any]:
    """Return the aggregated §12 verification picture for one task.

    Delegates to ``RiskBasedVerificationService.get_verification_summary``.
    """
    _require_enabled("get_verification_summary")
    try:
        return _service().get_verification_summary(
            task_id=task_id,
            tenant_id=tenant_id,
            assessment_id=assessment_id,
        )
    except RiskBasedVerificationError as exc:
        raise _translate_error(exc) from exc
