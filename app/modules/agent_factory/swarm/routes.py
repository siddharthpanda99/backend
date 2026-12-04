"""Swarm routes for Agent Factory (Phase 9). Thin transport; logic in common_lib.

Feature flag ``agent_factory.swarm`` (OFF by default) checked at entry.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from common_lib.modules.agent_factory.db import get_agent_factory_engine
from common_lib.modules.agent_factory.exceptions import (
    AgentFactoryError,
    FeatureDisabledError,
    InvalidArgumentError,
    ResourceNotFoundError,
    StateTransitionError,
)
from common_lib.modules.agent_factory.feature_flags import AGENT_FACTORY_SWARM_ENABLED
from common_lib.modules.agent_factory.swarm.service import SwarmService

router = APIRouter()


def _get_service() -> SwarmService:
    return SwarmService(engine=get_agent_factory_engine())


def _check_enabled(tenant_id: str = "default") -> None:
    if not AGENT_FACTORY_SWARM_ENABLED.is_enabled(tenant_id):
        raise HTTPException(status_code=403, detail="Dynamic Swarm is disabled (agent_factory.swarm)")


class SwarmLaunchRequest(BaseModel):
    objective: str
    config: dict[str, Any] | None = None
    tenant_id: str = "default"


@router.post("/launch", response_model=dict)
async def launch_swarm(req: SwarmLaunchRequest) -> dict[str, Any]:
    """Launch a dynamic swarm (§12)."""
    try:
        _check_enabled(req.tenant_id)
        return _get_service().launch(req.objective, config=req.config or {}, tenant_id=req.tenant_id)
    except FeatureDisabledError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except InvalidArgumentError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except ResourceNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except StateTransitionError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except AgentFactoryError as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/runs", response_model=dict)
async def list_swarm_runs(tenant_id: str = "default", limit: int = 100) -> dict[str, Any]:
    try:
        _check_enabled(tenant_id)
        return {"runs": [r.model_dump(mode="json") for r in _get_service().list_runs(tenant_id, limit)]}
    except FeatureDisabledError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except AgentFactoryError as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/runs/{run_id}", response_model=dict)
async def get_swarm_run(run_id: str, tenant_id: str = "default") -> dict[str, Any]:
    try:
        _check_enabled(tenant_id)
        return _get_service().get_run(run_id, tenant_id).model_dump(mode="json")
    except FeatureDisabledError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ResourceNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except AgentFactoryError as exc:
        raise HTTPException(status_code=500, detail=str(exc))
