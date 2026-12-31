"""CLI / script execution routes for platform_controls.

Thin transport layer — all business logic lives in
``common_lib.modules.platform_controls.cli.cli_service.CLIService``.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from common_lib.modules.platform_controls.cli.cli_service import CLIService

logger = __import__("logging").getLogger(__name__)

router = APIRouter(tags=["Platform Controls — CLI"])

_service = CLIService()


class ExecuteScriptRequest(BaseModel):
    script: str = Field(..., description="The shell script to execute.")
    interpreter: str = Field("bash", description="bash, sh, zsh, python3, python.")
    timeout: int = Field(30, ge=1, le=300, description="Max seconds (1–300).")
    cwd: str | None = Field(None, description="Working directory.")
    env: dict[str, str] | None = Field(None, description="Extra env vars.")
    user_id: str = Field("", description="Calling user id (audit).")


class ExecuteScriptResponse(BaseModel):
    ok: bool
    returncode: int
    stdout: str
    stderr: str
    duration_ms: int
    interpreter: str
    timed_out: bool
    error: str | None = None


@router.post(
    "/cli/execute",
    summary="Execute a shell script",
    description="Run a bash/sh/zsh/python3 script with timeout, cwd, and env control. Feature-flag gated.",
    response_model=ExecuteScriptResponse,
)
def execute_script(req: ExecuteScriptRequest) -> ExecuteScriptResponse:
    try:
        result = _service.execute_script(
            script=req.script,
            interpreter=req.interpreter,
            timeout=req.timeout,
            cwd=req.cwd,
            env=req.env,
            user_id=req.user_id,
        )
    except Exception as exc:  # pragma: no cover - defensive
        logger.exception("execute_script endpoint failed")
        raise HTTPException(status_code=500, detail=str(exc))
    if not result.get("ok", False):
        raise HTTPException(
            status_code=400, detail=result.get("error", "script failed")
        )
    return ExecuteScriptResponse(
        ok=result.get("ok", False),
        returncode=result.get("returncode", -1),
        stdout=result.get("stdout", ""),
        stderr=result.get("stderr", ""),
        duration_ms=result.get("duration_ms", 0),
        interpreter=result.get("interpreter", req.interpreter),
        timed_out=result.get("timed_out", False),
        error=result.get("error"),
    )


@router.get(
    "/cli/interpreters",
    summary="List available interpreters",
    description="List shell interpreters present on this host.",
    response_model=dict[str, Any],
)
def list_interpreters() -> dict[str, Any]:
    return _service.list_available_interpreters()


@router.get(
    "/cli/health",
    summary="CLI submodule health",
    description="Return CLI feature-flag state and available interpreters.",
    response_model=dict[str, Any],
)
def cli_health() -> dict[str, Any]:
    return _service.health()


class RunGoalRequest(BaseModel):
    goal: str = Field(..., description="Natural-language goal to plan and execute.")
    cwd: str | None = Field(None, description="Optional working directory.")
    auto_confirm: bool = Field(
        False, description="Set true to execute high-risk shell steps without pausing."
    )
    user_id: str = Field("", description="Calling user id (audit).")


@router.get(
    "/skills",
    summary="List base computer-use skills",
    description="Return the atomic skills catalog (apps, mouse, keyboard, screen, cli).",
    response_model=dict[str, Any],
)
def get_skills() -> dict[str, Any]:
    from common_lib.modules.platform_controls.skills import list_skills

    return list_skills()


@router.post(
    "/agent/run",
    summary="Plan and run a natural-language goal using base skills",
    description="Translates a goal into base skill calls and executes safe steps (or pauses for confirmation).",
    response_model=dict[str, Any],
)
def agent_run(req: RunGoalRequest) -> dict[str, Any]:
    import json
    from datetime import datetime, timezone
    from pathlib import Path

    from common_lib.modules.platform_controls.skills import run_goal

    result = run_goal(
        goal=req.goal,
        cwd=req.cwd,
        auto_confirm=req.auto_confirm,
        user_id=req.user_id,
    )
    try:
        log_path = (
            Path(__file__).resolve().parents[6]
            / ".antigrav-history"
            / "playbook_runs.jsonl"
        )
        log_path.parent.mkdir(parents=True, exist_ok=True)
        record = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "goal": req.goal,
            "user_id": req.user_id,
            "ok": result.get("ok"),
            "completed": result.get("completed"),
            "needs_confirmation": result.get("needs_confirmation"),
            "steps_count": len(result.get("steps", [])),
        }
        with log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")
    except Exception:
        logger.debug("Could not append playbook run log", exc_info=True)
    return result


__all__ = ["router"]
