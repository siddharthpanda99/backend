"""Mission routes for Agent Factory."""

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
)
from common_lib.modules.agent_factory.feature_flags import (
    AGENT_FACTORY_MISSIONS_ENABLED,
)
from common_lib.modules.agent_factory.db import get_agent_factory_engine
from common_lib.modules.agent_factory.missions.models import (
    MissionCreate,
    MissionMilestoneCreate,
    MissionMilestoneUpdate,
    MissionProgress,
    MissionUpdate,
)
from common_lib.modules.agent_factory.missions.service import MissionService

router = APIRouter()


# Request/Response models
class MissionCreateRequest(BaseModel):
    name: str
    objective: str
    description: str | None = None
    success_criteria: dict[str, Any] | None = None
    priority: int | None = None
    deadline: str | None = None
    budget: dict[str, Any] | None = None
    configuration: dict[str, Any] | None = None
    owner_agent_id: str | None = None
    tenant_id: str = "default"


class MissionUpdateRequest(BaseModel):
    name: str | None = None
    description: str | None = None
    objective: str | None = None
    success_criteria: dict[str, Any] | None = None
    priority: int | None = None
    deadline: str | None = None
    budget: dict[str, Any] | None = None
    configuration: dict[str, Any] | None = None
    status: str | None = None
    owner_agent_id: str | None = None


class TransitionRequest(BaseModel):
    new_status: str


# Service instance (shared nexus_db engine via the Agent Factory engine (psycopg2-pinned))
_service = MissionService(engine=get_agent_factory_engine())


def _check_enabled(tenant_id: str = "default") -> None:
    if not AGENT_FACTORY_MISSIONS_ENABLED.is_enabled(tenant_id):
        raise HTTPException(status_code=403, detail="Mission management is disabled")


