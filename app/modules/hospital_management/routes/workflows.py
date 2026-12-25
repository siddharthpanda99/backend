"""Hospital workflow routes — thin transport for the four-stage screen."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from app.modules.hospital_management.routes._errors import error_response
from common_lib.modules.app_builder.usecases.apps.hospital_management.workflows.catalog import (
    DEFAULT_WORKFLOW,
    WORKFLOWS,
)
from common_lib.modules.app_builder.usecases.apps.hospital_management.workflows.qa import (
    SAMPLE_QUESTIONS,
    answer as answer_question,
)
from common_lib.modules.app_builder.usecases.apps.hospital_management.workflows.service import (
    SCENARIOS,
    HospitalWorkflowService,
)

router = APIRouter(tags=["Hospital Management"])
_service = HospitalWorkflowService()


class RunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    workflow: str = Field(default="", description="Workflow key. Empty uses the legacy path.")
    scenario: str = Field(default="", description="Scenario id.")
    order: dict[str, Any] | None = Field(default=None, description="Order overrides.")


class QARequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=1, max_length=500, description="Question text.")


class DecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: str = Field(description="approved or rejected.")
    actor: str = Field(min_length=1, description="Reviewer name.")
    comment: str = Field(default="", description="Optional note.")


@router.get("/workflows", summary="Five hospital workflows with ten scenarios each")
def workflow_list() -> dict[str, Any]:
    try:
        return {"workflows": _service.list_workflows()}
    except Exception as exc:  # noqa: BLE001
        return error_response(exc)


@router.get("/workflows/definition", summary="Hospital workflow definition and stages")
def workflow_definition(workflow: str = DEFAULT_WORKFLOW) -> dict[str, Any]:
    try:
        return _service.definition(workflow=workflow)
    except Exception as exc:  # noqa: BLE001
        return error_response(exc)


@router.get("/workflows/scenarios", summary="Legacy synthetic scenarios")
def workflow_scenarios() -> dict[str, list[str]]:
    return {
        "scenarios": sorted(SCENARIOS),
        "workflows": sorted(WORKFLOWS),
    }


@router.get("/qa/samples", summary="Ten sample graph questions")
def qa_samples() -> dict[str, list[str]]:
    return {"questions": list(SAMPLE_QUESTIONS)}


@router.post("/qa", summary="Ask a question over the graph")
def qa_ask(payload: QARequest) -> dict[str, Any]:
    try:
        return answer_question(payload.question)
    except Exception as exc:  # noqa: BLE001
        return error_response(exc)


@router.post("/workflows/runs", summary="Run one hospital workflow")
def workflow_run(payload: RunRequest) -> dict[str, Any]:
    try:
        return _service.run(payload.model_dump(exclude_none=True))
    except Exception as exc:  # noqa: BLE001
        return error_response(exc)


@router.get("/workflows/runs/{order_id}", summary="Read one hospital workflow run")
def workflow_get(order_id: str) -> dict[str, Any]:
    try:
        return _service.get_run(order_id)
    except Exception as exc:  # noqa: BLE001
        return error_response(exc)


@router.post("/workflows/runs/{order_id}/decide", summary="Record a review decision")
def workflow_decide(order_id: str, payload: DecisionRequest) -> dict[str, Any]:
    try:
        return _service.decide(
            order_id, payload.decision, payload.actor, payload.comment
        )
    except Exception as exc:  # noqa: BLE001
        return error_response(exc)


@router.get("/workflows/runs/{order_id}/reviews", summary="Review history")
def workflow_reviews(order_id: str) -> dict[str, Any]:
    try:
        return {"reviews": _service.reviews(order_id)}
    except Exception as exc:  # noqa: BLE001
        return error_response(exc)
