"""resource_management module — thin router layer.

All business logic lives in
``common_lib.modules.resource_forecasting.service.ResourceForecastingService``.
This module contains only the FastAPI routers (per be-rules-boundary).

Endpoints (all gated by the ``resource_forecasting.enabled`` master flag,
fail-closed, OFF by default):
  - ``POST /budget/set``       → set_token_budget
  - ``GET  /budget/{budget_id}`` → get_token_budget
  - ``POST /budget/check``     → check_budget
  - ``POST /admit``            → admit_work
  - ``POST /route-model``      → route_model
  - ``POST /simulate``         → simulate_execution
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Path

from common_lib.modules.integration.ports.observability.observability_port import (
    get_logger,
)
from common_lib.modules.resource_forecasting.errors import (
    AdmissionDeniedError,
    BudgetExceededError,
    ResourceForecastingError,
    RoutingError,
    SimulationError,
)
from common_lib.modules.resource_forecasting.feature_flags import (
    RESOURCE_FORECASTING_ENABLED,
    is_enabled,
)
from common_lib.modules.resource_forecasting.schemas import (
    AdmitWorkRequest,
    AdmitWorkResult,
    RouteModelRequest,
    RouteModelResult,
    SimulateExecutionRequest,
    SimulateExecutionResult,
    TokenBudgetCheckRequest,
    TokenBudgetCheckResult,
    TokenBudgetCreate,
    TokenBudgetRead,
)
from common_lib.modules.resource_forecasting.service import ResourceForecastingService

logger = get_logger(__name__)

router = APIRouter(prefix="/api/v1/resource-management", tags=["resource_management"])


def _require_enabled() -> None:
    """Fail-closed feature flag check (rule 13).

    Raises HTTP 403 when the master ``resource_forecasting.enabled`` flag
    is OFF (the production default). This is the entry-point check.
    """
    if not is_enabled(RESOURCE_FORECASTING_ENABLED):
        logger.info(
            "resource_management.request.rejected",
            extra={
                "service": "resource_management",
                "event": "resource_management.request.rejected",
                "reason": "feature_flag_disabled",
                "flag": "resource_forecasting.enabled",
            },
        )
        raise HTTPException(
            status_code=403,
            detail=(
                "resource_management is disabled: feature flag "
                "resource_forecasting.enabled is OFF"
            ),
        )


@router.post(
    "/budget/set",
    response_model=TokenBudgetRead,
    summary="Set or update a hierarchical token budget.",
    description=(
        "Create or upsert a ``TokenBudget`` row (level, scope_type, scope_id). "
        "Gated by ``resource_forecasting.token_budgets`` inside the service."
    ),
)
def set_budget(payload: TokenBudgetCreate) -> TokenBudgetRead:
    """Thin delegate for ``ResourceForecastingService.set_token_budget``."""
    _require_enabled()
    logger.info(
        "resource_management.set_budget.started",
        extra={
            "service": "resource_management",
            "event": "resource_management.set_budget.started",
            "args_keys": [
                "level",
                "scope_type",
                "scope_id",
                "limit_tokens",
                "tenant_id",
            ],
        },
    )
    service = ResourceForecastingService()
    try:
        result = service.set_token_budget(
            level=payload.level,
            scope_type=payload.scope_type,
            scope_id=payload.scope_id,
            limit_tokens=payload.limit_tokens,
            tenant_id=payload.tenant_id,
            parent_id=payload.parent_id,
            alert_threshold_pct=payload.alert_threshold_pct,
            is_active=payload.is_active,
            expires_at=payload.expires_at,
        )
        logger.info(
            "resource_management.set_budget.completed",
            extra={
                "service": "resource_management",
                "event": "resource_management.set_budget.completed",
                "budget_id": result.id,
                "status": "success",
            },
        )
        return result
    except BudgetExceededError as exc:
        raise HTTPException(status_code=409, detail=exc.message) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except ResourceForecastingError as exc:
        logger.error(
            "resource_management.set_budget.failed",
            extra={
                "service": "resource_management",
                "event": "resource_management.set_budget.failed",
                "error_class": exc.__class__.__name__,
                "error_message": exc.message,
                "status": "failure",
            },
        )
        raise HTTPException(status_code=500, detail=exc.message) from exc


@router.get(
    "/budget/{budget_id}",
    response_model=TokenBudgetRead,
    summary="Get a token budget by id.",
    description=(
        "Look up a token budget row. Delegates to "
        "``ResourceForecastingService.get_token_budget`` using the path "
        "parameter as the budget scope id."
    ),
)
def get_budget(
    budget_id: str = Path(..., description="The budget id."),
) -> TokenBudgetRead:
    """Thin delegate for ``ResourceForecastingService.get_token_budget``."""
    _require_enabled()
    logger.info(
        "resource_management.get_budget.started",
        extra={
            "service": "resource_management",
            "event": "resource_management.get_budget.started",
            "args_keys": ["budget_id"],
        },
    )
    service = ResourceForecastingService()
    try:
        result = service.get_token_budget(
            level="agent",
            scope_type="",
            scope_id=budget_id,
            tenant_id="",
        )
        if result is None:
            logger.info(
                "resource_management.get_budget.not_found",
                extra={
                    "service": "resource_management",
                    "event": "resource_management.get_budget.not_found",
                    "budget_id": budget_id,
                },
            )
            raise HTTPException(status_code=404, detail=f"budget {budget_id} not found")
        logger.info(
            "resource_management.get_budget.completed",
            extra={
                "service": "resource_management",
                "event": "resource_management.get_budget.completed",
                "budget_id": result.id,
                "status": "success",
            },
        )
        return result
    except ResourceForecastingError as exc:
        logger.error(
            "resource_management.get_budget.failed",
            extra={
                "service": "resource_management",
                "event": "resource_management.get_budget.failed",
                "budget_id": budget_id,
                "error_class": exc.__class__.__name__,
                "error_message": exc.message,
                "status": "failure",
            },
        )
        raise HTTPException(status_code=500, detail=exc.message) from exc


@router.post(
    "/budget/check",
    response_model=TokenBudgetCheckResult,
    summary="Check whether a token budget allows the requested spend.",
    description=(
        "Walk the ancestor chain of budgets to verify sufficient remaining "
        "tokens. Gated by ``resource_forecasting.token_budgets``."
    ),
)
def check_budget(payload: TokenBudgetCheckRequest) -> TokenBudgetCheckResult:
    """Thin delegate for ``ResourceForecastingService.check_budget``."""
    _require_enabled()
    logger.info(
        "resource_management.check_budget.started",
        extra={
            "service": "resource_management",
            "event": "resource_management.check_budget.started",
            "args_keys": [
                "session_id",
                "agent_id",
                "tenant_id",
                "requested_tokens",
            ],
        },
    )
    service = ResourceForecastingService()
    try:
        result = service.check_budget(payload)
        logger.info(
            "resource_management.check_budget.completed",
            extra={
                "service": "resource_management",
                "event": "resource_management.check_budget.completed",
                "allowed": result.allowed,
                "remaining_tokens": result.remaining_tokens,
                "status": "success",
            },
        )
        return result
    except BudgetExceededError as exc:
        raise HTTPException(status_code=409, detail=exc.message) from exc
    except ResourceForecastingError as exc:
        logger.error(
            "resource_management.check_budget.failed",
            extra={
                "service": "resource_management",
                "event": "resource_management.check_budget.failed",
                "error_class": exc.__class__.__name__,
                "error_message": exc.message,
                "status": "failure",
            },
        )
        raise HTTPException(status_code=500, detail=exc.message) from exc


@router.post(
    "/admit",
    response_model=AdmitWorkResult,
    summary="Admission control: accept / reject / defer / downscale work.",
    description=(
        "Check the token budget for the requested work and return an "
        "admission decision. Gated by ``resource_forecasting.admission_control``."
    ),
)
def admit(payload: AdmitWorkRequest) -> AdmitWorkResult:
    """Thin delegate for ``ResourceForecastingService.admit_work``."""
    _require_enabled()
    logger.info(
        "resource_management.admit.started",
        extra={
            "service": "resource_management",
            "event": "resource_management.admit.started",
            "args_keys": [
                "session_id",
                "agent_id",
                "requested_tokens",
            ],
        },
    )
    service = ResourceForecastingService()
    try:
        result = service.admit_work(payload)
        logger.info(
            "resource_management.admit.completed",
            extra={
                "service": "resource_management",
                "event": "resource_management.admit.completed",
                "action": result.action,
                "granted_tokens": result.granted_tokens,
                "status": "success",
            },
        )
        return result
    except AdmissionDeniedError as exc:
        raise HTTPException(status_code=403, detail=exc.message) from exc
    except ResourceForecastingError as exc:
        logger.error(
            "resource_management.admit.failed",
            extra={
                "service": "resource_management",
                "event": "resource_management.admit.failed",
                "error_class": exc.__class__.__name__,
                "error_message": exc.message,
                "status": "failure",
            },
        )
        raise HTTPException(status_code=500, detail=exc.message) from exc


@router.post(
    "/route-model",
    response_model=RouteModelResult,
    summary="Select a model via cheap-first cascade / strong-model escalation / fallback.",
    description=(
        "Pick the first candidate model in the chain that satisfies cost/"
        "quality constraints. Gated by ``resource_forecasting.model_routing``."
    ),
)
def route_model(payload: RouteModelRequest) -> RouteModelResult:
    """Thin delegate for ``ResourceForecastingService.route_model``."""
    _require_enabled()
    logger.info(
        "resource_management.route_model.started",
        extra={
            "service": "resource_management",
            "event": "resource_management.route_model.started",
            "args_keys": ["task_class", "tenant_id"],
        },
    )
    service = ResourceForecastingService()
    try:
        result = service.route_model(payload)
        logger.info(
            "resource_management.route_model.completed",
            extra={
                "service": "resource_management",
                "event": "resource_management.route_model.completed",
                "model": result.model,
                "status": "success",
            },
        )
        return result
    except RoutingError as exc:
        raise HTTPException(status_code=404, detail=exc.message) from exc
    except ResourceForecastingError as exc:
        logger.error(
            "resource_management.route_model.failed",
            extra={
                "service": "resource_management",
                "event": "resource_management.route_model.failed",
                "error_class": exc.__class__.__name__,
                "error_message": exc.message,
                "status": "failure",
            },
        )
        raise HTTPException(status_code=500, detail=exc.message) from exc


@router.post(
    "/simulate",
    response_model=SimulateExecutionResult,
    summary="Run a digital-twin / what-if execution simulation.",
    description=(
        "Replay a candidate plan against historical usage profiles to predict "
        "token spend, latency, and tool calls. Gated by "
        "``resource_forecasting.simulation``."
    ),
)
def simulate(payload: SimulateExecutionRequest) -> SimulateExecutionResult:
    """Thin delegate for ``ResourceForecastingService.simulate_execution``."""
    _require_enabled()
    logger.info(
        "resource_management.simulate.started",
        extra={
            "service": "resource_management",
            "event": "resource_management.simulate.started",
            "args_keys": ["session_id", "agent_id"],
        },
    )
    service = ResourceForecastingService()
    try:
        result = service.simulate_execution(payload)
        logger.info(
            "resource_management.simulate.completed",
            extra={
                "service": "resource_management",
                "event": "resource_management.simulate.completed",
                "simulation_id": result.simulation_id,
                "status": "success",
            },
        )
        return result
    except SimulationError as exc:
        raise HTTPException(status_code=500, detail=exc.message) from exc
    except ResourceForecastingError as exc:
        logger.error(
            "resource_management.simulate.failed",
            extra={
                "service": "resource_management",
                "event": "resource_management.simulate.failed",
                "error_class": exc.__class__.__name__,
                "error_message": exc.message,
                "status": "failure",
            },
        )
        raise HTTPException(status_code=500, detail=exc.message) from exc


__all__ = ["router"]
