"""
Task Runner routes — relocated from common_lib/modules/orchestration/task_runner/api.py.
Rule 07 compliance: route definitions live in app/modules/*/routes/, not common_lib.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from common_lib.modules.orchestration.task_runner.core.registry import get_task_registry
from common_lib.modules.orchestration.task_runner.core.execution_manager import (
    get_execution_manager,
)
from common_lib.modules.orchestration.task_runner.lifecycle.workers import (
    get_worker_manager,
)
from common_lib.modules.orchestration.task_runner.scheduling.scheduler import (
    get_scheduler,
)
from common_lib.modules.orchestration.task_runner.lifecycle.events import get_event_bus


router = APIRouter(prefix="/tasks", tags=["Universal Task Runner"])


# ── Request Models ──────────────────────────────────────────────


class SubmitTaskRequest(BaseModel):
    task_id: str = Field(..., description="Registered task ID")
    input_data: dict[str, Any] = Field(..., description="Task input")
    tenant_id: str = Field("")
    organization_id: str = Field("")
    project_id: str = Field("")
    user_id: str = Field("")
    priority: int | None = Field(None, description="0=critical, 4=background")
    tags: list[str] = Field(default_factory=list)
    idempotency_key: str = Field("")
    timeout_seconds: int | None = Field(None)


class ScheduleRequest(BaseModel):
    task_id: str
    name: str = ""
    schedule_type: str = Field("once", description="once, interval, cron")
    run_at: str = Field("")
    interval_seconds: int = Field(0)
    cron_expression: str = Field("")
    input_data: dict[str, Any] = Field(default_factory=dict)
    tenant_id: str = Field("")


# ── Task Definition Routes ─────────────────────────────────────


@router.get("/definitions")
def list_definitions(
    provider: str | None = None,
    queue: str | None = None,
    search: str | None = None,
):
    tasks = _registry().list_all(provider=provider, queue=queue, search=search)
    return {"tasks": [td.to_dict() for td in tasks], "count": len(tasks)}


@router.get("/definitions/stats")
def definition_stats():
    return _registry().count()


@router.get("/modules")
def list_modules():
    from common_lib.modules.orchestration.task_runner.integrations.generic_adapter import (
        list_registered_modules,
    )

    return {"modules": list_registered_modules()}


@router.get("/modules/{module_name}")
def get_module_stats(module_name: str):
    from common_lib.modules.orchestration.task_runner.integrations.generic_adapter import (
        get_module_task_stats,
    )

    stats = get_module_task_stats(module_name)
    if "error" in stats:
        raise HTTPException(status_code=404, detail=stats["error"])
    return stats


@router.get("/definitions/{task_id}")
def get_definition(task_id: str):
    td = _registry().get(task_id)
    if not td:
        raise HTTPException(status_code=404, detail=f"Task not found: {task_id}")
    return {"task": td.to_dict()}


@router.get("/definitions/search/{query}")
def search_definitions(query: str, limit: int = 10):
    tasks = _registry().search(query, limit=limit)
    return {"tasks": [td.to_dict() for td in tasks], "count": len(tasks)}


# ── Execution Routes ────────────────────────────────────────────


@router.post("/executions")
def submit_execution(req: SubmitTaskRequest):
    try:
        execution = _manager().submit(
            task_id=req.task_id,
            input_data=req.input_data,
            tenant_id=req.tenant_id,
            organization_id=req.organization_id,
            project_id=req.project_id,
            user_id=req.user_id,
            priority=req.priority,
            tags=req.tags,
            idempotency_key=req.idempotency_key,
            timeout_seconds=req.timeout_seconds,
        )
        return {"execution": execution.to_dict()}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/executions")
def list_executions(
    status: str | None = None,
    task_id: str | None = None,
    limit: int = 50,
    offset: int = 0,
):
    executions = _manager().list_executions(
        status=status,
        task_id=task_id,
        limit=limit,
        offset=offset,
    )
    return {"executions": [te.to_dict() for te in executions], "count": len(executions)}


@router.get("/executions/stats")
def execution_stats():
    return _manager().get_stats()


@router.get("/executions/{execution_id}")
def get_execution(execution_id: str):
    te = _manager().get(execution_id)
    if not te:
        raise HTTPException(
            status_code=404, detail=f"Execution not found: {execution_id}"
        )
    return {"execution": te.to_dict()}


@router.post("/executions/{execution_id}/cancel")
def cancel_execution(execution_id: str):
    success = _manager().cancel(execution_id)
    if not success:
        raise HTTPException(
            status_code=404, detail="Execution not found or already finished"
        )
    return {"success": True}


@router.post("/executions/{execution_id}/retry")
def retry_execution(execution_id: str):
    te = _manager().retry(execution_id)
    if not te:
        raise HTTPException(status_code=404, detail="Execution not found")
    return {"execution": te.to_dict()}


@router.get("/executions/{execution_id}/events")
def get_execution_events(execution_id: str):
    te = _manager().get(execution_id)
    if not te:
        raise HTTPException(status_code=404, detail="Execution not found")
    return {"events": te.get_events()}


@router.get("/executions/{execution_id}/children")
def get_execution_children(execution_id: str):
    te = _manager().get(execution_id)
    if not te:
        raise HTTPException(status_code=404, detail="Execution not found")
    return {"children": te.get_children()}


@router.get("/executions/{execution_id}/logs")
def get_execution_logs(execution_id: str):
    te = _manager().get(execution_id)
    if not te:
        raise HTTPException(status_code=404, detail="Execution not found")
    return {"logs": te.get_logs()}


@router.get("/executions/{execution_id}/artifacts")
def get_execution_artifacts(execution_id: str):
    te = _manager().get(execution_id)
    if not te:
        raise HTTPException(status_code=404, detail="Execution not found")
    return {"artifacts": te.get_artifacts()}


@router.get("/executions/{execution_id}/result")
def get_execution_result(execution_id: str):
    te = _manager().get(execution_id)
    if not te:
        raise HTTPException(status_code=404, detail="Execution not found")
    return {"result": te.get_result()}


@router.get("/workers")
def list_workers():
    return {"workers": _workers().list_workers()}


@router.get("/workers/stats")
def worker_stats():
    return _workers().get_stats()


@router.get("/executions/{execution_id}/logs")
def get_execution_logs(execution_id: str):
    te = _manager().get(execution_id)
    if not te:
        raise HTTPException(status_code=404, detail="Execution not found")
    return {"logs": te.get_logs()}


@router.get("/executions/{execution_id}/artifacts")
def get_execution_artifacts(execution_id: str):
    te = _manager().get(execution_id)
    if not te:
        raise HTTPException(status_code=404, detail="Execution not found")
    return {"artifacts": te.get_artifacts()}


@router.get("/executions/{execution_id}/result")
def get_execution_result(execution_id: str):
    te = _manager().get(execution_id)
    if not te:
        raise HTTPException(status_code=404, detail="Execution not found")
    return {"result": te.get_result()}


@router.get("/queues")
def list_queues():
    return {"queues": _scheduler().list_queues()}


@router.post("/executions/{execution_id}/pause")
def pause_execution(execution_id: str):
    result = _manager().pause(execution_id)
    if not result:
        raise HTTPException(status_code=404, detail="Execution not found")
    return {"success": True}


@router.post("/executions/{execution_id}/resume")
def resume_execution(execution_id: str):
    te = _manager().resume(execution_id)
    if not te:
        raise HTTPException(status_code=404, detail="Execution not found")
    return {"execution": te.to_dict()}


@router.post("/schedules")
def create_schedule(req: ScheduleRequest):
    schedule = _scheduler().schedule(
        task_id=req.task_id,
        name=req.name,
        schedule_type=req.schedule_type,
        run_at=req.run_at,
        interval_seconds=req.interval_seconds,
        cron_expression=req.cron_expression,
        input_data=req.input_data,
        tenant_id=req.tenant_id,
    )
    return {"schedule": schedule.to_dict()}


@router.get("/schedules")
def list_schedules():
    return {"schedules": _scheduler().list_schedules()}


@router.delete("/schedules/{schedule_id}")
def cancel_schedule(schedule_id: str):
    success = _scheduler().cancel(schedule_id)
    if not success:
        raise HTTPException(status_code=404, detail="Schedule not found")
    return {"success": True}


@router.get("/events")
def list_events():
    return {"events": _events().list_events()}


@router.get("/events/stats")
def event_stats():
    return _events().get_stats()


@router.get("/traces")
def list_traces():
    return {"traces": _events().list_traces()}


@router.get("/traces/{trace_id}")
def get_trace(trace_id: str):
    te = _events().get_trace(trace_id)
    if not te:
        raise HTTPException(status_code=404, detail="Trace not found")
    return {"trace": te}


@router.post("/workflows")
def create_workflow(req: dict):
    from common_lib.modules.orchestration.workflow.catalog import get_workflow_catalog

    catalog = get_workflow_catalog()
    workflow = catalog.create_workflow(
        name=req.get("name", ""),
        description=req.get("description", ""),
        steps=req.get("steps", []),
    )
    return {"workflow": workflow.to_dict()}


@router.post("/workflows/{workflow_id}/execute")
def execute_workflow(workflow_id: str, req: dict):
    from common_lib.modules.orchestration.workflow.executor import WorkflowExecutor

    executor = WorkflowExecutor()
    result = executor.execute_workflow(workflow_id, input_data=req.get("input", {}))
    return {"result": result}


@router.get("/workflows")
def list_workflows():
    from common_lib.modules.orchestration.workflow.catalog import get_workflow_catalog

    catalog = get_workflow_catalog()
    return {"workflows": [w.to_dict() for w in catalog.list_workflows()]}


@router.get("/workflows/executions")
def list_workflow_executions():
    from common_lib.modules.orchestration.workflow.catalog import get_workflow_catalog

    catalog = get_workflow_catalog()
    return {"executions": catalog.list_executions()}


@router.get("/workflows/executions/{exec_id}")
def get_workflow_execution(exec_id: str):
    from common_lib.modules.orchestration.workflow.catalog import get_workflow_catalog

    catalog = get_workflow_catalog()
    execution = catalog.get_execution(exec_id)
    if not execution:
        raise HTTPException(status_code=404, detail="Execution not found")
    return {"execution": execution.to_dict()}


@router.post("/workflows/executions/{exec_id}/cancel")
def cancel_workflow_execution(exec_id: str):
    from common_lib.modules.orchestration.workflow.executor import WorkflowExecutor

    executor = WorkflowExecutor()
    success = executor.cancel_workflow(exec_id)
    if not success:
        raise HTTPException(status_code=404, detail="Execution not found")
    return {"success": True}


@router.get("/rules")
def list_rules():
    from common_lib.modules.orchestration.workflow.rule_engine import get_rule_engine

    engine = get_rule_engine()
    return {"rules": engine.list_rules()}


@router.post("/rules/evaluate")
def evaluate_rule(req: dict):
    from common_lib.modules.orchestration.workflow.rule_engine import get_rule_engine

    engine = get_rule_engine()
    result = engine.evaluate(req.get("rule_id", ""), req.get("context", {}))
    return {"result": result}


@router.post("/schedules/{schedule_id}/cancel")
def cancel_schedule(schedule_id: str):
    success = _scheduler().cancel(schedule_id)
    if not success:
        raise HTTPException(status_code=404, detail="Schedule not found")
    return {"success": True}


@router.get("/triggers")
def list_triggers():
    from common_lib.modules.orchestration.workflow.trigger_registry import (
        get_trigger_registry,
    )

    registry = get_trigger_registry()
    return {"triggers": registry.list_triggers()}


@router.post("/triggers/fire")
def fire_trigger(req: dict):
    from common_lib.modules.orchestration.workflow.trigger_registry import (
        get_trigger_registry,
    )

    registry = get_trigger_registry()
    result = registry.fire_trigger(
        trigger_id=req.get("trigger_id", ""),
        payload=req.get("payload", {}),
    )
    return {"result": result}
