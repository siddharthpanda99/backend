"""Project Management — Workflow routes.

Thin transport layer only (rule 07): handlers delegate to the
``ProjectWorkflowService`` stage-pack driver (which in turn calls the
requirements orchestrator service) and translate exceptions to HTTP
(rule 10).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from common_lib.modules.app_builder.usecases.apps.project_management.workflows.service import (
    ProjectWorkflowService,
)

router = APIRouter()

_service = ProjectWorkflowService()


def _translate(exc: Exception) -> HTTPException:
    if isinstance(exc, RuntimeError):
        return HTTPException(status_code=409, detail=str(exc))
    return HTTPException(status_code=500, detail=str(exc))


class IngestRequest(BaseModel):
    project_id: str | None = None
    user_id: str | None = None
    filename: str = "requirements.pdf"
    file_path: str = ""


class BreakdownRequest(BaseModel):
    package_id: str
    epic_count: int = 3
    features_per_epic: int = 2


@router.post("/project/workflows/ingest", tags=["Project Management — Workflows"])
def ingest(payload: IngestRequest) -> dict[str, Any]:
    """Run the requirements ingestion stage of the project workflow."""
    try:
        return _service.ingest(
            project_id=payload.project_id,
            user_id=payload.user_id,
            filename=payload.filename,
            file_path=payload.file_path,
        )
    except Exception as exc:  # noqa: BLE001
        raise _translate(exc)


@router.post(
    "/project/workflows/questionnaire", tags=["Project Management — Workflows"]
)
def questionnaire(doc_id: str, topic: str | None = None) -> dict[str, Any]:
    """Generate the questionnaire for a requirements doc."""
    try:
        return _service.generate_questionnaire(doc_id=doc_id, topic=topic)
    except Exception as exc:  # noqa: BLE001
        raise _translate(exc)


@router.post("/project/workflows/breakdown", tags=["Project Management — Workflows"])
def breakdown(payload: BreakdownRequest) -> dict[str, Any]:
    """Run the full composable ticket breakdown (W2 orchestrator)."""
    try:
        return _service.break_down_requirements_to_tickets(
            package_id=payload.package_id,
            epic_count=payload.epic_count,
            features_per_epic=payload.features_per_epic,
        )
    except Exception as exc:  # noqa: BLE001
        raise _translate(exc)


__all__ = ["router"]
