"""Resource accounting routes for Agent Factory."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.modules.auth.dependencies import require_tenant
from common_lib.modules.agent_factory.agents.runtime_exceptions import (
    RuntimeAdapterUnavailableError,
    UnknownRuntimeProviderError,
)
from common_lib.modules.agent_factory.db import get_agent_factory_engine
from common_lib.modules.agent_factory.exceptions import (
    AgentFactoryError,
    BudgetExceededError,
    ConflictError,
    FeatureDisabledError,
    InvalidArgumentError,
    ResourceExhaustedError,
    ResourceNotFoundError,
)
from common_lib.modules.agent_factory.feature_flags import (
    AGENT_FACTORY_RESOURCES_ENABLED,
)
from common_lib.modules.agent_factory.resources.broker import ModelBroker
from common_lib.modules.agent_factory.resources.models import (
    AllocationPolicy,
    BudgetCreate,
    BudgetLevel,
    BudgetPeriod,
    BudgetUpdate,
    ModelProfileCreate,
    ModelRoutingPolicyCreate,
    ResourceLimitCreate,
    ResourceType,
)
from common_lib.modules.agent_factory.resources.service import ResourceAccountingService

router = APIRouter()


def _check_enabled(tenant_id: str = "default") -> None:
    if not AGENT_FACTORY_RESOURCES_ENABLED.is_enabled(tenant_id):
        raise HTTPException(status_code=403, detail="Resource accounting is disabled")


def get_model_broker() -> ModelBroker:
    """Resolve the broker per request so callers/tests can override the engine."""
    return ModelBroker(engine=get_agent_factory_engine())


def get_resource_service() -> ResourceAccountingService:
    """Resolve the accounting service per request (overridable in tests)."""
    return ResourceAccountingService(engine=get_agent_factory_engine())


def _ensure_tenant(requested: str, authenticated: str) -> str:
    """Reject cross-tenant access before any broker operation runs."""
    if requested != authenticated:
        raise HTTPException(
            status_code=403,
            detail=(
                f"Cross-tenant access denied: authenticated tenant {authenticated!r} "
                f"does not match requested tenant {requested!r}"
            ),
        )
    return requested


def _handle_error(exc: Exception) -> HTTPException:
    if isinstance(exc, (RuntimeAdapterUnavailableError, UnknownRuntimeProviderError)):
        return HTTPException(status_code=503, detail=str(exc))
    if isinstance(exc, FeatureDisabledError):
        return HTTPException(status_code=403, detail=str(exc))
    if isinstance(exc, ResourceNotFoundError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, InvalidArgumentError):
        return HTTPException(status_code=400, detail=str(exc))
    if isinstance(exc, BudgetExceededError):
        return HTTPException(status_code=402, detail=str(exc))
    if isinstance(exc, ConflictError):
        return HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, ResourceExhaustedError):
        return HTTPException(status_code=429, detail=str(exc))
    return HTTPException(status_code=500, detail=str(exc))


class BudgetCreateRequest(BaseModel):
    name: str
    level: str  # tenant, project, mission, convoy, formula, agent, session
    scope_id: str
    limit_usd: float | None = None
    limit_tokens: int | None = None
    limit_runtime_seconds: int | None = None
    limit_concurrent_agents: int | None = None
    limit_concurrent_sessions: int | None = None
    period: str = "monthly"  # daily, weekly, monthly, quarterly
    alert_threshold: float = 0.8
    tenant_id: str = "default"


class BudgetUpdateRequest(BaseModel):
    limit_usd: float | None = None
    limit_tokens: int | None = None
    limit_runtime_seconds: int | None = None
    limit_concurrent_agents: int | None = None
    limit_concurrent_sessions: int | None = None
    alert_threshold: float | None = None
    is_active: bool | None = None


class ResourceLimitCreateRequest(BaseModel):
    name: str
    resource_type: str  # gpu, vram, ram, cpu, model, custom
    total_available: float
    unit: str
    allocation_policy: str = "fair_share"  # fair_share, priority, reserved
    tenant_id: str = "default"


class ResourceAllocationRequest(BaseModel):
    resource_id: str
    agent_id: str | None = None
    session_id: str | None = None
    amount: float
    priority: int = 5
    tenant_id: str = "default"


@router.post("/budgets", response_model=dict)
async def create_budget(
    req: BudgetCreateRequest,
    authenticated_tenant: str = Depends(require_tenant),
    service: ResourceAccountingService = Depends(get_resource_service),
) -> dict[str, Any]:
    """Create a budget."""
    try:
        _ensure_tenant(req.tenant_id, authenticated_tenant)
        _check_enabled(req.tenant_id)
        budget = service.create_budget(
            BudgetCreate(
                name=req.name,
                level=BudgetLevel(req.level),
                scope_id=req.scope_id,
                limit_usd=req.limit_usd,
                limit_tokens=req.limit_tokens,
                limit_runtime_seconds=req.limit_runtime_seconds,
                limit_concurrent_agents=req.limit_concurrent_agents,
                limit_concurrent_sessions=req.limit_concurrent_sessions,
                period=BudgetPeriod(req.period),
                alert_threshold=req.alert_threshold,
            ),
            req.tenant_id,
        )
        return budget.model_dump(mode="json")
    except AgentFactoryError as exc:
        raise _handle_error(exc) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/budgets/{budget_id}", response_model=dict)
async def get_budget(
    budget_id: UUID,
    tenant_id: str = "default",
    authenticated_tenant: str = Depends(require_tenant),
    service: ResourceAccountingService = Depends(get_resource_service),
) -> dict[str, Any]:
    """Get a budget."""
    try:
        _ensure_tenant(tenant_id, authenticated_tenant)
        _check_enabled(tenant_id)
        return service.get_budget(budget_id, tenant_id).model_dump(mode="json")
    except AgentFactoryError as exc:
        raise _handle_error(exc) from exc


@router.get("/budgets", response_model=dict)
async def list_budgets(
    level: str | None = None,
    scope_id: str | None = None,
    is_active: bool | None = None,
    limit: int = 50,
    offset: int = 0,
    tenant_id: str = "default",
    authenticated_tenant: str = Depends(require_tenant),
    service: ResourceAccountingService = Depends(get_resource_service),
) -> dict[str, Any]:
    """List budgets."""
    try:
        _ensure_tenant(tenant_id, authenticated_tenant)
        _check_enabled(tenant_id)
        budgets = service.list_budgets(
            tenant_id=tenant_id,
            level=level,
            scope_id=scope_id,
            is_active=is_active,
            limit=limit,
            offset=offset,
        )
        return {
            "items": [b.model_dump(mode="json") for b in budgets],
            "count": len(budgets),
        }
    except AgentFactoryError as exc:
        raise _handle_error(exc) from exc


@router.patch("/budgets/{budget_id}", response_model=dict)
async def update_budget(
    budget_id: UUID,
    req: BudgetUpdateRequest,
    tenant_id: str = "default",
    authenticated_tenant: str = Depends(require_tenant),
    service: ResourceAccountingService = Depends(get_resource_service),
) -> dict[str, Any]:
    """Update a budget."""
    try:
        _ensure_tenant(tenant_id, authenticated_tenant)
        _check_enabled(tenant_id)
        updated = service.update_budget(
            budget_id,
            BudgetUpdate(**req.model_dump(exclude_unset=True)),
            tenant_id,
        )
        return updated.model_dump(mode="json")
    except AgentFactoryError as exc:
        raise _handle_error(exc) from exc


@router.delete("/budgets/{budget_id}", response_model=dict)
async def delete_budget(
    budget_id: UUID,
    tenant_id: str = "default",
    authenticated_tenant: str = Depends(require_tenant),
    service: ResourceAccountingService = Depends(get_resource_service),
) -> dict[str, Any]:
    """Delete a budget."""
    try:
        _ensure_tenant(tenant_id, authenticated_tenant)
        _check_enabled(tenant_id)
        service.delete_budget(budget_id, tenant_id)
        return {"success": True}
    except AgentFactoryError as exc:
        raise _handle_error(exc) from exc


@router.get("/budgets/{budget_id}/utilization", response_model=dict)
async def get_budget_utilization(
    budget_id: UUID,
    tenant_id: str = "default",
    authenticated_tenant: str = Depends(require_tenant),
    service: ResourceAccountingService = Depends(get_resource_service),
) -> dict[str, Any]:
    """Get budget utilization percentages."""
    try:
        _ensure_tenant(tenant_id, authenticated_tenant)
        _check_enabled(tenant_id)
        return service.get_budget_utilization(budget_id, tenant_id)
    except AgentFactoryError as exc:
        raise _handle_error(exc) from exc


@router.get("/usage", response_model=dict)
async def get_resource_usage(
    mission_id: str | None = None,
    convoy_id: str | None = None,
    agent_id: str | None = None,
    period_start: str | None = None,
    period_end: str | None = None,
    tenant_id: str = "default",
    authenticated_tenant: str = Depends(require_tenant),
    service: ResourceAccountingService = Depends(get_resource_service),
) -> dict[str, Any]:
    """Get resource usage analytics."""
    try:
        _ensure_tenant(tenant_id, authenticated_tenant)
        _check_enabled(tenant_id)
        usage = service.get_usage(
            mission_id=UUID(mission_id) if mission_id else None,
            convoy_id=UUID(convoy_id) if convoy_id else None,
            agent_id=UUID(agent_id) if agent_id else None,
            period_start=period_start,
            period_end=period_end,
            tenant_id=tenant_id,
        )
        return usage.model_dump(mode="json")
    except AgentFactoryError as exc:
        raise _handle_error(exc) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/limits", response_model=dict)
async def get_resource_limits(
    tenant_id: str = "default",
    authenticated_tenant: str = Depends(require_tenant),
    service: ResourceAccountingService = Depends(get_resource_service),
) -> dict[str, Any]:
    """Get current resource limits and availability."""
    try:
        _ensure_tenant(tenant_id, authenticated_tenant)
        _check_enabled(tenant_id)
        return {"limits": service.get_resource_limits(tenant_id)}
    except AgentFactoryError as exc:
        raise _handle_error(exc) from exc


@router.post("/resource-limits", response_model=dict)
async def create_resource_limit(
    req: ResourceLimitCreateRequest,
    authenticated_tenant: str = Depends(require_tenant),
    service: ResourceAccountingService = Depends(get_resource_service),
) -> dict[str, Any]:
    """Create a resource limit."""
    try:
        _ensure_tenant(req.tenant_id, authenticated_tenant)
        _check_enabled(req.tenant_id)
        limit = service.create_resource_limit(
            ResourceLimitCreate(
                name=req.name,
                resource_type=ResourceType(req.resource_type),
                total_available=req.total_available,
                unit=req.unit,
                allocation_policy=AllocationPolicy(req.allocation_policy),
            ),
            req.tenant_id,
        )
        return limit.model_dump(mode="json")
    except AgentFactoryError as exc:
        raise _handle_error(exc) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/resource-limits", response_model=dict)
async def list_resource_limits(
    resource_type: str | None = None,
    is_active: bool | None = None,
    limit: int = 50,
    offset: int = 0,
    tenant_id: str = "default",
    authenticated_tenant: str = Depends(require_tenant),
    service: ResourceAccountingService = Depends(get_resource_service),
) -> dict[str, Any]:
    """List resource limits."""
    try:
        _ensure_tenant(tenant_id, authenticated_tenant)
        _check_enabled(tenant_id)
        limits = service.list_resource_limits(
            tenant_id=tenant_id,
            resource_type=resource_type,
            is_active=is_active,
            limit=limit,
            offset=offset,
        )
        return {
            "items": [l.model_dump(mode="json") for l in limits],
            "count": len(limits),
        }
    except AgentFactoryError as exc:
        raise _handle_error(exc) from exc


# ---------------------------------------------------------------------------
# Model broker and routing policies (NAOE §14.1–§14.3)
# ---------------------------------------------------------------------------


class ModelRouteRequest(BaseModel):
    policy: str | None = None
    strategy: str | None = None
    role: str | None = None
    capabilities: list[str] | None = None
    context_tokens: int = 0
    tenant_id: str = "default"


class ModelInvocationRequest(ModelRouteRequest):
    expected_output_tokens: int = 0
    budget_id: str | None = None
    priority: int = 0
    agent_id: str | None = None
    session_id: str | None = None
    task_id: str | None = None


class FinishInvocationRequest(BaseModel):
    status: str = "completed"
    tokens_used: int = 0
    cost_usd: float = 0.0
    error: str | None = None
    tenant_id: str = "default"


class ModelLoadStateRequest(BaseModel):
    state: str
    tenant_id: str = "default"
    execution_environment: dict[str, Any] = Field(default_factory=dict)


class SlotAcquireRequest(BaseModel):
    priority: int = 0
    timeout: float | None = 5.0
    tenant_id: str = "default"


class SlotReleaseRequest(BaseModel):
    tenant_id: str = "default"


@router.post("/models", response_model=dict)
async def register_model(
    req: ModelProfileCreate,
    authenticated_tenant: str = Depends(require_tenant),
    broker: ModelBroker = Depends(get_model_broker),
) -> dict[str, Any]:
    """Register a model or update the profile with the same name."""
    try:
        _ensure_tenant(req.tenant_id, authenticated_tenant)
        return broker.register_model(req, req.tenant_id).model_dump(mode="json")
    except AgentFactoryError as exc:
        raise _handle_error(exc) from exc


@router.get("/models", response_model=dict)
async def list_models(
    enabled_only: bool = True,
    tenant_id: str = "default",
    authenticated_tenant: str = Depends(require_tenant),
    broker: ModelBroker = Depends(get_model_broker),
) -> dict[str, Any]:
    """List registered models for a tenant."""
    try:
        _ensure_tenant(tenant_id, authenticated_tenant)
        models = broker.list_models(tenant_id, enabled_only)
        return {
            "items": [m.model_dump(mode="json") for m in models],
            "count": len(models),
        }
    except AgentFactoryError as exc:
        raise _handle_error(exc) from exc


@router.get("/models/{model_id}", response_model=dict)
async def get_model(
    model_id: str,
    tenant_id: str = "default",
    authenticated_tenant: str = Depends(require_tenant),
    broker: ModelBroker = Depends(get_model_broker),
) -> dict[str, Any]:
    """Get one model profile."""
    try:
        _ensure_tenant(tenant_id, authenticated_tenant)
        return broker.get_model(model_id, tenant_id).model_dump(mode="json")
    except AgentFactoryError as exc:
        raise _handle_error(exc) from exc


@router.patch("/models/{model_id}/load-state", response_model=dict)
async def set_model_load_state(
    model_id: str,
    req: ModelLoadStateRequest,
    authenticated_tenant: str = Depends(require_tenant),
    broker: ModelBroker = Depends(get_model_broker),
) -> dict[str, Any]:
    """Warm/unload a model through its runtime adapter and record the state."""
    try:
        _ensure_tenant(req.tenant_id, authenticated_tenant)
        return broker.set_model_load_state(
            model_id,
            req.state,
            req.tenant_id,
            execution_environment=req.execution_environment,
        ).model_dump(mode="json")
    except AgentFactoryError as exc:
        raise _handle_error(exc) from exc


@router.get("/models/{model_id}/slots", response_model=dict)
async def model_slots(
    model_id: str,
    tenant_id: str = "default",
    authenticated_tenant: str = Depends(require_tenant),
    broker: ModelBroker = Depends(get_model_broker),
) -> dict[str, Any]:
    """Inspect active/waiting physical inference slots for a model."""
    try:
        _ensure_tenant(tenant_id, authenticated_tenant)
        return broker.concurrency_status(model_id, tenant_id)
    except AgentFactoryError as exc:
        raise _handle_error(exc) from exc


@router.get("/models/{model_id}/concurrency", response_model=dict)
async def model_concurrency(
    model_id: str,
    tenant_id: str = "default",
    authenticated_tenant: str = Depends(require_tenant),
    broker: ModelBroker = Depends(get_model_broker),
) -> dict[str, Any]:
    """Inspect active/waiting physical inference slots for a model."""
    try:
        _ensure_tenant(tenant_id, authenticated_tenant)
        return broker.concurrency_status(model_id, tenant_id)
    except AgentFactoryError as exc:
        raise _handle_error(exc) from exc


@router.post("/models/{model_id}/slots/acquire", response_model=dict)
async def acquire_model_slot(
    model_id: str,
    req: SlotAcquireRequest,
    authenticated_tenant: str = Depends(require_tenant),
    broker: ModelBroker = Depends(get_model_broker),
) -> dict[str, Any]:
    """Acquire a physical inference slot; lower priority values win."""
    try:
        _ensure_tenant(req.tenant_id, authenticated_tenant)
        return broker.acquire_model_slot(
            model_id,
            priority=req.priority,
            timeout=req.timeout,
            tenant_id=req.tenant_id,
        )
    except AgentFactoryError as exc:
        raise _handle_error(exc) from exc


@router.post("/models/{model_id}/slots/release", response_model=dict)
async def release_model_slot(
    model_id: str,
    req: SlotReleaseRequest,
    authenticated_tenant: str = Depends(require_tenant),
    broker: ModelBroker = Depends(get_model_broker),
) -> dict[str, Any]:
    """Release a previously acquired physical inference slot."""
    try:
        _ensure_tenant(req.tenant_id, authenticated_tenant)
        return broker.release_model_slot(model_id, req.tenant_id)
    except AgentFactoryError as exc:
        raise _handle_error(exc) from exc


@router.post("/routing-policies", response_model=dict)
async def create_routing_policy(
    req: ModelRoutingPolicyCreate,
    authenticated_tenant: str = Depends(require_tenant),
    broker: ModelBroker = Depends(get_model_broker),
) -> dict[str, Any]:
    """Create a routing policy."""
    try:
        _ensure_tenant(req.tenant_id, authenticated_tenant)
        return broker.save_policy(req, tenant_id=req.tenant_id).model_dump(mode="json")
    except AgentFactoryError as exc:
        raise _handle_error(exc) from exc


@router.get("/routing-policies", response_model=dict)
async def list_routing_policies(
    tenant_id: str = "default",
    authenticated_tenant: str = Depends(require_tenant),
    broker: ModelBroker = Depends(get_model_broker),
) -> dict[str, Any]:
    """List routing policies ordered by priority."""
    try:
        _ensure_tenant(tenant_id, authenticated_tenant)
        policies = broker.list_policies(tenant_id)
        return {
            "items": [p.model_dump(mode="json") for p in policies],
            "count": len(policies),
        }
    except AgentFactoryError as exc:
        raise _handle_error(exc) from exc


@router.get("/routing-policies/{policy}", response_model=dict)
async def get_routing_policy(
    policy: str,
    tenant_id: str = "default",
    authenticated_tenant: str = Depends(require_tenant),
    broker: ModelBroker = Depends(get_model_broker),
) -> dict[str, Any]:
    """Get a routing policy by id or name."""
    try:
        _ensure_tenant(tenant_id, authenticated_tenant)
        return broker.get_policy(policy, tenant_id).model_dump(mode="json")
    except AgentFactoryError as exc:
        raise _handle_error(exc) from exc


@router.put("/routing-policies/{policy_id}", response_model=dict)
async def update_routing_policy(
    policy_id: str,
    req: ModelRoutingPolicyCreate,
    authenticated_tenant: str = Depends(require_tenant),
    broker: ModelBroker = Depends(get_model_broker),
) -> dict[str, Any]:
    """Replace a routing policy's definition."""
    try:
        _ensure_tenant(req.tenant_id, authenticated_tenant)
        return broker.save_policy(req, policy_id, req.tenant_id).model_dump(mode="json")
    except AgentFactoryError as exc:
        raise _handle_error(exc) from exc


