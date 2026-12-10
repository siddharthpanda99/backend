"""Health check endpoint for monitoring."""

from fastapi import APIRouter, HTTPException

router = APIRouter(prefix="/health", tags=["Monitoring Health"])


@router.get("", summary="Monitoring health status")
async def monitoring_health():
    """Check if monitoring/observability is healthy and enabled."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability import get_observability

    # Check if observability flags are enabled
    metrics_enabled = is_enabled("observability.metrics_enabled")
    tracing_enabled = is_enabled("observability.tracing_enabled")
    slos_enabled = is_enabled("observability.slos_enabled")
    alerting_enabled = is_enabled("observability.alerting_enabled")

    obs = get_observability()
    uptime = obs._start_time if hasattr(obs, "_start_time") else None

    return {
        "status": "healthy",
        "monitoring": {
            "metrics_enabled": metrics_enabled,
            "tracing_enabled": tracing_enabled,
            "slos_enabled": slos_enabled,
            "alerting_enabled": alerting_enabled,
        },
        "uptime_seconds": uptime,
    }


@router.get("/ready", summary="Monitoring readiness check")
async def monitoring_ready():
    """Check if monitoring is ready to serve requests."""
    from common_lib.modules.observability.flags import is_enabled

    # At minimum, metrics should be enabled for readiness
    if not is_enabled("observability.metrics_enabled"):
        raise HTTPException(
            status_code=503, detail="Monitoring not ready: metrics disabled"
        )

    return {"ready": True}