def _raise_http(exc: Exception) -> None:
    if isinstance(exc, FeatureDisabledError):
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    if isinstance(exc, ResourceNotFoundError):
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if isinstance(exc, StateTransitionError):
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if isinstance(exc, InvalidArgumentError):
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.post("", response_model=dict)
async def create_mission(req: MissionCreateRequest) -> dict[str, Any]:
    """Create a new mission."""
    try:
        _check_enabled(req.tenant_id)
        mission_data = MissionCreate(
            name=req.name,
            objective=req.objective,
            description=req.description,
            success_criteria=req.success_criteria or {},
            priority=req.priority or 0,
            deadline=req.deadline,
            budget=req.budget or {},
            configuration=req.configuration or {},
            owner_agent_id=UUID(req.owner_agent_id) if req.owner_agent_id else None,
            tenant_id=req.tenant_id,
        )
        mission = _service.create_mission(mission_data, req.tenant_id)
        return mission.model_dump(mode="json")
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/{mission_id}", response_model=dict)
async def get_mission(mission_id: str, tenant_id: str = "default") -> dict[str, Any]:
    """Get mission by ID."""
    try:
        _check_enabled(tenant_id)
        mission = _service.get_mission(UUID(mission_id), tenant_id)
        return mission.model_dump(mode="json")
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("", response_model=dict)
async def list_missions(
    tenant_id: str = "default",
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """List missions with optional filtering."""
    try:
        _check_enabled(tenant_id)
        missions = _service.list_missions(tenant_id, status, limit, offset)
        return {"missions": [m.model_dump(mode="json") for m in missions]}
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.patch("/{mission_id}", response_model=dict)
async def update_mission(mission_id: str, req: MissionUpdateRequest) -> dict[str, Any]:
    """Update mission fields."""
    try:
        _check_enabled(req.tenant_id if hasattr(req, "tenant_id") else "default")
        # For PATCH, we need tenant_id - get from query or default
        tenant_id = (
            getattr(req, "tenant_id", "default")
            if hasattr(req, "tenant_id")
            else "default"
        )

        update_data = MissionUpdate(
            name=req.name,
            description=req.description,
            objective=req.objective,
            success_criteria=req.success_criteria,
            priority=req.priority,
            deadline=req.deadline,
            budget=req.budget,
            configuration=req.configuration,
            status=req.status,
            owner_agent_id=UUID(req.owner_agent_id) if req.owner_agent_id else None,
        )
        mission = _service.update_mission(UUID(mission_id), update_data, tenant_id)
        return mission.model_dump(mode="json")
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/{mission_id}/status", response_model=dict)
async def transition_status(
    mission_id: str, req: TransitionRequest, tenant_id: str = "default"
) -> dict[str, Any]:
    """Transition mission to a new status."""
    try:
        _check_enabled(tenant_id)
        mission = _service.transition_status(
            UUID(mission_id), req.new_status, tenant_id
        )
        return mission.model_dump(mode="json")
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/{mission_id}/approve", response_model=dict)
async def approve_mission(
    mission_id: str, tenant_id: str = "default"
) -> dict[str, Any]:
    """Approve a DRAFT mission and activate it."""
    try:
        _check_enabled(tenant_id)
        mission = _service.approve_mission(UUID(mission_id), tenant_id)
        return mission.model_dump(mode="json")
    except AgentFactoryError as exc:
        _raise_http(exc)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/{mission_id}/progress", response_model=dict)
async def get_progress(mission_id: str, tenant_id: str = "default") -> dict[str, Any]:
    """Get aggregated mission progress."""
    try:
        _check_enabled(tenant_id)
        progress = _service.get_progress(UUID(mission_id), tenant_id)
        return progress.model_dump(mode="json")
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.delete("/{mission_id}", response_model=dict)
async def delete_mission(mission_id: str, tenant_id: str = "default") -> dict[str, Any]:
    """Delete a mission."""
    try:
        _check_enabled(tenant_id)
        result = _service.delete_mission(UUID(mission_id), tenant_id)
        return {"success": result}
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


class MilestoneCreateRequest(BaseModel):
    name: str
    description: str | None = None
    due_at: str | None = None
    order_index: int = 0
    acceptance_criteria: list[str] = []
    tenant_id: str = "default"


class MilestoneUpdateRequest(BaseModel):
    name: str | None = None
    description: str | None = None
    due_at: str | None = None
    order_index: int | None = None
    acceptance_criteria: list[str] | None = None
    status: str | None = None
    tenant_id: str = "default"


@router.post("/{mission_id}/milestones", response_model=dict)
async def create_milestone(mission_id: str, req: MilestoneCreateRequest) -> dict[str, Any]:
    try:
        row = _service.create_milestone(
            UUID(mission_id),
            MissionMilestoneCreate(
                name=req.name,
                description=req.description,
                due_at=req.due_at,
                order_index=req.order_index,
                acceptance_criteria=req.acceptance_criteria,
            ),
            req.tenant_id,
        )
        return row.model_dump(mode="json")
    except AgentFactoryError as exc:
        raise HTTPException(status_code=exc.details.get("http_status", 400), detail=str(exc))


@router.get("/{mission_id}/milestones", response_model=dict)
async def list_milestones(mission_id: str, tenant_id: str = "default") -> dict[str, Any]:
    try:
        rows = _service.list_milestones(UUID(mission_id), tenant_id)
        return {"milestones": [row.model_dump(mode="json") for row in rows]}
    except AgentFactoryError as exc:
        raise HTTPException(status_code=exc.details.get("http_status", 404), detail=str(exc))


@router.patch("/{mission_id}/milestones/{milestone_id}", response_model=dict)
async def update_milestone(
    mission_id: str, milestone_id: str, req: MilestoneUpdateRequest
) -> dict[str, Any]:
    try:
        row = _service.update_milestone(
            UUID(mission_id),
            UUID(milestone_id),
            MissionMilestoneUpdate(
                name=req.name,
                description=req.description,
                due_at=req.due_at,
                order_index=req.order_index,
                acceptance_criteria=req.acceptance_criteria,
                status=req.status,
            ),
            req.tenant_id,
        )
        return row.model_dump(mode="json")
    except AgentFactoryError as exc:
        raise HTTPException(status_code=exc.details.get("http_status", 400), detail=str(exc))
