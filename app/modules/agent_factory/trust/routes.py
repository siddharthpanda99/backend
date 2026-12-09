"""Agent Factory untrusted-content trust boundary routes (NAOE §15.5)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from common_lib.modules.agent_factory.exceptions import AgentFactoryError
from common_lib.modules.agent_factory.feature_flags import (
    AGENT_FACTORY_ENABLED,
    AGENT_FACTORY_TRUST_ENABLED,
)
from common_lib.modules.agent_factory.trust.models import TrustBoundaryRequest
from common_lib.modules.agent_factory.trust.service import TrustBoundaryService

router = APIRouter()
_service = TrustBoundaryService()


def _check_enabled(tenant_id: str = "default") -> None:
    if not AGENT_FACTORY_ENABLED.is_enabled(tenant_id):
        raise HTTPException(status_code=403, detail="Agent Factory is disabled")
    if not AGENT_FACTORY_TRUST_ENABLED.is_enabled(tenant_id):
        raise HTTPException(status_code=403, detail="Trust boundary is disabled")


@router.post("/evaluate", response_model=dict)
async def evaluate_content(req: TrustBoundaryRequest) -> dict[str, Any]:
    try:
        _check_enabled(req.tenant_id)
        return _service.evaluate(req).model_dump(mode="json")
    except AgentFactoryError as exc:
        raise HTTPException(status_code=exc.details.get("http_status", 400), detail=str(exc))
