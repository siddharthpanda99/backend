"""Dispatch + scheduling routes for Agent Factory (thin transport)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from common_lib.modules.agent_factory.db import get_agent_factory_engine
from common_lib.modules.agent_factory.dispatch.models import AgentPoolCreate
from common_lib.modules.agent_factory.dispatch.service import DispatchService
from common_lib.modules.agent_factory.exceptions import (
    AgentFactoryError,
    ConflictError,
    FeatureDisabledError,
    InvalidArgumentError,
    ResourceNotFoundError,
    StateTransitionError,
)

router = APIRouter()

_service = DispatchService(engine=get_agent_factory_engine())


def _translate(exc: AgentFactoryError) -> HTTPException:
    if isinstance(exc, FeatureDisabledError):
        return HTTPException(status_code=403, detail=exc.message)
    if isinstance(exc, ResourceNotFoundError):
        return HTTPException(status_code=404, detail=exc.message)
    if isinstance(exc, (ConflictError, StateTransitionError)):
        return HTTPException(status_code=409, detail=exc.message)
    if isinstance(exc, InvalidArgumentError):
        return HTTPException(status_code=400, detail=exc.message)
    return HTTPException(status_code=500, detail=exc.message)


class DispatchRequest(BaseModel):
    work_item_id: str
    target: dict[str, Any]
    tenant_id: str = "default"


class AddPoolMemberRequest(BaseModel):
    agent_instance_id: str
    tenant_id: str = "default"


# ------------------------- dispatch -------------------------
@router.post("")
def dispatch_work_item(req: DispatchRequest):
    """Dispatch a READY work item to an agent/pool/role/capability target."""
    try:
        wi = _service.dispatch(UUID(req.work_item_id), req.target, req.tenant_id)
        return wi.model_dump(mode="json")
    except AgentFactoryError as exc:
        raise _translate(exc)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/schedule-next/{agent_instance_id}")
def schedule_next(agent_instance_id: str, tenant_id: str = "default"):
    """Atomically claim the next eligible work item for an agent."""
    try:
        wi = _service.schedule_next(UUID(agent_instance_id), tenant_id)
        return {"work_item": wi.model_dump(mode="json") if wi else None}
    except AgentFactoryError as exc:
        raise _translate(exc)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/next-eligible/{agent_instance_id}")
def next_eligible(agent_instance_id: str, tenant_id: str = "default", limit: int = 20):
    """List next eligible (READY, dependency-satisfied, capability-matched) work items."""
    try:
        items = _service.next_eligible_work_items(
            UUID(agent_instance_id), tenant_id, limit
        )
        return {"items": [i.model_dump(mode="json") for i in items]}
    except AgentFactoryError as exc:
        raise _translate(exc)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# ------------------------- pools -------------------------
@router.post("/pools")
def create_pool(pool: AgentPoolCreate):
    """Create an agent pool."""
    try:
        p = _service.create_pool(pool, pool.tenant_id)
        return p.model_dump(mode="json")
    except AgentFactoryError as exc:
        raise _translate(exc)


@router.get("/pools")
def list_pools(tenant_id: str = "default", limit: int = 50, offset: int = 0):
    """List agent pools."""
    try:
        pools = _service.list_pools(tenant_id, limit, offset)
        return {"pools": [p.model_dump(mode="json") for p in pools]}
    except AgentFactoryError as exc:
        raise _translate(exc)


@router.get("/pools/{pool_id}")
def get_pool(pool_id: str, tenant_id: str = "default"):
    """Get an agent pool."""
    try:
        return _service.get_pool(UUID(pool_id), tenant_id).model_dump(mode="json")
    except AgentFactoryError as exc:
        raise _translate(exc)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/pools/{pool_id}/members")
def add_pool_member(pool_id: str, req: AddPoolMemberRequest):
    """Add an agent instance to a pool."""
    try:
        m = _service.add_pool_member(
            UUID(pool_id), UUID(req.agent_instance_id), req.tenant_id
        )
        return m.model_dump(mode="json")
    except AgentFactoryError as exc:
        raise _translate(exc)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.delete("/pools/{pool_id}/members/{agent_instance_id}")
def remove_pool_member(
    pool_id: str, agent_instance_id: str, tenant_id: str = "default"
):
    """Remove an agent instance from a pool."""
    try:
        return {
            "removed": _service.remove_pool_member(
                UUID(pool_id), UUID(agent_instance_id), tenant_id
            )
        }
    except AgentFactoryError as exc:
        raise _translate(exc)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.get("/pools/{pool_id}/members")
def list_pool_members(pool_id: str, tenant_id: str = "default"):
    """List agent instances in a pool."""
    try:
        members = _service.list_pool_members(UUID(pool_id), tenant_id)
        return {"members": [m.model_dump(mode="json") for m in members]}
    except AgentFactoryError as exc:
        raise _translate(exc)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
