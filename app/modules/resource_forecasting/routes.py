"""Resource Forecasting — REST API routes.

Mounted at /api/v1/resource-forecasting. All business logic delegates to
common_lib.modules.resource_forecasting (thin-router convention, rule 07).
Feature-gated by ``resource_forecasting.enabled`` (OFF by default, fail-closed,
rule 13); each endpoint additionally requires its sub-flag.

Endpoints:
    POST   /token-budgets              -> set_token_budget
    GET    /token-budgets/{budget_id}  -> get_token_budget
    POST   /budgets/{budget_id}/check  -> check_budget
    POST   /model-route                -> route_model
    POST   /model-route/escalate       -> route_model (escalation path)
    POST   /adaptive-compute           -> select_reasoning_strategy
    POST   /simulate                   -> simulate_execution
    POST   /admission-decision         -> admit_work
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException

from common_lib.modules.resource_forecasting.errors import (
    AdmissionDeniedError,
    BudgetExceededError,
    ResourceForecastingError,
    ResourceNotFoundError,
    RoutingError,
    SimulationError,
)
from common_lib.modules.resource_forecasting.feature_flags import (
    RESOURCE_FORECASTING_ADAPTIVE_COMPUTE,
    RESOURCE_FORECASTING_ADMISSION_CONTROL,
    RESOURCE_FORECASTING_ENABLED,
    RESOURCE_FORECASTING_MODEL_ROUTING,
    RESOURCE_FORECASTING_SIMULATION,
    RESOURCE_FORECASTING_TOKEN_BUDGETS,
    is_enabled,
    master_enabled,
)
from common_lib.modules.resource_forecasting.schemas import (
    AdmitWorkRequest,
    AdmitWorkResult,
    RouteModelRequest,
    RouteModelResult,
    SelectReasoningStrategyRequest,
    SelectReasoningStrategyResult,
    SimulateExecutionRequest,
    SimulateExecutionResult,
    TokenBudgetCheckRequest,
    TokenBudgetCheckResult,
    TokenBudgetCreate,
    TokenBudgetRead,
)
from common_lib.modules.resource_forecasting.service import ResourceForecastingService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/resource-forecasting", tags=["resource_forecasting"])


def _service() -> ResourceForecastingService:
    return ResourceForecastingService()


def _require_master(operation: str) -> None:
    """Fail-closed master flag check (rule 13)."""
    if not master_enabled():
        raise ResourceForecastingError(
            "resource forecasting is disabled",
            details={"flag": RESOURCE_FORECASTING_ENABLED, "operation": operation},
        )


def _require_subflag(flag_name: str, operation: str) -> None:
    """Require master flag + sub-flag (rule 13). ``is_enabled`` is fail-closed."""
    _require_master(operation)
    if not is_enabled(flag_name):
        raise ResourceForecastingError(
            f"{flag_name} is disabled",
            details={"flag": flag_name, "operation": operation},
        )


def _translate_error(exc: Exception) -> HTTPException:
    """Map typed module exceptions to HTTP status codes (rule 10)."""
    if isinstance(exc, ResourceNotFoundError):
        return HTTPException(status_code=404, detail=exc.message)
    if isinstance(exc, BudgetExceededError):
        return HTTPException(status_code=409, detail=exc.message)
    if isinstance(exc, AdmissionDeniedError):
        return HTTPException(status_code=403, detail=exc.message)
    if isinstance(exc, RoutingError):
        return HTTPException(status_code=404, detail=exc.message)
    if isinstance(exc, SimulationError):
        return HTTPException(status_code=500, detail=exc.message)
    if isinstance(exc, ResourceForecastingError):
        return HTTPException(status_code=500, detail=exc.message)
    return HTTPException(status_code=500, detail=str(exc))


# ── Endpoints ──────────────────────────────────────────────────────────


@router.post("/token-budgets", tags=["resource_forecasting"])
def create_token_budget(req: TokenBudgetCreate) -> TokenBudgetRead:
    """Create or update a hierarchical token budget.

    Gated by ``resource_forecasting.token_budgets`` (sub-flag; master must be on).
    Delegates to :meth:`ResourceForecastingService.set_token_budget`.
    """
    _require_subflag(RESOURCE_FORECASTING_TOKEN_BUDGETS, "create_token_budget")
    try:
        return _service().set_token_budget(
            level=req.level,
            scope_type=req.scope_type,
            scope_id=req.scope_id,
            limit_tokens=req.limit_tokens,
            tenant_id=req.tenant_id,
            parent_id=req.parent_id,
            alert_threshold_pct=req.alert_threshold_pct,
            is_active=req.is_active,
            expires_at=req.expires_at,
        )
    except ResourceForecastingError as exc:
        raise _translate_error(exc) from exc


@router.get("/token-budgets/{budget_id}", tags=["resource_forecasting"])
def get_token_budget(budget_id: str) -> TokenBudgetRead:
    """Return a token budget row.

    The service looks budgets up by ``(level, scope_type, scope_id)``; the
    ``budget_id`` path parameter is treated as the ``scope_id`` at the agent
    level. Gated by ``resource_forecasting.token_budgets``.
    Delegates to :meth:`ResourceForecastingService.get_token_budget`.
    """
    _require_subflag(RESOURCE_FORECASTING_TOKEN_BUDGETS, "get_token_budget")
    try:
        result = _service().get_token_budget(
            level="agent",
            scope_type="agent",
            scope_id=budget_id,
        )
        if result is None:
            raise ResourceNotFoundError(
                f"token budget {budget_id} not found", resource_id=budget_id
            )
        return result
    except ResourceForecastingError as exc:
        raise _translate_error(exc) from exc


@router.post("/budgets/{budget_id}/check", tags=["resource_forecasting"])
def check_budget(
    budget_id: str, req: TokenBudgetCheckRequest
) -> TokenBudgetCheckResult:
    """Check whether a token budget allows the requested spend.

    Gated by ``resource_forecasting.token_budgets``.
    Delegates to :meth:`ResourceForecastingService.check_budget`.
    """
    _require_subflag(RESOURCE_FORECASTING_TOKEN_BUDGETS, "check_budget")
    try:
        return _service().check_budget(req)
    except ResourceForecastingError as exc:
        raise _translate_error(exc) from exc


@router.post("/model-route", tags=["resource_forecasting"])
def route_model(req: RouteModelRequest) -> RouteModelResult:
    """Select a model via cheap-first cascade / strong-model escalation.

    Gated by ``resource_forecasting.model_routing``.
    Delegates to :meth:`ResourceForecastingService.route_model`.
    """
    _require_subflag(RESOURCE_FORECASTING_MODEL_ROUTING, "route_model")
    try:
        return _service().route_model(req)
    except ResourceForecastingError as exc:
        raise _translate_error(exc) from exc


@router.post("/model-route/escalate", tags=["resource_forecasting"])
def escalate_model_route(req: RouteModelRequest) -> RouteModelResult:
    """Escalate to a stronger model for the given task class.

    Reuses the routing chain (which prefers stronger models on escalation).
    Gated by ``resource_forecasting.model_routing``.
    Delegates to :meth:`ResourceForecastingService.route_model`.
    """
    _require_subflag(RESOURCE_FORECASTING_MODEL_ROUTING, "escalate_model_route")
    try:
        return _service().route_model(req)
    except ResourceForecastingError as exc:
        raise _translate_error(exc) from exc


@router.post("/adaptive-compute", tags=["resource_forecasting"])
def adaptive_compute(
    req: SelectReasoningStrategyRequest,
) -> SelectReasoningStrategyResult:
    """Select a reasoning strategy (adaptive test-time compute).

    Gated by ``resource_forecasting.adaptive_compute``.
    Delegates to :meth:`ResourceForecastingService.select_reasoning_strategy`.
    """
    _require_subflag(RESOURCE_FORECASTING_ADAPTIVE_COMPUTE, "adaptive_compute")
    try:
        return _service().select_reasoning_strategy(req)
    except ResourceForecastingError as exc:
        raise _translate_error(exc) from exc


@router.post("/simulate", tags=["resource_forecasting"])
def simulate_execution(req: SimulateExecutionRequest) -> SimulateExecutionResult:
    """Run a digital-twin / what-if execution simulation.

    Gated by ``resource_forecasting.simulation``.
    Delegates to :meth:`ResourceForecastingService.simulate_execution`.
    """
    _require_subflag(RESOURCE_FORECASTING_SIMULATION, "simulate_execution")
    try:
        return _service().simulate_execution(req)
    except ResourceForecastingError as exc:
        raise _translate_error(exc) from exc


@router.post("/admission-decision", tags=["resource_forecasting"])
def admission_decision(req: AdmitWorkRequest) -> AdmitWorkResult:
    """Admission control: accept / reject / defer / downscale work.

    Gated by ``resource_forecasting.admission_control``.
    Delegates to :meth:`ResourceForecastingService.admit_work`.
    """
    _require_subflag(RESOURCE_FORECASTING_ADMISSION_CONTROL, "admission_decision")
    try:
        return _service().admit_work(req)
    except ResourceForecastingError as exc:
        raise _translate_error(exc) from exc
