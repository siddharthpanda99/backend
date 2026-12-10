"""SLO (Service Level Objective) API endpoints."""

from fastapi import APIRouter, HTTPException, Query
from typing import Optional

router = APIRouter(prefix="/slos", tags=["Monitoring SLOs"])


@router.get("", summary="List all SLOs")
async def list_slos():
    """List all registered SLOs with their configuration."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability.slos import SLOManager

    if not is_enabled("observability.slos_enabled"):
        raise HTTPException(status_code=404, detail="SLOs not enabled")

    return SLOManager.list_slos()


@router.get("/{slo_name}", summary="Get SLO status and error budget")
async def get_slo(
    slo_name: str,
):
    """Get current status and error budget for a specific SLO."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability.slos import SLOManager

    if not is_enabled("observability.slos_enabled"):
        raise HTTPException(status_code=404, detail="SLOs not enabled")

    results = SLOManager.evaluate()
    for r in results:
        if r["name"] == slo_name:
            return r

    raise HTTPException(status_code=404, detail=f"SLO {slo_name} not found")


@router.get("/{slo_name}/budget", summary="Get error budget details for an SLO")
async def get_slo_budget(slo_name: str):
    """Get detailed error budget information for an SLO."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability.slos import SLOManager

    if not is_enabled("observability.slos_enabled"):
        raise HTTPException(status_code=404, detail="SLOs not enabled")

    budget = SLOManager.get_budget(slo_name)
    if not budget:
        raise HTTPException(status_code=404, detail=f"SLO {slo_name} not found")

    return budget


@router.post("/{slo_name}/evaluate", summary="Evaluate a specific SLO")
async def evaluate_slo(slo_name: str):
    """Force evaluation of a specific SLO and return results."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability.slos import SLOManager

    if not is_enabled("observability.slos_enabled"):
        raise HTTPException(status_code=404, detail="SLOs not enabled")

    results = SLOManager.evaluate()
    for r in results:
        if r["name"] == slo_name:
            return r

    raise HTTPException(status_code=404, detail=f"SLO {slo_name} not found")


@router.post("/{slo_name}/budget-alert", summary="Create a budget alert for an SLO")
async def create_budget_alert(
    slo_name: str,
    threshold: float = Query(
        0.8, ge=0.0, le=1.0, description="Budget consumption threshold (0.0-1.0)"
    ),
    severity: str = Query(
        "warning", description="Alert severity: info, warning, critical"
    ),
):
    """Create a budget alert rule for an SLO that fires when budget consumption exceeds threshold."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability.slos import SLOManager

    if not is_enabled("observability.slos_enabled") or not is_enabled(
        "observability.alerting_enabled"
    ):
        raise HTTPException(status_code=404, detail="SLOs or alerting not enabled")

    success = SLOManager.create_budget_alert(slo_name, threshold, severity)
    if not success:
        raise HTTPException(status_code=404, detail=f"SLO {slo_name} not found")

    return {
        "slo_name": slo_name,
        "threshold": threshold,
        "severity": severity,
        "created": True,
    }


@router.get("/deployment-freeze", summary="Check if deployments should be frozen")
async def check_deployment_freeze(
    slo_name: Optional[str] = Query(
        None, description="Specific SLO to check, or all if omitted"
    ),
):
    """Check if deployments should be frozen due to exhausted error budgets."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability.slos import SLOManager

    if not is_enabled("observability.slos_enabled"):
        raise HTTPException(status_code=404, detail="SLOs not enabled")

    frozen = SLOManager.is_deployment_frozen(slo_name)
    return {"deployment_frozen": frozen, "checked_slo": slo_name}
