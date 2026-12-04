"""Health and status routes for Agent Factory."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from common_lib.modules.agent_factory.db import get_agent_factory_engine
from common_lib.modules.agent_factory.feature_flags import AGENT_FACTORY_ENABLED
from common_lib.modules.agent_factory.missions.service import MissionService
from common_lib.modules.agent_factory.agents.service import (
    AgentProfileService,
    AgentInstanceService,
    AgentSessionService,
)
from common_lib.modules.agent_factory.work_items.service import WorkItemService
from common_lib.modules.agent_factory.formulas.service import FormulaService
from common_lib.modules.agent_factory.convoys.service import ConvoyService
from common_lib.modules.agent_factory.dispatch.service import DispatchService
from common_lib.modules.agent_factory.supervision.service import SupervisionService
from common_lib.modules.agent_factory.packs.service import PackService

router = APIRouter()

# Services share the nexus_db engine via the Agent Factory engine (psycopg2-pinned)
_missions = MissionService(engine=get_agent_factory_engine())
_profiles = AgentProfileService(engine=get_agent_factory_engine())
_instances = AgentInstanceService(engine=get_agent_factory_engine())
_sessions = AgentSessionService(engine=get_agent_factory_engine())
_work_items = WorkItemService(engine=get_agent_factory_engine())
_formulas = FormulaService(engine=get_agent_factory_engine())
_convoys = ConvoyService(engine=get_agent_factory_engine())
_dispatch = DispatchService(engine=get_agent_factory_engine())
_supervision = SupervisionService(engine=get_agent_factory_engine())
_packs = PackService(engine=get_agent_factory_engine())


def _check_enabled(tenant_id: str = "default") -> None:
    if not AGENT_FACTORY_ENABLED.is_enabled(tenant_id):
        raise HTTPException(status_code=403, detail="Agent Factory is disabled")


@router.get("/health", response_model=dict)
async def get_health(tenant_id: str = "default") -> dict[str, Any]:
    """Get overall Agent Factory health."""
    try:
        _check_enabled(tenant_id)
        stalled = _supervision.detect_stalled_agents(tenant_id)
        missed = _supervision.check_missed_heartbeats(tenant_id)
        return {
            "status": "healthy" if not stalled and not missed else "degraded",
            "stalled_agents": len(stalled),
            "missed_heartbeats": len(missed),
            "tenant_id": tenant_id,
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/status", response_model=dict)
async def get_factory_status(tenant_id: str = "default") -> dict[str, Any]:
    """Get factory-wide operational status."""
    try:
        _check_enabled(tenant_id)
        missions = _missions.list_missions(tenant_id, limit=1000)
        profiles = _profiles.list_profiles(tenant_id, limit=1000)
        instances = _instances.list_instances(tenant_id, limit=1000)
        sessions = _sessions.list_sessions(tenant_id, limit=1000)
        work_items = _work_items.list_work_items(tenant_id, limit=1000)
        formulas = _formulas.list_formulas(tenant_id, limit=1000)
        convoys = _convoys.list_convoys(tenant_id, limit=1000)
        pools = _dispatch.list_pools(tenant_id, limit=1000)
        supervisors = _supervision.list_supervisors(tenant_id, limit=1000)
        orders = _packs.list_orders(tenant_id, limit=1000)
        return {
            "factory": "operational",
            "counts": {
                "missions": len(missions),
                "agent_profiles": len(profiles),
                "agent_instances": len(instances),
                "agent_sessions": len(sessions),
                "work_items": len(work_items),
                "formulas": len(formulas),
                "convoys": len(convoys),
                "agent_pools": len(pools),
                "supervisors": len(supervisors),
                "orders": len(orders),
            },
            "tenant_id": tenant_id,
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/feed", response_model=dict)
async def get_activity_feed(
    mission_id: str | None = None,
    convoy_id: str | None = None,
    agent_id: str | None = None,
    limit: int = 100,
    offset: int = 0,
    tenant_id: str = "default",
) -> dict[str, Any]:
    """Get live activity feed (placeholder structure; event store not implemented)."""
    _check_enabled(tenant_id)
    return {
        "events": [],
        "count": 0,
        "filters": {
            "mission_id": mission_id,
            "convoy_id": convoy_id,
            "agent_id": agent_id,
        },
    }


@router.get("/costs", response_model=dict)
async def get_costs(
    mission_id: str | None = None,
    convoy_id: str | None = None,
    agent_id: str | None = None,
    period_start: str | None = None,
    period_end: str | None = None,
    tenant_id: str = "default",
) -> dict[str, Any]:
    """Get resource consumption (placeholder; ResourceAccountingService not implemented)."""
    _check_enabled(tenant_id)
    return {
        "total_cost_usd": 0.0,
        "total_tokens": 0,
        "by_mission": {},
        "by_agent": {},
        "by_model": {},
        "period": {"start": period_start, "end": period_end},
    }
