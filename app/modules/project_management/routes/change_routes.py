"""Project Management — Change management routes.

Thin transport layer only (rule 07): handlers delegate to the
RequirementsOrchestratorService W4 methods and translate exceptions to HTTP
(rule 10).
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from common_lib.modules.project_management.requirements.exceptions import (
    RequirementsChangeError,
    RequirementsError,
    RequirementsNotFoundError,
)
from common_lib.modules.project_management.requirements.service import (
    RequirementsOrchestratorService,
)
from common_lib.modules.project_management.requirements.schemas import (
    AnalyzeChangeImpactResult,
    BulkApplyChangesResult,
    ChangeApprovalCreate,
    ChangeApprovalRead,
    ChangeImpactCreate,
    ChangeImpactRead,
    ChangeRequestCreate,
    ChangeRequestRead,
    ProposeChangesResult,
    ReviewAndApproveChangesResult,
    SubmitChangeRequestResult,
)

router = APIRouter()

_service = RequirementsOrchestratorService()


def _translate(exc: Exception) -> HTTPException:
    if isinstance(exc, RequirementsNotFoundError):
        return HTTPException(status_code=404, detail=exc.message)
    if isinstance(exc, RequirementsChangeError):
        return HTTPException(status_code=409, detail=exc.message)
    if isinstance(exc, RequirementsError):
        return HTTPException(status_code=500, detail=exc.message)
    return HTTPException(status_code=500, detail=str(exc))


class SubmitChangeRequest(BaseModel):
    project_id: str | None = None
    doc_id: str | None = None
    change_description: str
    reason: str | None = None


class AnalyzeChangeImpact(BaseModel):
    project_id: str | None = None
    change_request_id: str


class ProposeChanges(BaseModel):
    project_id: str | None = None
    change_request_id: str
    impact_id: str


class ReviewDecision(BaseModel):
    item_id: str
    item_type: str
    decision: str  # approved | rejected | modified
    reviewer: str | None = None
    comment: str | None = None


class ReviewAndApproveChanges(BaseModel):
    project_id: str | None = None
    change_request_id: str
    decisions: list[ReviewDecision]


@router.post(
    "/change/requests",
    response_model=SubmitChangeRequestResult,
    tags=["Project Management — Change Management"],
)
def submit_change_request(payload: SubmitChangeRequest) -> SubmitChangeRequestResult:
    try:
        result = _service.submit_change_request(
            project_id=payload.project_id,
            doc_id=payload.doc_id,
            change_description=payload.change_description,
            reason=payload.reason,
        )
        return SubmitChangeRequestResult.model_validate(result.model_dump())
    except RequirementsError as exc:
        raise _translate(exc)


@router.post(
    "/change/analyze-impact",
    response_model=AnalyzeChangeImpactResult,
    tags=["Project Management — Change Management"],
)
def analyze_change_impact(payload: AnalyzeChangeImpact) -> AnalyzeChangeImpactResult:
    try:
        result = _service.analyze_change_impact(
            project_id=payload.project_id, change_request_id=payload.change_request_id
        )
        return AnalyzeChangeImpactResult.model_validate(result.model_dump())
    except RequirementsError as exc:
        raise _translate(exc)


@router.post(
    "/change/propose",
    response_model=ProposeChangesResult,
    tags=["Project Management — Change Management"],
)
def propose_changes(payload: ProposeChanges) -> ProposeChangesResult:
    try:
        result = _service.propose_changes(
            project_id=payload.project_id,
            change_request_id=payload.change_request_id,
            impact_id=payload.impact_id,
        )
        return ProposeChangesResult.model_validate(result.model_dump())
    except RequirementsError as exc:
        raise _translate(exc)


@router.post(
    "/change/review-approve",
    response_model=ReviewAndApproveChangesResult,
    tags=["Project Management — Change Management"],
)
def review_and_approve_changes(
    payload: ReviewAndApproveChanges,
) -> ReviewAndApproveChangesResult:
    try:
        decisions = [d.model_dump() for d in payload.decisions]
        result = _service.review_and_approve_changes(
            project_id=payload.project_id,
            change_request_id=payload.change_request_id,
            decisions=decisions,
        )
        return ReviewAndApproveChangesResult.model_validate(result.model_dump())
    except RequirementsError as exc:
        raise _translate(exc)


@router.post(
    "/change/bulk-apply",
    response_model=BulkApplyChangesResult,
    tags=["Project Management — Change Management"],
)
def bulk_apply_changes(
    change_request_id: str, project_id: str | None = Query(default=None)
) -> BulkApplyChangesResult:
    try:
        result = _service.bulk_apply_changes(
            project_id=project_id, change_request_id=change_request_id
        )
        return BulkApplyChangesResult.model_validate(result.model_dump())
    except RequirementsError as exc:
        raise _translate(exc)


__all__ = ["router"]
