"""Project Management — Risk & issue register routes.

Thin transport layer only (rule 07): handlers delegate to the
RequirementsOrchestratorService W6 methods and translate exceptions to HTTP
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
    AssessRiskResult,
    CreateIssueResult,
    EscalateIssueResult,
    IdentifyRiskResult,
    IssueTrackerCreate,
    IssueTrackerRead,
    ReviewRisksIssuesResult,
    RiskRegisterCreate,
    RiskRegisterRead,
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


class IdentifyRisk(BaseModel):
    project_id: str | None = None
    source_trace: str | None = None
    description: str
    probability: str = "medium"
    impact: str = "medium"


class AssessRisk(BaseModel):
    project_id: str | None = None
    risk_id: str


class CreateIssue(BaseModel):
    project_id: str | None = None
    risk_id: str | None = None
    description: str
    severity: str = "medium"
    linked_task_id: str | None = None


class EscalateIssue(BaseModel):
    project_id: str | None = None
    issue_id: str
    escalation_level: int
    reason: str | None = None


@router.post(
    "/risk/identify",
    response_model=IdentifyRiskResult,
    tags=["Project Management — Risk & Issue Register"],
)
def identify_risk(payload: IdentifyRisk) -> IdentifyRiskResult:
    try:
        result = _service.identify_risk(
            project_id=payload.project_id,
            source_trace=payload.source_trace,
            description=payload.description,
            probability=payload.probability,
            impact=payload.impact,
        )
        return IdentifyRiskResult.model_validate(result.model_dump())
    except RequirementsError as exc:
        raise _translate(exc)


@router.post(
    "/risk/assess",
    response_model=AssessRiskResult,
    tags=["Project Management — Risk & Issue Register"],
)
def assess_risk(payload: AssessRisk) -> AssessRiskResult:
    try:
        result = _service.assess_risk(
            project_id=payload.project_id, risk_id=payload.risk_id
        )
        return AssessRiskResult.model_validate(result.model_dump())
    except RequirementsError as exc:
        raise _translate(exc)


@router.post(
    "/issue/create",
    response_model=CreateIssueResult,
    tags=["Project Management — Risk & Issue Register"],
)
def create_issue(payload: CreateIssue) -> CreateIssueResult:
    try:
        result = _service.create_issue(
            project_id=payload.project_id,
            risk_id=payload.risk_id,
            description=payload.description,
            severity=payload.severity,
            linked_task_id=payload.linked_task_id,
        )
        return CreateIssueResult.model_validate(result.model_dump())
    except RequirementsError as exc:
        raise _translate(exc)


@router.post(
    "/risk/review",
    response_model=ReviewRisksIssuesResult,
    tags=["Project Management — Risk & Issue Register"],
)
def review_risks_and_issues(
    project_id: str | None = Query(default=None),
    agent_id: str | None = Query(default=None),
) -> ReviewRisksIssuesResult:
    try:
        result = _service.review_risks_and_issues(
            project_id=project_id, agent_id=agent_id
        )
        return ReviewRisksIssuesResult.model_validate(result.model_dump())
    except RequirementsError as exc:
        raise _translate(exc)


@router.post(
    "/issue/escalate",
    response_model=EscalateIssueResult,
    tags=["Project Management — Risk & Issue Register"],
)
def escalate_issue(payload: EscalateIssue) -> EscalateIssueResult:
    try:
        result = _service.escalate_issue(
            project_id=payload.project_id,
            issue_id=payload.issue_id,
            escalation_level=payload.escalation_level,
            reason=payload.reason,
        )
        return EscalateIssueResult.model_validate(result.model_dump())
    except RequirementsError as exc:
        raise _translate(exc)


__all__ = ["router"]
