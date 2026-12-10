"""Alerting API endpoints."""

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel
from typing import Optional, List

router = APIRouter(prefix="/alerts", tags=["Monitoring Alerts"])


class AlertRuleCreate(BaseModel):
    """Request model for creating an alert rule."""

    name: str
    metric: str
    condition: str  # gt, lt, eq, gte, lte
    threshold: float
    duration_seconds: float = 60
    severity: str = "warning"  # info, warning, critical
    enabled: bool = True
    notification_channels: List[str] = ["log"]
    service_name: Optional[str] = None


class AlertRuleResponse(BaseModel):
    """Response model for alert rule."""

    name: str
    metric: str
    condition: str
    threshold: float
    duration_seconds: float
    severity: str
    enabled: bool
    notification_channels: List[str]
    service_name: Optional[str] = None


class AlertResponse(BaseModel):
    """Response model for active alert."""

    rule_name: str
    metric: str
    current_value: float
    threshold: float
    severity: str
    triggered_at: str
    message: str
    trace_id: Optional[str] = None


@router.get("", summary="Get all alert rules")
async def list_alert_rules():
    """List all configured alert rules."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability import get_observability

    if not is_enabled("observability.alerting_enabled"):
        raise HTTPException(status_code=404, detail="Alerting not enabled")

    obs = get_observability()
    rules = []
    for rule in obs._alert_rules:
        rules.append(
            AlertRuleResponse(
                name=rule.name,
                metric=rule.metric,
                condition=rule.condition,
                threshold=rule.threshold,
                duration_seconds=rule.duration_seconds,
                severity=rule.severity,
                enabled=rule.enabled,
                notification_channels=rule.notification_channels,
                service_name=rule.service_name,
            )
        )
    return rules


@router.post("", summary="Create an alert rule", response_model=AlertRuleResponse)
async def create_alert_rule(rule: AlertRuleCreate):
    """Create a new alert rule."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability import get_observability, AlertRule

    if not is_enabled("observability.alerting_enabled"):
        raise HTTPException(status_code=404, detail="Alerting not enabled")

    obs = get_observability()

    alert_rule = AlertRule(
        name=rule.name,
        metric=rule.metric,
        condition=rule.condition,
        threshold=rule.threshold,
        duration_seconds=rule.duration_seconds,
        severity=rule.severity,
        enabled=rule.enabled,
        notification_channels=rule.notification_channels,
        service_name=rule.service_name,
    )
    obs.add_alert_rule(alert_rule)

    return AlertRuleResponse(
        name=alert_rule.name,
        metric=alert_rule.metric,
        condition=alert_rule.condition,
        threshold=alert_rule.threshold,
        duration_seconds=alert_rule.duration_seconds,
        severity=alert_rule.severity,
        enabled=alert_rule.enabled,
        notification_channels=alert_rule.notification_channels,
        service_name=alert_rule.service_name,
    )


@router.get("/active", summary="Get currently active alerts")
async def get_active_alerts():
    """Get all currently active (triggered) alerts."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability import get_observability

    if not is_enabled("observability.alerting_enabled"):
        raise HTTPException(status_code=404, detail="Alerting not enabled")

    obs = get_observability()
    alerts = obs.get_active_alerts()

    return [
        AlertResponse(
            rule_name=a.rule_name,
            metric=a.metric,
            current_value=a.current_value,
            threshold=a.threshold,
            severity=a.severity,
            triggered_at=a.triggered_at,
            message=a.message,
            trace_id=a.trace_id,
        )
        for a in alerts
    ]


@router.post("/evaluate", summary="Evaluate all alert rules")
async def evaluate_alerts():
    """Manually trigger evaluation of all alert rules."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability import get_observability

    if not is_enabled("observability.alerting_enabled"):
        raise HTTPException(status_code=404, detail="Alerting not enabled")

    obs = get_observability()
    alerts = obs.evaluate_alerts()

    return {
        "alerts_triggered": len(alerts),
        "alerts": [
            AlertResponse(
                rule_name=a.rule_name,
                metric=a.metric,
                current_value=a.current_value,
                threshold=a.threshold,
                severity=a.severity,
                triggered_at=a.triggered_at,
                message=a.message,
                trace_id=a.trace_id,
            )
            for a in alerts
        ],
    }


@router.delete("/{rule_name}", summary="Delete an alert rule")
async def delete_alert_rule(rule_name: str):
    """Delete an alert rule by name."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability import get_observability

    if not is_enabled("observability.alerting_enabled"):
        raise HTTPException(status_code=404, detail="Alerting not enabled")

    obs = get_observability()
    initial_count = len(obs._alert_rules)
    obs._alert_rules = [r for r in obs._alert_rules if r.name != rule_name]

    if len(obs._alert_rules) == initial_count:
        raise HTTPException(status_code=404, detail=f"Alert rule {rule_name} not found")

    return {"deleted": True, "rule_name": rule_name}