@router.delete("/routing-policies/{policy}", response_model=dict)
async def delete_routing_policy(
    policy: str,
    tenant_id: str = "default",
    authenticated_tenant: str = Depends(require_tenant),
    broker: ModelBroker = Depends(get_model_broker),
) -> dict[str, Any]:
    """Delete a routing policy by id or name."""
    try:
        _ensure_tenant(tenant_id, authenticated_tenant)
        return broker.delete_policy(policy, tenant_id)
    except AgentFactoryError as exc:
        raise _handle_error(exc) from exc


@router.post("/route/select", response_model=dict)
async def select_model(
    req: ModelRouteRequest,
    authenticated_tenant: str = Depends(require_tenant),
    broker: ModelBroker = Depends(get_model_broker),
) -> dict[str, Any]:
    """Select a model for the requested constraints using a policy or strategy."""
    try:
        _ensure_tenant(req.tenant_id, authenticated_tenant)
        return broker.select_model(
            policy=req.policy,
            strategy=req.strategy,
            role=req.role,
            capabilities=req.capabilities,
            context_tokens=req.context_tokens,
            tenant_id=req.tenant_id,
        )
    except AgentFactoryError as exc:
        raise _handle_error(exc) from exc


@router.post("/invocations", response_model=dict)
async def request_model_invocation(
    req: ModelInvocationRequest,
    authenticated_tenant: str = Depends(require_tenant),
    broker: ModelBroker = Depends(get_model_broker),
) -> dict[str, Any]:
    """Select, validate, budget-check and persist a queued model invocation."""
    try:
        _ensure_tenant(req.tenant_id, authenticated_tenant)
        return broker.request_model(
            policy=req.policy,
            strategy=req.strategy,
            role=req.role,
            capabilities=req.capabilities,
            context_tokens=req.context_tokens,
            expected_output_tokens=req.expected_output_tokens,
            budget_id=req.budget_id,
            priority=req.priority,
            agent_id=req.agent_id,
            session_id=req.session_id,
            task_id=req.task_id,
            tenant_id=req.tenant_id,
        )
    except AgentFactoryError as exc:
        raise _handle_error(exc) from exc


@router.post("/invocations/{invocation_id}/finish", response_model=dict)
async def finish_model_invocation(
    invocation_id: str,
    req: FinishInvocationRequest,
    authenticated_tenant: str = Depends(require_tenant),
    broker: ModelBroker = Depends(get_model_broker),
) -> dict[str, Any]:
    """Finish an invocation and charge its budget."""
    try:
        _ensure_tenant(req.tenant_id, authenticated_tenant)
        invocation = broker.finish_invocation(
            invocation_id,
            status=req.status,
            tokens_used=req.tokens_used,
            cost_usd=req.cost_usd,
            error=req.error,
            tenant_id=req.tenant_id,
        )
        return invocation.model_dump(mode="json")
    except AgentFactoryError as exc:
        raise _handle_error(exc) from exc
