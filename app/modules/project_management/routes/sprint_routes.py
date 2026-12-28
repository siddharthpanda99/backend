"""Project Management — Sprint execution routes.

Thin transport layer only (rule 07): handlers delegate to the
RequirementsOrchestratorService W5 methods and translate exceptions to HTTP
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
    ReviewSprintResult,
    RetrospectiveCreate,
    RetrospectiveRead,
    RetrospectiveSprintResult,
    SprintExecutionCreate,
    SprintExecutionRead,
    RecordStandupResult,
    StandupCreate,
    StandupRead,
    StartSprintResult,
    UpdateBurndownResult,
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


class StartSprint(BaseModel):
    project_id: str | None = None
    sprint_id: str | None = None
    sprint_name: str
    sprint_goal: str | None = None
    epic_ids: list[str] = []
    story_ids: list[str] = []
    planned_points: int = 0


class RecordStandup(BaseModel):
    project_id: str | None = None
    sprint_id: str
    standup_date: str
    user_id: str | None = None
    yesterday: str | None = None
    today: str | None = None
    blockers: str | None = None
    linked_task_id: str | None = None


class UpdateBurndown(BaseModel):
    project_id: str | None = None
    sprint_id: str


class ReviewSprint(BaseModel):
    project_id: str | None = None
    sprint_id: str
    demo_results: str | None = None


class RetrospectiveSprint(BaseModel):
    project_id: str | None = None
    sprint_id: str
    lessons_learned: str | None = None


@router.post(
    "/sprint/start",
    response_model=StartSprintResult,
    tags=["Project Management — Sprint Execution"],
)
def start_sprint(payload: StartSprint) -> StartSprintResult:
    try:
        result = _service.start_sprint(
            project_id=payload.project_id,
            sprint_id=payload.sprint_id,
            epic_ids=payload.epic_ids,
            story_ids=payload.story_ids,
        )
        return StartSprintResult.model_validate(result.model_dump())
    except RequirementsError as exc:
        raise _translate(exc)


@router.post(
    "/sprint/standup",
    response_model=RecordStandupResult,
    tags=["Project Management — Sprint Execution"],
)
def record_standup(payload: RecordStandup) -> RecordStandupResult:
    try:
        result = _service.record_standup(
            project_id=payload.project_id,
            sprint_id=payload.sprint_id,
            standup_date=payload.standup_date,
            user_updates=[payload.model_dump()],
        )
        return RecordStandupResult.model_validate(result.model_dump())
    except RequirementsError as exc:
        raise _translate(exc)


@router.post(
    "/sprint/burndown",
    response_model=UpdateBurndownResult,
    tags=["Project Management — Sprint Execution"],
)
def update_burndown(payload: UpdateBurndown) -> UpdateBurndownResult:
    try:
        result = _service.update_burndown(
            project_id=payload.project_id, sprint_id=payload.sprint_id
        )
        return UpdateBurndownResult.model_validate(result.model_dump())
    except RequirementsError as exc:
        raise _translate(exc)


@router.post(
    "/sprint/review",
    response_model=ReviewSprintResult,
    tags=["Project Management — Sprint Execution"],
)
def review_sprint(payload: ReviewSprint) -> ReviewSprintResult:
    try:
        result = _service.review_sprint(
            project_id=payload.project_id,
            sprint_id=payload.sprint_id,
            demo_results=payload.demo_results,
        )
        return ReviewSprintResult.model_validate(result.model_dump())
    except RequirementsError as exc:
        raise _translate(exc)


@router.post(
    "/sprint/retrospective",
    response_model=RetrospectiveSprintResult,
    tags=["Project Management — Sprint Execution"],
)
def retrospective_sprint(payload: RetrospectiveSprint) -> RetrospectiveSprintResult:
    try:
        result = _service.retrospective_sprint(
            project_id=payload.project_id,
            sprint_id=payload.sprint_id,
            lessons_learned=payload.lessons_learned,
        )
        return RetrospectiveSprintResult.model_validate(result.model_dump())
    except RequirementsError as exc:
        raise _translate(exc)


__all__ = ["router"]
