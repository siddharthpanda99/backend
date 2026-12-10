"""Metrics API endpoints."""

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel
from typing import Optional

router = APIRouter(prefix="/metrics", tags=["Monitoring Metrics"])


class MetricResponse(BaseModel):
    """Response model for metric values."""

    name: str
    value: float
    labels: Optional[dict] = None
    service_name: Optional[str] = None


class AllMetricsResponse(BaseModel):
    """Response model for all metrics."""

    counters: dict
    gauges: dict
    histograms: dict
    summaries: dict
    alerts: list
    uptime_seconds: float
    synthetic: dict


@router.get("", summary="Get all metrics", response_model=AllMetricsResponse)
async def get_all_metrics():
    """Get all metrics grouped by service name."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability import get_observability

    if not is_enabled("observability.metrics_enabled"):
        raise HTTPException(status_code=404, detail="Metrics not enabled")

    obs = get_observability()
    return obs.get_all_metrics()


@router.get("/{metric_name}", summary="Get a specific metric")
async def get_metric(
    metric_name: str,
    service_name: Optional[str] = Query(
        None, description="Service name for metric scoping"
    ),
    metric_type: Optional[str] = Query(
        "gauge", description="Metric type: counter, gauge, histogram, summary"
    ),
):
    """Get a specific metric value by name."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability import get_observability

    if not is_enabled("observability.metrics_enabled"):
        raise HTTPException(status_code=404, detail="Metrics not enabled")

    obs = get_observability()

    if metric_type == "counter":
        value = obs.get_counter(metric_name, service_name=service_name)
    elif metric_type == "gauge":
        value = obs.get_gauge(metric_name, service_name=service_name)
    elif metric_type == "histogram":
        stats = obs.get_histogram_stats(metric_name, service_name=service_name)
        return {
            "metric_name": metric_name,
            "service_name": service_name,
            "stats": stats,
        }
    elif metric_type == "summary":
        stats = obs.get_summary_stats(metric_name, service_name=service_name)
        return {
            "metric_name": metric_name,
            "service_name": service_name,
            "stats": stats,
        }
    else:
        raise HTTPException(
            status_code=400, detail=f"Unknown metric type: {metric_type}"
        )

    return MetricResponse(
        name=metric_name,
        value=value,
        service_name=service_name,
    )


@router.get("/prometheus", summary="Export metrics in Prometheus format")
async def export_prometheus():
    """Export all metrics in Prometheus text format."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability import get_observability
    from fastapi.responses import PlainTextResponse

    if not is_enabled("observability.metrics_enabled"):
        raise HTTPException(status_code=404, detail="Metrics not enabled")

    obs = get_observability()
    return PlainTextResponse(obs.export_prometheus(), media_type="text/plain")
