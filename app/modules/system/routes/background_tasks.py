"""
Background Task Runner API — REST routes.

Thin transport layer (rule 07): FastAPI route definitions live here in
``Backend/app/modules/system/routes/``. All process-management logic lives
in ``common_lib.modules.orchestration.task_runner.backends.script_runner``
(``BackgroundTaskRunner``), reached via its ``get_background_runner()``
singleton accessor. Handlers parse input, make one service call, and shape
the result; the service signals an unknown/finished task by returning
``None``/``False``, which this boundary translates to HTTP 404.

Routes (unchanged from the former common_lib location):
- POST /api/v1/background/start-script — Start a Python script
- POST /api/v1/background/start-command — Start a shell command
- GET /api/v1/background/tasks — List tasks
- GET /api/v1/background/tasks/{id} — Get task status
- POST /api/v1/background/tasks/{id}/cancel — Cancel task
- GET /api/v1/background/tasks/{id}/logs — Get task logs
- GET /api/v1/background/stats — Runner statistics

Mounted via ``ROUTER_DEFINITIONS`` in ``Backend/app/core/routers.py``
(``_background_tasks_router``, prefix ``""`` — the app mounts under
``/api/v1``, and this router carries the ``/background`` prefix itself).
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

# NOTE: relative prefix — the app mounts this router under /api/v1, so an
# absolute /api/v1 prefix here used to double to /api/v1/api/v1/background.
router = APIRouter(prefix="/background", tags=["Background Tasks"])


def _runner():
    from common_lib.modules.orchestration.task_runner.backends.script_runner import (
        get_background_runner,
    )

    return get_background_runner()


# ── Request Models ──────────────────────────────────────────────


class StartScriptRequest(BaseModel):
    name: str = Field(..., description="Task name")
    script_path: str = Field(..., description="Path to Python script")
    script_args: list[str] = Field(default_factory=list, description="Script arguments")
    description: str = Field("", description="What this task does")
    timeout_seconds: int = Field(3600, description="Max runtime in seconds")


class StartCommandRequest(BaseModel):
    name: str = Field(..., description="Task name")
    command: str = Field(..., description="Shell command to run")
    args: list[str] = Field(default_factory=list)
    cwd: str = Field("", description="Working directory")
    description: str = Field("")
    timeout_seconds: int = Field(3600)


# ── Routes ──────────────────────────────────────────────────────


@router.post("/start-script")
def start_script(req: StartScriptRequest):
    task = _runner().start_script(
        name=req.name,
        script_path=req.script_path,
        script_args=req.script_args,
        description=req.description,
        timeout_seconds=req.timeout_seconds,
    )
    return {"task": task.to_dict()}


@router.post("/start-command")
def start_command(req: StartCommandRequest):
    task = _runner().start_subprocess(
        name=req.name,
        command=req.command,
        args=req.args,
        cwd=req.cwd,
        description=req.description,
        timeout_seconds=req.timeout_seconds,
    )
    return {"task": task.to_dict()}


@router.get("/tasks")
def list_tasks(status: str | None = None, limit: int = 50):
    tasks = _runner().list_tasks(status=status, limit=limit)
    return {"tasks": [t.to_dict() for t in tasks], "count": len(tasks)}


@router.get("/stats")
def get_stats():
    return _runner().get_stats()


@router.get("/tasks/{task_id}")
def get_task(task_id: str):
    task = _runner().get(task_id)
    if not task:
        raise HTTPException(status_code=404, detail=f"Task not found: {task_id}")
    return {"task": task.to_dict()}


@router.post("/tasks/{task_id}/cancel")
def cancel_task(task_id: str):
    success = _runner().cancel(task_id)
    if not success:
        raise HTTPException(
            status_code=404, detail=f"Task not found or already finished: {task_id}"
        )
    task = _runner().get(task_id)
    return {"success": True, "status": task.status.value if task else "unknown"}


@router.get("/tasks/{task_id}/logs")
def get_task_logs(task_id: str, tail: int = 100):
    task = _runner().get(task_id)
    if not task:
        raise HTTPException(status_code=404, detail=f"Task not found: {task_id}")
    logs = _runner().get_logs(task_id, tail)
    return {"logs": logs, "task_id": task_id}
