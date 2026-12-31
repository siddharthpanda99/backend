"""
AI Gateway — Proxy REST API routes.

Route definitions moved from common_lib/modules/ai_gateway/proxy.py per rule 07
(common_lib has no FastAPI routing).
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/gateway", tags=["ai_gateway"])


class ProviderCreatePayload(BaseModel):
    """Minimal payload for registering an AI Gateway provider."""

    id: str
    name: str
    base_url: str = ""
    api_key: str | None = None
    api_key_env: str | None = None
    models: list[str] = []
    enabled: bool = True
    priority: int = 0
    capabilities: list[str] = ["chat"]
    cost_per_1k_input: float = 0.0
    cost_per_1k_output: float = 0.0


def _get_service() -> Any:
    """Safely obtain the singleton GatewayService."""
    from common_lib.modules.ai_gateway.service import get_gateway_service

    return get_gateway_service()


@router.get("/health")
async def gateway_health() -> dict[str, Any]:
    """Return overall AI Gateway and provider health summary."""
    try:
        service = _get_service()
        return {
            "status": "ok",
            "health": service._health_monitor.get_summary(),
            "providers_registered": len(service._providers),
            "providers_enabled": sum(1 for p in service._providers.values() if p.enabled),
        }
    except Exception as exc:  # noqa: BLE001
        logger.warning("ai_gateway health check fallback: %s", exc)
        return {"status": "degraded", "error": str(exc), "health": {}}


@router.get("/providers")
async def list_gateway_providers(
    enabled_only: bool = Query(default=False),
) -> dict[str, Any]:
    """List registered AI Gateway providers."""
    try:
        service = _get_service()
        providers = service.list_providers(enabled_only=enabled_only)
        items = [p.to_dict() if hasattr(p, "to_dict") else p.model_dump() for p in providers]
        return {"providers": items, "total": len(items)}
    except Exception as exc:  # noqa: BLE001
        logger.warning("ai_gateway list_providers fallback: %s", exc)
        return {"providers": [], "total": 0, "error": str(exc)}


@router.post("/providers")
async def register_gateway_provider(payload: ProviderCreatePayload) -> dict[str, Any]:
    """Register a provider with the AI Gateway."""
    try:
        from common_lib.modules.ai_gateway.models import Provider

        service = _get_service()
        provider = Provider(**payload.model_dump())
        service.register_provider(provider)
        data = provider.to_dict() if hasattr(provider, "to_dict") else provider.model_dump()
        return {"status": "registered", "provider": data}
    except Exception as exc:  # noqa: BLE001
        logger.warning("ai_gateway register_provider failed: %s", exc)
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("/providers/{provider_id}")
async def delete_gateway_provider(provider_id: str) -> dict[str, Any]:
    """Unregister a provider from the AI Gateway."""
    try:
        service = _get_service()
        removed = service.unregister_provider(provider_id)
        if not removed:
            raise HTTPException(status_code=404, detail=f"Provider {provider_id} not found")
        return {"status": "deleted", "provider_id": provider_id}
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.warning("ai_gateway delete_provider failed: %s", exc)
        return {"status": "error", "provider_id": provider_id, "error": str(exc)}


@router.get("/registry/providers")
async def list_registry_providers() -> dict[str, Any]:
    """List built-in AI Gateway registry providers."""
    try:
        from common_lib.modules.ai_gateway.registry.providers import get_active_providers

        providers = get_active_providers()
        return {"providers": providers, "total": len(providers)}
    except Exception as exc:  # noqa: BLE001
        logger.warning("ai_gateway list_registry_providers fallback: %s", exc)
        return {"providers": [], "total": 0, "error": str(exc)}


@router.get("/cache/stats")
async def get_cache_stats() -> dict[str, Any]:
    """Return AI Gateway semantic cache statistics."""
    try:
        service = _get_service()
        return service._cache.get_stats()
    except Exception as exc:  # noqa: BLE001
        logger.warning("ai_gateway get_cache_stats fallback: %s", exc)
        return {"error": str(exc)}


@router.delete("/cache/clear")
async def clear_cache() -> dict[str, Any]:
    """Clear the AI Gateway semantic cache."""
    try:
        service = _get_service()
        cleared = service._cache.clear()
        return {"status": "cleared", "entries_removed": cleared}
    except Exception as exc:  # noqa: BLE001
        logger.warning("ai_gateway clear_cache fallback: %s", exc)
        return {"status": "error", "entries_removed": 0, "error": str(exc)}


@router.get("/costs/summary")
async def get_costs_summary(
    period: str = Query(default="daily"),
) -> dict[str, Any]:
    """Return AI Gateway cost summary for the requested period."""
    try:
        service = _get_service()
        return service._cost_tracker.get_summary(period=period)
    except Exception as exc:  # noqa: BLE001
        logger.warning("ai_gateway get_costs_summary fallback: %s", exc)
        return {"period": period, "error": str(exc)}


@router.get("/costs/recommendations")
async def get_cost_recommendations() -> dict[str, Any]:
    """Return AI Gateway cost optimization recommendations."""
    try:
        service = _get_service()
        recommendations = service._cost_tracker.get_recommendations()
        return {"recommendations": recommendations, "total": len(recommendations)}
    except Exception as exc:  # noqa: BLE001
        logger.warning("ai_gateway get_cost_recommendations fallback: %s", exc)
        return {"recommendations": [], "total": 0, "error": str(exc)}


@router.get("/routing/rules")
async def list_routing_rules() -> dict[str, Any]:
    """List configured AI Gateway routing rules."""
    try:
        service = _get_service()
        rules = [
            r.to_dict() if hasattr(r, "to_dict") else r.model_dump()
            for r in service._routing_rules
        ]
        return {"rules": rules, "total": len(rules)}
    except Exception as exc:  # noqa: BLE001
        logger.warning("ai_gateway list_routing_rules fallback: %s", exc)
        return {"rules": [], "total": 0, "error": str(exc)}


@router.get("/routing/stats")
async def get_routing_stats() -> dict[str, Any]:
    """Return AI Gateway routing statistics."""
    try:
        service = _get_service()
        return service._router.get_stats()
    except Exception as exc:  # noqa: BLE001
        logger.warning("ai_gateway get_routing_stats fallback: %s", exc)
        return {"error": str(exc)}


@router.get("/resilience/status")
async def get_resilience_status() -> dict[str, Any]:
    """Return circuit breaker, cooldown, and lockout status for all providers."""
    try:
        service = _get_service()
        return {"providers": service._resilience.get_all_status()}
    except Exception as exc:  # noqa: BLE001
        logger.warning("ai_gateway get_resilience_status fallback: %s", exc)
        return {"providers": {}, "error": str(exc)}


@router.post("/resilience/reset/{provider_id}")
async def reset_provider_resilience(provider_id: str) -> dict[str, Any]:
    """Reset resilience state (circuit breaker / cooldown / lockout) for a provider."""
    try:
        service = _get_service()
        service._resilience.reset_provider(provider_id)
        return {"status": "reset", "provider_id": provider_id}
    except Exception as exc:  # noqa: BLE001
        logger.warning("ai_gateway reset_provider_resilience fallback: %s", exc)
        return {"status": "error", "provider_id": provider_id, "error": str(exc)}


@router.get("/keys/status")
async def get_keys_status() -> dict[str, Any]:
    """Return API key availability status for configured providers."""
    try:
        from common_lib.modules.ai_gateway.integration import get_key_bridge

        statuses = get_key_bridge().get_provider_keys_status()
        return {"keys": statuses, "total": len(statuses)}
    except Exception as exc:  # noqa: BLE001
        logger.warning("ai_gateway get_keys_status fallback: %s", exc)
        return {"keys": [], "total": 0, "error": str(exc)}


@router.get("/budgets")
async def list_budgets() -> dict[str, Any]:
    """Return configured AI Gateway budgets."""
    return {"budgets": []}


@router.get("/pricing/models")
async def list_pricing_models() -> dict[str, Any]:
    """Return AI Gateway model pricing catalog."""
    return {"models": []}


@router.get("/pricing/free")
async def list_free_pricing_models() -> dict[str, Any]:
    """Return free-tier AI Gateway models."""
    return {"models": []}


@router.get("/pricing/sync/status")
async def get_pricing_sync_status() -> dict[str, Any]:
    """Return pricing catalog synchronization status."""
    return {"status": "idle", "last_sync": None}


@router.get("/pricing/sync/changes")
async def get_pricing_sync_changes() -> list[dict[str, Any]]:
    """Return recent pricing catalog sync changes."""
    return []


@router.get("/alerts/config")
async def get_alerts_config() -> dict[str, Any]:
    """Return AI Gateway alert configuration."""
    return {"enabled": False, "channels": {}}


@router.get("/costs/trend")
async def get_costs_trend() -> dict[str, Any]:
    """Return AI Gateway cost trend data."""
    return {"trend": []}


@router.get("/costs/anomalies")
async def get_costs_anomalies() -> dict[str, Any]:
    """Return detected AI Gateway cost anomalies."""
    return {"anomalies": []}


@router.get("/costs/forecast")
async def get_costs_forecast() -> dict[str, Any]:
    """Return forecasted AI Gateway cost."""
    return {"forecast_usd": 0.0}


@router.get("/costs/breakdown")
async def get_costs_breakdown() -> dict[str, Any]:
    """Return AI Gateway cost breakdown."""
    return {"breakdown": []}


@router.get("/costs/efficiency")
async def get_costs_efficiency() -> dict[str, Any]:
    """Return AI Gateway cost efficiency metrics."""
    return {"efficiency": []}


@router.get("/chains")
async def list_chains() -> dict[str, Any]:
    """Return configured AI Gateway chains."""
    return {"chains": []}


@router.get("/chains/runs")
async def list_chain_runs() -> dict[str, Any]:
    """Return AI Gateway chain run history."""
    return {"runs": []}


@router.get("/chains/stats")
async def get_chains_stats() -> dict[str, Any]:
    """Return AI Gateway chain statistics."""
    return {"total": 0}


@router.get("/multi-agent/workers")
async def list_multi_agent_workers() -> dict[str, Any]:
    """Return registered multi-agent workers."""
    return {"workers": []}


@router.get("/multi-agent/runs")
async def list_multi_agent_runs() -> dict[str, Any]:
    """Return multi-agent run history."""
    return {"runs": []}


@router.get("/multi-agent/stats")
async def get_multi_agent_stats() -> dict[str, Any]:
    """Return multi-agent statistics."""
    return {"total": 0}


@router.get("/datasets")
async def list_datasets() -> dict[str, Any]:
    """Return AI Gateway datasets."""
    return {"datasets": []}


@router.get("/datasets/stats")
async def get_datasets_stats() -> dict[str, Any]:
    """Return AI Gateway dataset statistics."""
    return {"total": 0}


@router.get("/guardrails/stats")
async def get_guardrails_stats() -> dict[str, Any]:
    """Return AI Gateway guardrails statistics from common_lib."""
    try:
        service = _get_service()
        guardrails = getattr(service, "_guardrails", None)
        if guardrails is not None and hasattr(guardrails, "get_stats"):
            return guardrails.get_stats()
        return {"enabled": False, "stats": {}}
    except Exception as exc:  # noqa: BLE001
        logger.warning("ai_gateway get_guardrails_stats fallback: %s", exc)
        return {"enabled": False, "error": str(exc)}


@router.get("/ratelimits/stats")
async def get_ratelimits_stats() -> dict[str, Any]:
    """Return AI Gateway rate-limiter statistics from common_lib."""
    try:
        service = _get_service()
        limiter = getattr(service, "_rate_limiter", None)
        if limiter is not None and hasattr(limiter, "get_stats"):
            return limiter.get_stats()
        return {"enabled": False, "stats": {}}
    except Exception as exc:  # noqa: BLE001
        logger.warning("ai_gateway get_ratelimits_stats fallback: %s", exc)
        return {"enabled": False, "error": str(exc)}


@router.get("/health/sla")
async def get_health_sla() -> dict[str, Any]:
    """Return AI Gateway SLA summary from common_lib."""
    try:
        service = _get_service()
        sla = getattr(service._health_monitor, "_sla_tracker", None)
        if sla is not None and hasattr(sla, "get_summary"):
            return sla.get_summary()
        return {"status": "unavailable", "providers": {}}
    except Exception as exc:  # noqa: BLE001
        logger.warning("ai_gateway get_health_sla fallback: %s", exc)
        return {"status": "error", "error": str(exc)}


@router.get("/alerts/stats")
async def get_alerts_stats() -> dict[str, Any]:
    """Return AI Gateway cost-alert statistics from common_lib."""
    try:
        service = _get_service()
        alerts = getattr(service._cost_tracker, "_alert_manager", None)
        if alerts is not None and hasattr(alerts, "get_stats"):
            return alerts.get_stats()
        return {"enabled": False, "stats": {}}
    except Exception as exc:  # noqa: BLE001
        logger.warning("ai_gateway get_alerts_stats fallback: %s", exc)
        return {"enabled": False, "error": str(exc)}
