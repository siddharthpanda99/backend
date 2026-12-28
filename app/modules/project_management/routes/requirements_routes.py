"""Project Management — Requirements orchestrator routes.

Thin transport layer only (rule 07): every handler parses input, calls
exactly one common_lib service method, and translates typed exceptions to
HTTP (rule 10). All business logic lives in
``common_lib.modules.project_management.requirements``.

Every endpoint takes ``project_id`` (query or body) and scopes operations
to that project (rule: project-scoped requirements).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from common_lib.modules.project_management.requirements.exceptions import (
    RequirementsAnalysisError,
    RequirementsChangeError,
    RequirementsError,
    RequirementsIngestError,
    RequirementsNotFoundError,
)
from common_lib.modules.project_management.requirements.service import (
    RequirementsOrchestratorService,
)
from common_lib.modules.project_management.requirements.schemas import (
    AlternativesIssuesResult,
    BreakdownToTicketsResult,
    BulkApplyChangesResult,
    BulkCreateTicketsResult,
    BulkEditTicketsResult,
    ChangeApprovalCreate,
    ChangeApprovalRead,
    ChangeImpactCreate,
    ChangeImpactRead,
    ChangeRequestCreate,
    ChangeRequestRead,
    ClassifyTicketResult,
    ClarificationCompleteResult,
    CompileAlternativesProsConsResult,
    CompileClassificationBreakdownResult,
    CompileEffortTimelineResult,
    CompileExecutiveSummaryResult,
    CompileGotchasCorrectionsResult,
    CompileRequirementsInventoryResult,
    CompileRisksSpikesResult,
    CreateIssueResult,
    DeviationCreate,
    DeviationRead,
    DeviationResult,
    EpicBreakdownCreate,
    EpicBreakdownRead,
    EpicBreakdownResult,
    EstimateEffortResult,
    EscalateIssueResult,
    FinalReportCreate,
    FinalReportRead,
    FinalizeResult,
    GenerateFinalReportResult,
    IdentifyRiskResult,
    IngestResult,
    IssueTrackerCreate,
    IssueTrackerRead,
    QuestionnaireCreate,
    QuestionnaireRead,
    QuestionnaireResult,
    QuestionnaireSubmit,
    RecordStandupResult,
    ReviewAndApproveChangesResult,
    ReviewRisksIssuesResult,
    ReviewSprintResult,
    RetrospectiveCreate,
    RetrospectiveRead,
    RetrospectiveSprintResult,
    RequirementsDocCreate,
    RequirementsDocRead,
    RequirementItemRead,
    RequirementsPackageCreate,
    RequirementsPackageRead,
    ReportTemplateCreate,
    ReportTemplateRead,
    RiskRegisterCreate,
    RiskRegisterRead,
    SpikeBreakdownCreate,
    SpikeBreakdownRead,
    SpikeBreakdownResult,
    StandupCreate,
    StandupRead,
    StartSprintResult,
    StoryBreakdownCreate,
    StoryBreakdownRead,
    StoryBreakdownResult,
    SubmitChangeRequestResult,
    TaskBreakdownCreate,
    TaskBreakdownRead,
    TaskBreakdownResult,
    UpdateBurndownResult,
    VettingResult,
)

router = APIRouter()

_service = RequirementsOrchestratorService()


def _translate(exc: Exception) -> HTTPException:
    if isinstance(exc, RequirementsNotFoundError):
        return HTTPException(status_code=404, detail=exc.message)
    if isinstance(exc, RequirementsIngestError):
        return HTTPException(status_code=422, detail=exc.message)
    if isinstance(exc, RequirementsAnalysisError):
        return HTTPException(status_code=422, detail=exc.message)
    if isinstance(exc, RequirementsChangeError):
        return HTTPException(status_code=409, detail=exc.message)
    if isinstance(exc, RequirementsError):
        return HTTPException(status_code=500, detail=exc.message)
    return HTTPException(status_code=500, detail=str(exc))


# ---------------------------------------------------------------------------
# Thin API-specific request schemas (mirror the Pydantic contracts, rule 15)
# ---------------------------------------------------------------------------
class IngestRequest(BaseModel):
    project_id: str | None = None
    user_id: str | None = None
    filename: str = "requirements.pdf"
    file_path: str = ""


class QuestionnaireCreateRequest(BaseModel):
    project_id: str | None = None
    doc_id: str
    topic: str


class QuestionnaireSubmitRequest(BaseModel):
    answers: list[dict[str, Any]]


class DeviationCreateRequest(BaseModel):
    project_id: str | None = None
    doc_id: str
    deviation_type: str
    title: str
    description: str | None = None
    reason: str | None = None
    impact: str | None = None
    requirement_id: str | None = None


class BreakdownRequest(BaseModel):
    project_id: str | None = None
    package_id: str
    epic_count: int = 3
    features_per_epic: int = 2


class ClassifyRequest(BaseModel):
    project_id: str | None = None
    ticket_id: str
    content: str


class EffortRequest(BaseModel):
    project_id: str | None = None
    ticket_id: str


class BulkCreateRequest(BaseModel):
    project_id: str | None = None
    package_id: str
    ticket_specs: list[dict[str, Any]]


class BulkEditRequest(BaseModel):
    project_id: str | None = None
    package_id: str
    edits: list[dict[str, Any]]


class ChangeRequestCreateRequest(BaseModel):
    project_id: str | None = None
    doc_id: str | None = None
    change_description: str
    reason: str | None = None


class ChangeImpactCreateRequest(BaseModel):
    project_id: str | None = None
    change_id: str
    item_type: str
    item_id: str
    item_title: str | None = None
    diff_summary: str | None = None
    effort_delta_hours: float | None = None
    impact_level: str = "low"


class ChangeApprovalCreateRequest(BaseModel):
    project_id: str | None = None
    change_id: str
    item_id: str
    item_type: str
    decision: str
    reviewer: str | None = None
    comment: str | None = None


class SprintExecutionCreateRequest(BaseModel):
    project_id: str | None = None
    sprint_id: str | None = None
    sprint_name: str
    sprint_goal: str | None = None
    epic_ids: list[str] = []
    story_ids: list[str] = []
    task_ids: list[str] = []
    planned_points: int = 0


class StandupCreateRequest(BaseModel):
    project_id: str | None = None
    sprint_id: str
    standup_date: str
    user_id: str | None = None
    yesterday: str | None = None
    today: str | None = None
    blockers: str | None = None
    linked_task_id: str | None = None


class BurndownSnapshotCreateRequest(BaseModel):
    project_id: str | None = None
    sprint_id: str
    snapshot_date: str
    planned_points: int = 0
    completed_points: int = 0


class RetrospectiveCreateRequest(BaseModel):
    project_id: str | None = None
    sprint_id: str
    what_went_well: str | None = None
    what_could_improve: str | None = None
    action_items: list[dict[str, Any]] = []
    lessons_learned: str | None = None


class RiskRegisterCreateRequest(BaseModel):
    project_id: str | None = None
    source_trace: str | None = None
    description: str
    probability: str = "medium"
    impact: str = "medium"
    owner: str | None = None
    mitigation_plan: str | None = None


class IssueTrackerCreateRequest(BaseModel):
    project_id: str | None = None
    risk_id: str | None = None
    description: str
    severity: str = "medium"
    linked_task_id: str | None = None


class FinalReportCreateRequest(BaseModel):
    project_id: str | None = None
    package_id: str
    branding: dict[str, Any] | None = None


# ==================================================================
# Workflow 1 — Requirements Clarification
# ---------------------------------------------------------------------------
@router.post(
    "/requirements/ingest",
    response_model=IngestResult,
    tags=["Project Management — Requirements"],
)
def ingest_requirements_doc(payload: IngestRequest) -> IngestResult:
    try:
        return _service.ingest_requirements_doc(
            project_id=payload.project_id,
            user_id=payload.user_id,
            filename=payload.filename,
            file_path=payload.file_path,
        )
    except RequirementsError as exc:
        raise _translate(exc)


@router.post(
    "/requirements/questionnaire",
    response_model=QuestionnaireRead,
    tags=["Project Management — Requirements"],
)
def generate_questionnaire(payload: QuestionnaireCreateRequest) -> QuestionnaireRead:
    try:
        result = _service.generate_questionnaire(
            project_id=payload.project_id,
            doc_id=payload.doc_id,
            topic=payload.topic,
        )
        return QuestionnaireRead.model_validate(result.model_dump())
    except RequirementsError as exc:
        raise _translate(exc)


@router.post(
    "/requirements/questionnaire/{questionnaire_id}/answers",
    response_model=QuestionnaireRead,
    tags=["Project Management — Requirements"],
)
def submit_answers(
    questionnaire_id: str, payload: QuestionnaireSubmitRequest
) -> QuestionnaireRead:
    try:
        result = _service.submit_answers(
            project_id=None,
            doc_id="",
            questionnaire_id=questionnaire_id,
            answers=payload.answers,
        )
        return QuestionnaireRead.model_validate(result.model_dump())
    except RequirementsError as exc:
        raise _translate(exc)


@router.get(
    "/requirements/{doc_id}/clarification/complete",
    tags=["Project Management — Requirements"],
)
def check_clarification_complete(
    doc_id: str, project_id: str | None = Query(default=None)
) -> dict[str, Any]:
    try:
        result = _service.check_clarification_complete(
            project_id=project_id, doc_id=doc_id
        )
        return result.model_dump()
    except RequirementsError as exc:
        raise _translate(exc)


@router.get("/requirements/{doc_id}/vet", tags=["Project Management — Requirements"])
def vet_against_doc(
    doc_id: str, project_id: str | None = Query(default=None)
) -> dict[str, Any]:
    try:
        result = _service.vet_against_doc(project_id=project_id, doc_id=doc_id)
        return result.model_dump()
    except RequirementsError as exc:
        raise _translate(exc)


@router.post(
    "/requirements/{doc_id}/alternatives-issues",
    tags=["Project Management — Requirements"],
)
def collect_alternatives_issues(
    doc_id: str,
    requirement_id: str,
    project_id: str | None = Query(default=None),
) -> dict[str, Any]:
    try:
        result = _service.collect_alternatives_issues(
            project_id=project_id, doc_id=doc_id, requirement_id=requirement_id
        )
        return result.model_dump()
    except RequirementsError as exc:
        raise _translate(exc)


@router.post(
    "/requirements/{doc_id}/deviations", tags=["Project Management — Requirements"]
)
def register_deviation(doc_id: str, payload: DeviationCreateRequest) -> dict[str, Any]:
    try:
        result = _service.register_deviations(
            project_id=payload.project_id,
            doc_id=doc_id,
            deviation_type=payload.deviation_type,
            title=payload.title,
            description=payload.description,
            reason=payload.reason,
            impact=payload.impact,
            requirement_id=payload.requirement_id,
        )
        return result.model_dump()
    except RequirementsError as exc:
        raise _translate(exc)


@router.post(
    "/requirements/{doc_id}/finalize",
    response_model=RequirementsPackageRead,
    tags=["Project Management — Requirements"],
)
def finalize_requirements(
    doc_id: str, project_id: str | None = Query(default=None)
) -> RequirementsPackageRead:
    try:
        result = _service.finalize_requirements(project_id=project_id, doc_id=doc_id)
        return RequirementsPackageRead.model_validate(result.model_dump())
    except RequirementsError as exc:
        raise _translate(exc)


# ==================================================================
# Workflow 2 — Composable Ticket Breakdown
# ---------------------------------------------------------------------------
@router.post(
    "/requirements/breakdown/epics", tags=["Project Management — Ticket Breakdown"]
)
def break_down_epics(payload: BreakdownRequest) -> dict[str, Any]:
    try:
        result = _service.break_down_epics(
            project_id=payload.project_id,
            package_id=payload.package_id,
            epic_count=payload.epic_count,
        )
        return result.model_dump()
    except RequirementsError as exc:
        raise _translate(exc)


@router.post(
    "/requirements/breakdown/stories", tags=["Project Management — Ticket Breakdown"]
)
def break_down_stories(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        result = _service.break_down_stories(
            project_id=payload.get("project_id"),
            epic_id=payload["epic_id"],
            features_per_epic=payload.get("features_per_epic", 2),
        )
        return result.model_dump()
    except RequirementsError as exc:
        raise _translate(exc)


@router.post(
    "/requirements/breakdown/tasks", tags=["Project Management — Ticket Breakdown"]
)
def break_down_tasks(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        result = _service.break_down_tasks(
            project_id=payload.get("project_id"),
            story_id=payload["story_id"],
        )
        return result.model_dump()
    except RequirementsError as exc:
        raise _translate(exc)


@router.post(
    "/requirements/breakdown/spikes", tags=["Project Management — Ticket Breakdown"]
)
def identify_spikes(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        result = _service.identify_spikes(
            project_id=payload.get("project_id"),
            epic_id=payload.get("epic_id"),
            story_id=payload.get("story_id"),
        )
        return result.model_dump()
    except RequirementsError as exc:
        raise _translate(exc)


@router.post(
    "/requirements/breakdown/to-tickets", tags=["Project Management — Ticket Breakdown"]
)
def break_down_requirements_to_tickets(payload: BreakdownRequest) -> dict[str, Any]:
    try:
        result = _service.break_down_requirements_to_tickets(
            project_id=payload.project_id,
            package_id=payload.package_id,
            epic_count=payload.epic_count,
            features_per_epic=payload.features_per_epic,
        )
        return result.model_dump()
    except RequirementsError as exc:
        raise _translate(exc)


@router.post("/requirements/classify", tags=["Project Management — Ticket Breakdown"])
def classify_ticket(payload: ClassifyRequest) -> dict[str, Any]:
    try:
        result = _service.classify_ticket(
            project_id=payload.project_id,
            ticket_id=payload.ticket_id,
            content=payload.content,
        )
        return result.model_dump()
    except RequirementsError as exc:
        raise _translate(exc)


@router.post(
    "/requirements/estimate-effort", tags=["Project Management — Ticket Breakdown"]
)
def estimate_effort(payload: EffortRequest) -> dict[str, Any]:
    try:
        result = _service.estimate_effort(
            project_id=payload.project_id, ticket_id=payload.ticket_id
        )
        return result.model_dump()
    except RequirementsError as exc:
        raise _translate(exc)


@router.post(
    "/requirements/bulk-create", tags=["Project Management — Ticket Breakdown"]
)
def bulk_create_tickets(payload: BulkCreateRequest) -> dict[str, Any]:
    try:
        result = _service.bulk_create_tickets(
            project_id=payload.project_id,
            package_id=payload.package_id,
            ticket_specs=payload.ticket_specs,
        )
        return result.model_dump()
    except RequirementsError as exc:
        raise _translate(exc)


@router.post("/requirements/bulk-edit", tags=["Project Management — Ticket Breakdown"])
def bulk_edit_tickets(payload: BulkEditRequest) -> dict[str, Any]:
    try:
        result = _service.bulk_edit_tickets(
            project_id=payload.project_id,
            package_id=payload.package_id,
            edits=payload.edits,
        )
        return result.model_dump()
    except RequirementsError as exc:
        raise _translate(exc)


# ==================================================================
# Workflow 3 — Final Report Generation
# ---------------------------------------------------------------------------
@router.post(
    "/requirements/report/executive-summary", tags=["Project Management — Report"]
)
def compile_executive_summary(
    package_id: str, project_id: str | None = Query(default=None)
) -> dict[str, Any]:
    try:
        result = _service.compile_executive_summary(
            project_id=project_id, package_id=package_id
        )
        return result.model_dump()
    except RequirementsError as exc:
        raise _translate(exc)


@router.post(
    "/requirements/report/requirements-inventory", tags=["Project Management — Report"]
)
def compile_requirements_inventory(
    package_id: str, project_id: str | None = Query(default=None)
) -> dict[str, Any]:
    try:
        result = _service.compile_requirements_inventory(
            project_id=project_id, package_id=package_id
        )
        return result.model_dump()
    except RequirementsError as exc:
        raise _translate(exc)


@router.post(
    "/requirements/report/gotchas-corrections", tags=["Project Management — Report"]
)
def compile_gotchas_corrections(
    package_id: str, project_id: str | None = Query(default=None)
) -> dict[str, Any]:
    try:
        result = _service.compile_gotchas_corrections(
            project_id=project_id, package_id=package_id
        )
        return result.model_dump()
    except RequirementsError as exc:
        raise _translate(exc)


@router.post(
    "/requirements/report/alternatives-pros-cons", tags=["Project Management — Report"]
)
def compile_alternatives_pros_cons(
    package_id: str, project_id: str | None = Query(default=None)
) -> dict[str, Any]:
    try:
        result = _service.compile_alternatives_pros_cons(
            project_id=project_id, package_id=package_id
        )
        return result.model_dump()
    except RequirementsError as exc:
        raise _translate(exc)


@router.post(
    "/requirements/report/classification-breakdown",
    tags=["Project Management — Report"],
)
def compile_classification_breakdown(
    package_id: str, project_id: str | None = Query(default=None)
) -> dict[str, Any]:
    try:
        result = _service.compile_classification_breakdown(
            project_id=project_id, package_id=package_id
        )
        return result.model_dump()
    except RequirementsError as exc:
        raise _translate(exc)


@router.post(
    "/requirements/report/effort-timeline", tags=["Project Management — Report"]
)
def compile_effort_timeline(
    package_id: str, project_id: str | None = Query(default=None)
) -> dict[str, Any]:
    try:
        result = _service.compile_effort_timeline(
            project_id=project_id, package_id=package_id
        )
        return result.model_dump()
    except RequirementsError as exc:
        raise _translate(exc)


@router.post("/requirements/report/risks-spikes", tags=["Project Management — Report"])
def compile_risks_spikes(
    package_id: str, project_id: str | None = Query(default=None)
) -> dict[str, Any]:
    try:
        result = _service.compile_risks_spikes(
            project_id=project_id, package_id=package_id
        )
        return result.model_dump()
    except RequirementsError as exc:
        raise _translate(exc)


@router.post(
    "/requirements/report/finalize",
    response_model=FinalReportRead,
    tags=["Project Management — Report"],
)
def generate_final_report(payload: FinalReportCreateRequest) -> FinalReportRead:
    try:
        result = _service.generate_final_report(
            project_id=payload.project_id,
            package_id=payload.package_id,
            branding=payload.branding,
        )
        return FinalReportRead.model_validate(result.model_dump())
    except RequirementsError as exc:
        raise _translate(exc)



class QnaSessionCreateRequest(BaseModel):
    project_id: str | None = None
    doc_id: str
    topic: str | None = None
    mode: str = "manual"
    workflow_config: dict[str, Any] | None = None


class QnaAnswerRequest(BaseModel):
    question_id: str
    answer_text: str


@router.post("/requirements/qna-sessions", tags=["Project Management — Requirements"])
def start_qna_session(payload: QnaSessionCreateRequest) -> dict[str, Any]:
    try:
        return _service.start_qna_session(project_id=payload.project_id, doc_id=payload.doc_id, topic=payload.topic, mode=payload.mode, workflow_config=payload.workflow_config)
    except RequirementsError as exc:
        raise _translate(exc)


@router.get("/requirements/qna-sessions/{session_id}/next", tags=["Project Management — Requirements"])
def get_next_qna_question(session_id: str) -> dict[str, Any]:
    try:
        return _service.get_next_question(session_id)
    except RequirementsError as exc:
        raise _translate(exc)


@router.post("/requirements/qna-sessions/{session_id}/answers", tags=["Project Management — Requirements"])
def submit_qna_answer(session_id: str, payload: QnaAnswerRequest) -> dict[str, Any]:
    try:
        return _service.submit_answer_to_session(session_id, payload.question_id, payload.answer_text)
    except RequirementsError as exc:
        raise _translate(exc)


@router.post("/requirements/qna-sessions/{session_id}/auto-step", tags=["Project Management — Requirements"])
def auto_step_qna_session(session_id: str) -> dict[str, Any]:
    try:
        return _service.auto_step_qna_session(session_id)
    except RequirementsError as exc:
        raise _translate(exc)


@router.post("/requirements/qna-sessions/{session_id}/finish", tags=["Project Management — Requirements"])
def finish_qna_session(session_id: str) -> dict[str, Any]:
    try:
        return _service.finish_qna_session(session_id)
    except RequirementsError as exc:
        raise _translate(exc)


@router.get("/requirements/{doc_id}/consolidated", tags=["Project Management — Requirements"])
def get_consolidated_requirements_doc(doc_id: str, project_id: str | None = Query(default=None)) -> dict[str, Any]:
    try:
        return _service.get_consolidated_requirements_doc(project_id=project_id, doc_id=doc_id)
    except RequirementsError as exc:
        raise _translate(exc)

__all__ = ["router"]
