"""Work Item (Bead) routes for Agent Factory."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from common_lib.modules.agent_factory.exceptions import (
    AgentFactoryError,
    FeatureDisabledError,
    InvalidArgumentError,
    ResourceNotFoundError,
    StateTransitionError,
    ConflictError,
    DependencyError,
)
from common_lib.modules.agent_factory.feature_flags import (
    AGENT_FACTORY_WORK_ITEMS_ENABLED,
)
from common_lib.modules.agent_factory.work_items.models import (
    DependencyType,
    WorkItemClaimRequest,
    WorkItemCreate,
    WorkItemStatusTransition,
    WorkItemUpdate,
)
from common_lib.modules.agent_factory.db import get_agent_factory_engine
from common_lib.modules.agent_factory.work_items.service import WorkItemService

router = APIRouter()

_service = WorkItemService(engine=get_agent_factory_engine())


def _check_enabled(tenant_id: str = "default") -> None:
    if not AGENT_FACTORY_WORK_ITEMS_ENABLED.is_enabled(tenant_id):
        raise HTTPException(status_code=403, detail="Work item management is disabled")


class WorkItemCreateRequest(BaseModel):
    project_id: str | None = None
    mission_id: str | None = None
    convoy_id: str | None = None
    parent_id: str | None = None
    title: str
    description: str | None = None
    work_type: str | None = None
    priority: int | None = None
    assignee_agent_id: str | None = None
    assignee_session_id: str | None = None
    created_by: str | None = None
    dependencies: list[dict[str, Any]] | None = None
    acceptance_criteria: list[str] | None = None
    input_artifacts: list[dict[str, Any]] | None = None
    output_artifacts: list[dict[str, Any]] | None = None
    context_references: list[str] | None = None
    estimated_effort: int | None = None
    deadline: str | None = None
    tenant_id: str = "default"


class WorkItemUpdateRequest(BaseModel):
    title: str | None = None
    description: str | None = None
    work_type: str | None = None
    priority: int | None = None
    assignee_agent_id: str | None = None
    assignee_session_id: str | None = None
    dependencies: list[dict[str, Any]] | None = None
    acceptance_criteria: list[str] | None = None
    input_artifacts: list[dict[str, Any]] | None = None
    output_artifacts: list[dict[str, Any]] | None = None
    context_references: list[str] | None = None
    estimated_effort: int | None = None
    deadline: str | None = None
    status: str | None = None


class WorkItemClaimRequestModel(BaseModel):
    agent_id: str
    session_id: str | None = None


class DependencyRequest(BaseModel):
    dependency_id: str
    dependency_type: str


class TransitionRequest(BaseModel):
    status: str
    agent_id: str | None = None
    session_id: str | None = None


@router.post("", response_model=dict)
async def create_work_item(req: WorkItemCreateRequest) -> dict[str, Any]:
    """Create a new work item (Bead)."""
    try:
        _check_enabled(req.tenant_id)
        item_data = WorkItemCreate(
            project_id=UUID(req.project_id) if req.project_id else None,
            mission_id=UUID(req.mission_id) if req.mission_id else None,
            convoy_id=UUID(req.convoy_id) if req.convoy_id else None,
            parent_id=UUID(req.parent_id) if req.parent_id else None,
            title=req.title,
            description=req.description,
            work_type=req.work_type or "TASK",
            priority=req.priority or 0,
            assignee_agent_id=UUID(req.assignee_agent_id)
            if req.assignee_agent_id
            else None,
            assignee_session_id=UUID(req.assignee_session_id)
            if req.assignee_session_id
            else None,
            created_by=UUID(req.created_by) if req.created_by else None,
            dependencies=req.dependencies or [],
            acceptance_criteria=req.acceptance_criteria or [],
            input_artifacts=req.input_artifacts or [],
            output_artifacts=req.output_artifacts or [],
            context_references=req.context_references or [],
            estimated_effort=req.estimated_effort,
            deadline=req.deadline,
            tenant_id=req.tenant_id,
        )
        item = _service.create_work_item(item_data, req.tenant_id)
        return item.model_dump(mode="json")
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/deadlocks", response_model=dict)
async def detect_deadlocks(
    tenant_id: str = "default",
    mission_id: str | None = None,
    stale_after_seconds: int = 3600,
) -> dict[str, Any]:
    """Detect dependency/parent cycles and stale active work (NAOE §21)."""
    try:
        _check_enabled(tenant_id)
        return _service.detect_deadlocks(
            tenant_id,
            mission_id=UUID(mission_id) if mission_id else None,
            stale_after_seconds=stale_after_seconds,
        )
    except AgentFactoryError as exc:
        raise HTTPException(status_code=exc.details.get("http_status", 500), detail=str(exc))


@router.get("/{item_id}", response_model=dict)
async def get_work_item(item_id: str, tenant_id: str = "default") -> dict[str, Any]:
    """Get work item by ID."""
    try:
        _check_enabled(tenant_id)
        item = _service.get_work_item(UUID(item_id), tenant_id)
        return item.model_dump(mode="json")
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("", response_model=dict)
async def list_work_items(
    tenant_id: str = "default",
    status: str | None = None,
    assignee_agent_id: str | None = None,
    convoy_id: str | None = None,
    mission_id: str | None = None,
    project_id: str | None = None,
    work_type: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """List work items with optional filtering."""
    try:
        _check_enabled(tenant_id)
        items = _service.list_work_items(
            tenant_id=tenant_id,
            status=status,
            assignee_agent_id=UUID(assignee_agent_id) if assignee_agent_id else None,
            convoy_id=UUID(convoy_id) if convoy_id else None,
            mission_id=UUID(mission_id) if mission_id else None,
            project_id=UUID(project_id) if project_id else None,
            work_type=work_type,
            limit=limit,
            offset=offset,
        )
        return {"work_items": [i.model_dump(mode="json") for i in items]}
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.patch("/{item_id}", response_model=dict)
async def update_work_item(item_id: str, req: WorkItemUpdateRequest) -> dict[str, Any]:
    """Update work item fields."""
    try:
        tenant_id = (
            getattr(req, "tenant_id", "default")
            if hasattr(req, "tenant_id")
            else "default"
        )
        _check_enabled(tenant_id)

        update_data = WorkItemUpdate(
            title=req.title,
            description=req.description,
            work_type=req.work_type,
            priority=req.priority,
            assignee_agent_id=UUID(req.assignee_agent_id)
            if req.assignee_agent_id
            else None,
            assignee_session_id=UUID(req.assignee_session_id)
            if req.assignee_session_id
            else None,
            dependencies=req.dependencies,
            acceptance_criteria=req.acceptance_criteria,
            input_artifacts=req.input_artifacts,
            output_artifacts=req.output_artifacts,
            context_references=req.context_references,
            estimated_effort=req.estimated_effort,
            deadline=req.deadline,
            status=req.status,
        )
        item = _service.update_work_item(UUID(item_id), update_data, tenant_id)
        return item.model_dump(mode="json")
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/{item_id}/status", response_model=dict)
async def transition_status(
    item_id: str, req: TransitionRequest, tenant_id: str = "default"
) -> dict[str, Any]:
    """Transition work item status."""
    try:
        _check_enabled(tenant_id)
        transition = WorkItemStatusTransition(
            status=req.status,
            agent_id=UUID(req.agent_id) if req.agent_id else None,
            session_id=UUID(req.session_id) if req.session_id else None,
        )
        item = _service.transition_status(UUID(item_id), transition, tenant_id)
        return item.model_dump(mode="json")
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/{item_id}/claim", response_model=dict)
async def claim_work_item(
    item_id: str, req: WorkItemClaimRequestModel, tenant_id: str = "default"
) -> dict[str, Any]:
    """Atomically claim a work item for an agent."""
    try:
        _check_enabled(tenant_id)
        claim = WorkItemClaimRequest(
            agent_id=UUID(req.agent_id),
            session_id=UUID(req.session_id) if req.session_id else None,
        )
        item = _service.claim_work_item(UUID(item_id), claim, tenant_id)
        return item.model_dump(mode="json")
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/{item_id}/dependencies", response_model=dict)
async def add_dependency(
    item_id: str, req: DependencyRequest, tenant_id: str = "default"
) -> dict[str, Any]:
    """Add a dependency to a work item."""
    try:
        _check_enabled(tenant_id)
        item = _service.add_dependency(
            UUID(item_id), UUID(req.dependency_id), req.dependency_type, tenant_id
        )
        return item.model_dump(mode="json")
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.delete("/{item_id}/dependencies/{dependency_id}", response_model=dict)
async def remove_dependency(
    item_id: str, dependency_id: str, tenant_id: str = "default"
) -> dict[str, Any]:
    """Remove a dependency from a work item."""
    try:
        _check_enabled(tenant_id)
        item = _service.remove_dependency(UUID(item_id), UUID(dependency_id), tenant_id)
        return item.model_dump(mode="json")
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.delete("/{item_id}", response_model=dict)
async def delete_work_item(item_id: str, tenant_id: str = "default") -> dict[str, Any]:
    """Delete a work item."""
    try:
        _check_enabled(tenant_id)
        result = _service.delete_work_item(UUID(item_id), tenant_id)
        return {"success": result}
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))
