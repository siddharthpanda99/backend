"""Convoy routes for Agent Factory."""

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
)
from common_lib.modules.agent_factory.feature_flags import AGENT_FACTORY_CONVOYS_ENABLED
from common_lib.modules.agent_factory.db import get_agent_factory_engine
from common_lib.modules.agent_factory.convoys.models import (
    ConvoyAssignRequest,
    ConvoyCreate,
    ConvoyUpdate,
)
from common_lib.modules.agent_factory.convoys.service import ConvoyService

router = APIRouter()

_service = ConvoyService(engine=get_agent_factory_engine())


def _check_enabled(tenant_id: str = "default") -> None:
    if not AGENT_FACTORY_CONVOYS_ENABLED.is_enabled(tenant_id):
        raise HTTPException(status_code=403, detail="Convoy management is disabled")


class ConvoyCreateRequest(BaseModel):
    mission_id: str | None = None
    name: str
    description: str | None = None
    work_item_ids: list[str] | None = None
    completion_criteria: dict[str, Any] | None = None
    priority: int | None = None
    owner_agent_id: str | None = None
    tenant_id: str = "default"


class ConvoyUpdateRequest(BaseModel):
    name: str | None = None
    description: str | None = None
    work_item_ids: list[str] | None = None
    completion_criteria: dict[str, Any] | None = None
    priority: int | None = None
    owner_agent_id: str | None = None
    status: str | None = None


class TransitionRequest(BaseModel):
    new_status: str


class AssignRequest(BaseModel):
    assignments: list[dict[str, Any]]


class WorkItemsRequest(BaseModel):
    work_item_ids: list[str]


@router.post("", response_model=dict)
async def create_convoy(req: ConvoyCreateRequest) -> dict[str, Any]:
    """Create a new convoy."""
    try:
        _check_enabled(req.tenant_id)
        convoy_data = ConvoyCreate(
            mission_id=UUID(req.mission_id) if req.mission_id else None,
            name=req.name,
            description=req.description,
            work_item_ids=[UUID(w) for w in (req.work_item_ids or [])],
            completion_criteria=req.completion_criteria or {},
            priority=req.priority or 0,
            owner_agent_id=UUID(req.owner_agent_id) if req.owner_agent_id else None,
            tenant_id=req.tenant_id,
        )
        convoy = _service.create_convoy(convoy_data, req.tenant_id)
        return convoy.model_dump(mode="json")
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/{convoy_id}", response_model=dict)
async def get_convoy(convoy_id: str, tenant_id: str = "default") -> dict[str, Any]:
    """Get convoy by ID."""
    try:
        _check_enabled(tenant_id)
        convoy = _service.get_convoy(UUID(convoy_id), tenant_id)
        return convoy.model_dump(mode="json")
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("", response_model=dict)
async def list_convoys(
    tenant_id: str = "default",
    mission_id: str | None = None,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """List convoys with optional filtering."""
    try:
        _check_enabled(tenant_id)
        convoys = _service.list_convoys(
            tenant_id=tenant_id,
            mission_id=UUID(mission_id) if mission_id else None,
            status=status,
            limit=limit,
            offset=offset,
        )
        return {"convoys": [c.model_dump(mode="json") for c in convoys]}
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.patch("/{convoy_id}", response_model=dict)
async def update_convoy(convoy_id: str, req: ConvoyUpdateRequest) -> dict[str, Any]:
    """Update convoy fields."""
    try:
        tenant_id = (
            getattr(req, "tenant_id", "default")
            if hasattr(req, "tenant_id")
            else "default"
        )
        _check_enabled(tenant_id)

        update_data = ConvoyUpdate(
            name=req.name,
            description=req.description,
            work_item_ids=[UUID(w) for w in req.work_item_ids]
            if req.work_item_ids
            else None,
            completion_criteria=req.completion_criteria,
            priority=req.priority,
            owner_agent_id=UUID(req.owner_agent_id) if req.owner_agent_id else None,
            status=req.status,
        )
        convoy = _service.update_convoy(UUID(convoy_id), update_data, tenant_id)
        return convoy.model_dump(mode="json")
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/{convoy_id}/status", response_model=dict)
async def transition_status(
    convoy_id: str, req: TransitionRequest, tenant_id: str = "default"
) -> dict[str, Any]:
    """Transition convoy status."""
    try:
        _check_enabled(tenant_id)
        convoy = _service.transition_status(UUID(convoy_id), req.new_status, tenant_id)
        return convoy.model_dump(mode="json")
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/{convoy_id}/progress", response_model=dict)
async def get_progress(convoy_id: str, tenant_id: str = "default") -> dict[str, Any]:
    """Get aggregated convoy progress."""
    try:
        _check_enabled(tenant_id)
        progress = _service.get_progress(UUID(convoy_id), tenant_id)
        return progress.model_dump(mode="json")
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/{convoy_id}/blockers", response_model=dict)
async def get_blockers(convoy_id: str, tenant_id: str = "default") -> dict[str, Any]:
    """Get blocked work items in a convoy."""
    try:
        _check_enabled(tenant_id)
        blockers = _service.get_blockers(UUID(convoy_id), tenant_id)
        return {"blockers": blockers}
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/{convoy_id}/assign", response_model=dict)
async def assign_work_items(
    convoy_id: str, req: AssignRequest, tenant_id: str = "default"
) -> dict[str, Any]:
    """Assign work items in a convoy to agents."""
    try:
        _check_enabled(tenant_id)
        request = ConvoyAssignRequest(
            convoy_id=UUID(convoy_id),
            assignments=req.assignments,
        )
        results = _service.assign_work_items(request, tenant_id)
        return {"results": results}
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/{convoy_id}/work-items", response_model=dict)
async def add_work_items(
    convoy_id: str, req: WorkItemsRequest, tenant_id: str = "default"
) -> dict[str, Any]:
    """Add work items to a convoy."""
    try:
        _check_enabled(tenant_id)
        convoy = _service.add_work_items(
            UUID(convoy_id), [UUID(w) for w in req.work_item_ids], tenant_id
        )
        return convoy.model_dump(mode="json")
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.delete("/{convoy_id}/work-items", response_model=dict)
async def remove_work_items(
    convoy_id: str, req: WorkItemsRequest, tenant_id: str = "default"
) -> dict[str, Any]:
    """Remove work items from a convoy."""
    try:
        _check_enabled(tenant_id)
        convoy = _service.remove_work_items(
            UUID(convoy_id), [UUID(w) for w in req.work_item_ids], tenant_id
        )
        return convoy.model_dump(mode="json")
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.delete("/{convoy_id}", response_model=dict)
async def delete_convoy(convoy_id: str, tenant_id: str = "default") -> dict[str, Any]:
    """Delete a convoy."""
    try:
        _check_enabled(tenant_id)
        result = _service.delete_convoy(UUID(convoy_id), tenant_id)
        return {"success": result}
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))
