"""Orchestration API router.

Pattern follows ``workflows/routes/index.py`` (thin router delegating to
common_lib services). All endpoints live under ``/api/v1/orchestration/``.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Body
from pydantic import BaseModel

from common_lib.modules.orchestration.agents.multi_agent import (
    MultiAgentCoordinator,
    PlannerAgent,
    ExecutorAgent,
    CriticAgent,
    AgentTask,
)
from common_lib.modules.orchestration.routing.role_router import (
    RoleRouter,
)
from common_lib.modules.orchestration.agents import GradingJudge
from common_lib.modules.orchestration.service import OrchestrationService
from common_lib.modules.orchestration.exceptions import (
    AdmissionDeniedError,
    AllocationFailedError,
    AgentNotAvailableError,
    HybridPatternError,
    MarketError,
    OrchestrationError,
    QuotaExceededError,
    SchedulingError,
    TaskNotFoundError,
)

logger = logging.getLogger(__name__)

router = APIRouter()

# ---------------------------------------------------------------------------
# Orchestration gap service — thin delegate (all business logic in common_lib)
# ---------------------------------------------------------------------------

_gap_service = OrchestrationService()


def _translate_error(exc: Exception) -> HTTPException:
    """Translate a typed orchestration error to an HTTPException."""
    if isinstance(exc, OrchestrationError):
        return HTTPException(
            status_code=exc.http_status,
            detail=exc.to_dict(),
        )
    return HTTPException(status_code=500, detail=str(exc))


# =========================================================================
# Request / Response schemas
# =========================================================================


class CoordinateRequest(BaseModel):
    user_request: str
    available_agents: List[str] = ["planner", "executor", "critic"]
    use_critic: bool = True
    context: Optional[Dict[str, Any]] = None


class TaskResponse(BaseModel):
    task_id: str
    description: str
    agent_role: str
    status: str
    result: Optional[Any] = None
    grade: Optional[str] = None


class CoordinateResponse(BaseModel):
    coordination_id: str
    status: str
    tasks: List[TaskResponse]
    duration_ms: int
    needs_revision: bool = False
    feedback: Optional[str] = None


class RouteRequest(BaseModel):
    task_description: str
    prefer_local: bool = False
    min_quality: Optional[str] = None


class RouteResponse(BaseModel):
    role: str
    confidence: float
    model: Optional[Dict[str, Any]] = None
    fallback_model: Optional[Dict[str, Any]] = None
    explanation: str
    matched_patterns: List[str] = []


# =========================================================================
# ── Multi-Agent Coordination ─────────────────────────────────────────
# =========================================================================


@router.post("/agents/coordinate", response_model=CoordinateResponse)
async def coordinate_agents(req: CoordinateRequest) -> Dict[str, Any]:
    """Execute a task through multi-agent coordination.

    Flow: Planner decomposes → Executor runs each subtask → Critic reviews.
    Supports optional GradingJudge for A–F evaluation of each task result.
    """
    try:
        gradient_judge = GradingJudge()

        planner = PlannerAgent()
        executor = ExecutorAgent()
        critic = CriticAgent(grading_judge=gradient_judge)

        coordinator = MultiAgentCoordinator(
            planner=planner,
            executor=executor,
            critic=critic,
        )

        result = await coordinator.execute(
            user_request=req.user_request,
            available_agents=req.available_agents,
            context=req.context or {},
            use_critic=req.use_critic,
        )

        tasks = []
        for task in result.tasks:
            grade = None
            if task.result and isinstance(task.result, dict):
                grade = task.result.get("grade")
            tasks.append(
                TaskResponse(
                    task_id=task.task_id or str(uuid.uuid4()),
                    description=task.description,
                    agent_role=task.agent_role,
                    status=task.status,
                    result=task.result,
                    grade=grade,
                )
            )

        needs_revision = False
        feedback = None
        if result.final_result:
            needs_revision = result.final_result.get("needs_revision", False)
            feedback = result.final_result.get("feedback")

        return {
            "coordination_id": result.coordination_id,
            "status": result.status,
            "tasks": [t.model_dump() for t in tasks],
            "duration_ms": result.duration_ms,
            "needs_revision": needs_revision,
            "feedback": feedback,
        }

    except Exception as exc:
        logger.error("Coordination failed: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail=str(exc))


# =========================================================================
# ── Role Routing ─────────────────────────────────────────────────────
# =========================================================================


@router.post("/routing/route", response_model=RouteResponse)
async def route_task(req: RouteRequest) -> Dict[str, Any]:
    """Classify a task description into a role and select the best-fit model.

    Uses pattern-based classification (no LLM call) to assign
    Explore/Plan/Build/Review roles with confidence scoring.
    """
    try:
        router_ = RoleRouter()
        result = router_.route(
            task_description=req.task_description,
            prefer_local=req.prefer_local,
            min_quality=req.min_quality,
        )

        return {
            "role": result.role.value
            if hasattr(result.role, "value")
            else str(result.role),
            "confidence": result.confidence,
            "model": {
                "id": result.model.id,
                "name": result.model.name,
                "provider": result.model.provider,
                "quality": result.model.metadata.get("quality", "good")
                if result.model.metadata
                else "good",
            }
            if result.model
            else None,
            "fallback_model": {
                "id": result.fallback_model.id,
                "name": result.fallback_model.name,
            }
            if result.fallback_model
            else None,
            "explanation": result.explanation,
        }

    except Exception as exc:
        logger.error("Routing failed: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail=str(exc))


# =========================================================================
# ── Single Scorer (NEX-P4-002) ─────────────────────────────────────────
# =========================================================================


class ScorerResolveRequest(BaseModel):
    capability: str
    candidates: Optional[List[Dict[str, Any]]] = None
    workload: Optional[str] = None
    data_class: str = "public"
    constraints: Optional[Dict[str, Any]] = None
    context: Optional[Dict[str, Any]] = None
    availability: Optional[Dict[str, bool]] = None
    capacity: Optional[Dict[str, Any]] = None
    use_live_sources: bool = True


class ScorerFeedbackRequest(BaseModel):
    model_id: str
    capability: str
    success: bool
    latency_ms: Optional[float] = None
    cost: Optional[float] = None
    error: Optional[str] = None


@router.post("/routing/resolve")
async def resolve_model_route(req: ScorerResolveRequest) -> Dict[str, Any]:
    """Run the single routing scorer (NEX-P4-002).

    Thin wrapper over ``orchestration.routing.scorer.resolve_route``:
    ordered pipeline (policy → privacy → capability → quality floor →
    availability/capacity → Pareto rank → score) with a per-stage decision
    log. Flag-off the scorer flag falls back to the legacy COGR route.
    """
    try:
        from common_lib.modules.orchestration.routing import flags as routing_flags
        from common_lib.modules.orchestration.routing import scorer as routing_scorer

        if not routing_flags.scorer_enabled():
            from common_lib.modules.orchestration.routing.decision_function import (
                route as legacy_route,
            )

            legacy = legacy_route(
                req.capability,
                {"candidates": req.candidates or []},
                dict(req.constraints or {}),
            )
            return {
                "capability": legacy.capability,
                "selected_id": legacy.selected.id if legacy.selected else None,
                "runner_up_id": legacy.runner_up.id if legacy.runner_up else None,
                "scores": dict(legacy.scores),
                "pareto_ranks": {},
                "trace": [],
                "reasons": list(legacy.reasons),
                "denied": legacy.denied,
                "denial_reason": "" if not legacy.denied else "; ".join(legacy.reasons),
                "via": "legacy",
            }
        decision = routing_scorer.resolve_route(
            capability=req.capability,
            candidates=req.candidates,
            workload=req.workload,
            data_class=req.data_class,
            constraints=req.constraints,
            context=req.context,
            availability=req.availability,
            capacity=req.capacity,
            use_live_sources=req.use_live_sources,
        )
        decision["via"] = "scorer"
        return decision
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("Scorer resolve failed: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/routing/feedback")
async def record_route_feedback(req: ScorerFeedbackRequest) -> Dict[str, Any]:
    """Record a routing outcome for future quality priors (NEX-P4-002)."""
    try:
        from common_lib.modules.orchestration.routing import scorer as routing_scorer

        return routing_scorer.record_feedback(
            model_id=req.model_id,
            capability=req.capability,
            success=req.success,
            latency_ms=req.latency_ms,
            cost=req.cost,
            error=req.error,
        )
    except Exception as exc:
        logger.error("Scorer feedback failed: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail=str(exc))


# =========================================================================
# ── Health / Status ─────────────────────────────────────────────────
# =========================================================================


@router.get("/status")
async def orchestration_status() -> Dict[str, Any]:
    """Get orchestration system status overview."""
    return {
        "status": "operational",
        "agents": {
            "planner": True,
            "executor": True,
            "critic": True,
            "grading_judge": True,
        },
        "roles": ["explore", "plan", "build", "review"],
        "version": "1.0.0",
    }


# =========================================================================
# Orchestration gap — market allocation, hybrid orchestration, scheduling,
# admission control. All handlers are thin delegates: parse -> call one
# service method -> shape Pydantic response -> translate exceptions to HTTP.
# Business logic lives in common_lib.modules.orchestration.service.
# All four capabilities are gated by feature flags (default OFF).
# =========================================================================


class GapHealthResponse(BaseModel):
    status: str
    module: str
    flags: dict[str, bool]
    version: str


class SubmitBidRequest(BaseModel):
    task_id: str
    agent_id: str
    amount: float = 0.0
    tenant_id: str = "default"
    expires_at: str | None = None
    payload: dict[str, Any] | None = None


class ListBidsRequest(BaseModel):
    tenant_id: str = "default"
    task_id: str | None = None
    status: str | None = None


class AcceptBidRequest(BaseModel):
    bid_id: str
    tenant_id: str = "default"


class AllocateTaskRequest(BaseModel):
    task_id: str
    strategy: str = "market"
    tenant_id: str = "default"


class CreatePlanRequest(BaseModel):
    task_id: str
    pattern: str = "mixed"
    steps: dict[str, Any] | None = None
    tenant_id: str = "default"


class ListPlansRequest(BaseModel):
    tenant_id: str = "default"
    status: str | None = None


class ExecutePlanRequest(BaseModel):
    plan_id: str
    tenant_id: str = "default"


class ScheduleTaskRequest(BaseModel):
    task_id: str
    priority: int = 5
    window_start: str | None = None
    window_end: str | None = None
    max_retries: int = 3
    tenant_id: str = "default"


class ListSchedulesRequest(BaseModel):
    tenant_id: str = "default"
    status: str | None = None


class RetryTaskRequest(BaseModel):
    schedule_id: str
    tenant_id: str = "default"


class AdmitTaskRequest(BaseModel):
    task_id: str
    tenant_id: str = "default"
    resource_type: str = "tasks"


class ListQuotasRequest(BaseModel):
    tenant_id: str | None = None


class SetQuotaRequest(BaseModel):
    tenant_id: str
    resource_type: str = "tasks"
    limit: int = 100


@router.get("/gap/health", response_model=GapHealthResponse)
async def gap_health() -> Dict[str, Any]:
    """Orchestration gap health (always on; reports flag state)."""
    try:
        return _gap_service.health()
    except Exception as exc:  # noqa: BLE001 — health must not 500
        logger.error("gap health failed: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/gap/market/bids")
async def gap_submit_bid(req: SubmitBidRequest) -> Dict[str, Any]:
    """Submit an agent bid for a task (market-based allocation)."""
    try:
        return _gap_service.submit_bid(
            task_id=req.task_id,
            agent_id=req.agent_id,
            amount=req.amount,
            tenant_id=req.tenant_id,
            expires_at=req.expires_at,
            payload=req.payload,
        )
    except (MarketError, TaskNotFoundError, AgentNotAvailableError) as exc:
        raise _translate_error(exc)
    except Exception as exc:  # noqa: BLE001
        logger.error("gap submit_bid failed: %s", exc, exc_info=True)
        raise _translate_error(exc)


@router.get("/gap/market/bids")
async def gap_list_bids(
    tenant_id: str = "default",
    task_id: str | None = None,
    status: str | None = None,
) -> Dict[str, Any]:
    """List market bids, optionally filtered by task and/or status."""
    try:
        return _gap_service.list_bids(
            tenant_id=tenant_id, task_id=task_id, status=status
        )
    except Exception as exc:  # noqa: BLE001
        logger.error("gap list_bids failed: %s", exc, exc_info=True)
        raise _translate_error(exc)


@router.post("/gap/market/bids/{bid_id}/accept")
async def gap_accept_bid(bid_id: str, req: AcceptBidRequest) -> Dict[str, Any]:
    """Accept a pending bid and create a task allocation."""
    try:
        return _gap_service.accept_bid(bid_id=bid_id, tenant_id=req.tenant_id)
    except (MarketError, TaskNotFoundError) as exc:
        raise _translate_error(exc)
    except Exception as exc:  # noqa: BLE001
        logger.error("gap accept_bid failed: %s", exc, exc_info=True)
        raise _translate_error(exc)


@router.post("/gap/market/allocate")
async def gap_allocate_task(req: AllocateTaskRequest) -> Dict[str, Any]:
    """Allocate a task to an agent using the given strategy."""
    try:
        return _gap_service.allocate_task(
            task_id=req.task_id, strategy=req.strategy, tenant_id=req.tenant_id
        )
    except (
        AllocationFailedError,
        AgentNotAvailableError,
        SchedulingError,
        MarketError,
    ) as exc:
        raise _translate_error(exc)
    except Exception as exc:  # noqa: BLE001
        logger.error("gap allocate_task failed: %s", exc, exc_info=True)
        raise _translate_error(exc)


@router.post("/gap/hybrid/plans")
async def gap_create_plan(req: CreatePlanRequest) -> Dict[str, Any]:
    """Create a declarative hybrid orchestration plan."""
    try:
        return _gap_service.create_plan(
            task_id=req.task_id,
            pattern=req.pattern,
            steps=req.steps,
            tenant_id=req.tenant_id,
        )
    except HybridPatternError as exc:
        raise _translate_error(exc)
    except Exception as exc:  # noqa: BLE001
        logger.error("gap create_plan failed: %s", exc, exc_info=True)
        raise _translate_error(exc)


@router.get("/gap/hybrid/plans")
async def gap_list_plans(
    tenant_id: str = "default", status: str | None = None
) -> Dict[str, Any]:
    """List hybrid plans, optionally filtered by status."""
    try:
        return _gap_service.list_plans(tenant_id=tenant_id, status=status)
    except Exception as exc:  # noqa: BLE001
        logger.error("gap list_plans failed: %s", exc, exc_info=True)
        raise _translate_error(exc)


@router.post("/gap/hybrid/plans/{plan_id}/execute")
async def gap_execute_plan(plan_id: str, req: ExecutePlanRequest) -> Dict[str, Any]:
    """Execute a hybrid plan."""
    try:
        return _gap_service.execute_plan(plan_id=plan_id, tenant_id=req.tenant_id)
    except (HybridPatternError, TaskNotFoundError) as exc:
        raise _translate_error(exc)
    except Exception as exc:  # noqa: BLE001
        logger.error("gap execute_plan failed: %s", exc, exc_info=True)
        raise _translate_error(exc)


@router.post("/gap/schedule")
async def gap_schedule_task(req: ScheduleTaskRequest) -> Dict[str, Any]:
    """Schedule a task with priority, window, and retry policy."""
    try:
        return _gap_service.schedule_task(
            task_id=req.task_id,
            priority=req.priority,
            window_start=req.window_start,
            window_end=req.window_end,
            max_retries=req.max_retries,
            tenant_id=req.tenant_id,
        )
    except SchedulingError as exc:
        raise _translate_error(exc)
    except Exception as exc:  # noqa: BLE001
        logger.error("gap schedule_task failed: %s", exc, exc_info=True)
        raise _translate_error(exc)


@router.get("/gap/schedule")
async def gap_list_schedules(
    tenant_id: str = "default", status: str | None = None
) -> Dict[str, Any]:
    """List task schedules, optionally filtered by status."""
    try:
        return _gap_service.list_schedules(tenant_id=tenant_id, status=status)
    except Exception as exc:  # noqa: BLE001
        logger.error("gap list_schedules failed: %s", exc, exc_info=True)
        raise _translate_error(exc)


@router.post("/gap/schedule/{schedule_id}/retry")
async def gap_retry_task(schedule_id: str, req: RetryTaskRequest) -> Dict[str, Any]:
    """Retry a failed task schedule."""
    try:
        return _gap_service.retry_task(schedule_id=schedule_id, tenant_id=req.tenant_id)
    except (SchedulingError, TaskNotFoundError) as exc:
        raise _translate_error(exc)
    except Exception as exc:  # noqa: BLE001
        logger.error("gap retry_task failed: %s", exc, exc_info=True)
        raise _translate_error(exc)


@router.post("/gap/admission/admit")
async def gap_admit_task(req: AdmitTaskRequest) -> Dict[str, Any]:
    """Gate task entry against tenant capacity/quotas."""
    try:
        return _gap_service.admit_task(
            task_id=req.task_id,
            tenant_id=req.tenant_id,
            resource_type=req.resource_type,
        )
    except AdmissionDeniedError as exc:
        raise _translate_error(exc)
    except Exception as exc:  # noqa: BLE001
        logger.error("gap admit_task failed: %s", exc, exc_info=True)
        raise _translate_error(exc)


@router.get("/gap/admission/quotas")
async def gap_list_quotas(tenant_id: str | None = None) -> Dict[str, Any]:
    """List admission quotas, optionally filtered by tenant."""
    try:
        return _gap_service.list_quotas(tenant_id=tenant_id)
    except Exception as exc:  # noqa: BLE001
        logger.error("gap list_quotas failed: %s", exc, exc_info=True)
        raise _translate_error(exc)


@router.post("/gap/admission/quotas")
async def gap_set_quota(req: SetQuotaRequest) -> Dict[str, Any]:
    """Create or update a tenant admission quota."""
    try:
        return _gap_service.set_quota(
            tenant_id=req.tenant_id,
            resource_type=req.resource_type,
            limit=req.limit,
        )
    except (AdmissionDeniedError, SchedulingError) as exc:
        raise _translate_error(exc)
    except Exception as exc:  # noqa: BLE001
        logger.error("gap set_quota failed: %s", exc, exc_info=True)
        raise _translate_error(exc)


from app.modules.orchestration.session_runtime_routes import (
    router as session_runtime_router,
)

router.include_router(session_runtime_router)

try:  # COGR cognitive routing (additive; never touches existing routes)
    from app.modules.orchestration.cognitive_routing import (
        router as cognitive_routing_router,
    )

    router.include_router(cognitive_routing_router)
except Exception:  # noqa: BLE001
    pass

__all__ = ["router"]
