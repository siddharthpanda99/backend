"""Monitoring API router registration."""

from fastapi import APIRouter

from . import metrics, traces, slos, alerts, health, logs, infrastructure, dashboards

router = APIRouter(prefix="/monitoring", tags=["Monitoring"])

# Include sub-routers
router.include_router(metrics.router)
router.include_router(traces.router)
router.include_router(slos.router)
router.include_router(alerts.router)
router.include_router(health.router)
router.include_router(logs.router)
router.include_router(infrastructure.router)
router.include_router(dashboards.router)
