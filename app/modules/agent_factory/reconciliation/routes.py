"""Reconciliation routes for Agent Factory."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from common_lib.modules.agent_factory.db import get_agent_factory_engine
from common_lib.modules.agent_factory.exceptions import AgentFactoryError
from common_lib.modules.agent_factory.feature_flags import (
    AGENT_FACTORY_RECONCILIATION_ENABLED,
)
from common_lib.modules.agent_factory.supervision.service import SupervisionService

router = APIRouter()
_service = SupervisionService(engine=get_agent_factory_engine())


def _check_enabled(tenant_id: str = "default") -> None:
    if not AGENT_FACTORY_RECONCILIATION_ENABLED.is_enabled(tenant_id):
        raise HTTPException(status_code=403, detail="Reconciliation is disabled")


class ReconcileRequest(BaseModel):
    tenant_id: str = "default"


@router.post("/reconcile", response_model=dict)
async def run_reconciliation(req: ReconcileRequest) -> dict[str, Any]:
    """Run reconciliation against desired state."""
    try:
        _check_enabled(req.tenant_id)
        reports = _service.run_reconciliation(req.tenant_id)
        return {
            "reports": [r.model_dump(mode="json") for r in reports],
            "count": len(reports),
        }
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/reconcile/auto", response_model=dict)
async def run_auto_reconciliation(tenant_id: str = "default") -> dict[str, Any]:
    """Run reconciliation across all active desired state."""
    try:
        _check_enabled(tenant_id)
        reports = _service.run_reconciliation(tenant_id)
        return {
            "reports": [r.model_dump(mode="json") for r in reports],
            "count": len(reports),
        }
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/desired-state", response_model=dict)
async def list_desired_state(
    entry_type: str | None = None, tenant_id: str = "default"
) -> dict[str, Any]:
    """List desired state entries."""
    try:
        _check_enabled(tenant_id)
        entries = _service.list_desired_state(tenant_id, entry_type)
        return {
            "entries": [e.model_dump(mode="json") for e in entries],
            "count": len(entries),
        }
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))
