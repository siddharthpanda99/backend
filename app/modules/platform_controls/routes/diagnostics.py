"""Diagnostics, updates, browser command, and workflow learning routes.

Thin transport layer — all business logic lives in
``common_lib.modules.platform_controls``.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from common_lib.modules.platform_controls import __version__
from common_lib.modules.platform_controls.browser.commands import browser_command
from common_lib.modules.platform_controls.history.workflow_learning import (
    learning_command,
)
from common_lib.modules.platform_controls.permissions.diagnostics import computer_check
from common_lib.modules.platform_controls.updates import REPOSITORY, is_newer

router = APIRouter(tags=["Platform Controls — Diagnostics"])


class UpdateStatusResponse(BaseModel):
    repository: str
    status: str


class BrowserCommandRequest(BaseModel):
    input_text: str = Field(..., description="Browser command text to parse.")


class WorkflowCommandRequest(BaseModel):
    text: str = Field(..., description="Workflow learning command text to parse.")


@router.get(
    "/diagnostics/check",
    summary="Run local computer diagnostics",
    description="Delegate to computer_check to return sanitized local capability rows.",
    response_model=list[dict[str, Any]],
)
async def check_diagnostics(
    restricted: bool = Query(
        False, description="Skip screen test when restricted to one window."
    ),
    voice: str = Query("off", description="Voice mode: off | local | remote."),
    screen: str | None = Query(None, description="Screen permission status."),
    input_access: str | None = Query(
        None, alias="input", description="Input permission status."
    ),
    mic: str | None = Query(None, description="Microphone permission status."),
) -> list[dict[str, Any]]:
    return await computer_check(
        permissions={"screen": screen, "input": input_access, "mic": mic},
        restricted=restricted,
        voice=voice,
    )


@router.get(
    "/updates/status",
    summary="Check update version status",
    description="Compare candidate and current semantic versions via updates.is_newer.",
    response_model=UpdateStatusResponse,
)
def updates_status(
    candidate: str = Query(__version__, description="Candidate semantic version."),
    current: str = Query(__version__, description="Current semantic version."),
) -> UpdateStatusResponse:
    try:
        newer = is_newer(candidate, current)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return UpdateStatusResponse(
        repository=REPOSITORY,
        status="update_available" if newer else "up_to_date",
    )


@router.post(
    "/browser/command",
    summary="Parse a browser command",
    description="Delegate to browser.commands.browser_command.",
    response_model=dict[str, Any] | None,
)
def parse_browser_command(req: BrowserCommandRequest) -> dict[str, Any] | None:
    return browser_command(req.input_text)


@router.post(
    "/workflows/command",
    summary="Parse a workflow learning command",
    description="Delegate to workflow_learning.learning_command.",
    response_model=dict[str, str] | None,
)
def parse_workflow_command(req: WorkflowCommandRequest) -> dict[str, str] | None:
    return learning_command(req.text)


class PlaybookUpsertRequest(BaseModel):
    id: str = Field(..., min_length=1, description="Unique playbook ID.")
    task: str = Field(..., min_length=1, description="Goal / task prompt.")
    category: str = Field("general", description="Category tag.")
    risk_level: str = Field("low", description="low | medium | high.")
    expected_skills: list[str] = Field(default_factory=list)
    sub_playbooks: list[str] = Field(default_factory=list)
    composable: bool = Field(True)


def _playbooks_yaml_path():
    from pathlib import Path

    return (
        Path(__file__).resolve().parents[6]
        / "resources"
        / "skills"
        / "platform_controls"
        / "eval_tasks_50.yaml"
    )


@router.get(
    "/playbooks",
    summary="List playbooks",
    description="Return all platform_controls playbooks (seed YAML backed; ready for DB entity registry).",
    response_model=dict[str, Any],
)
def list_playbooks(
    category: str | None = Query(None, description="Optional category filter."),
) -> dict[str, Any]:
    import yaml

    path = _playbooks_yaml_path()
    data = yaml.safe_load(path.read_text(encoding="utf-8")) if path.is_file() else {}
    tasks = data.get("tasks", [])
    if category:
        tasks = [t for t in tasks if t.get("category") == category]
    return {"entity_type": "playbook", "total": len(tasks), "playbooks": tasks}


@router.post(
    "/playbooks",
    summary="Create or update a playbook",
    description="Upsert a composable playbook entry.",
    response_model=dict[str, Any],
)
def upsert_playbook(req: PlaybookUpsertRequest) -> dict[str, Any]:
    import yaml

    path = _playbooks_yaml_path()
    data = yaml.safe_load(path.read_text(encoding="utf-8")) if path.is_file() else {"tasks": []}
    tasks: list[dict[str, Any]] = data.get("tasks", [])
    entry = req.model_dump()
    for i, existing in enumerate(tasks):
        if existing.get("id") == req.id:
            tasks[i] = entry
            break
    else:
        tasks.append(entry)
    data["tasks"] = tasks
    data["total"] = len(tasks)
    data["entity_type"] = "playbook"
    path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return {"ok": True, "playbook": entry, "total": len(tasks)}


@router.delete(
    "/playbooks/{playbook_id}",
    summary="Delete a playbook",
    description="Remove a playbook by ID.",
    response_model=dict[str, Any],
)
def delete_playbook(playbook_id: str) -> dict[str, Any]:
    import yaml

    path = _playbooks_yaml_path()
    data = yaml.safe_load(path.read_text(encoding="utf-8")) if path.is_file() else {"tasks": []}
    before = len(data.get("tasks", []))
    data["tasks"] = [t for t in data.get("tasks", []) if t.get("id") != playbook_id]
    if len(data["tasks"]) == before:
        raise HTTPException(status_code=404, detail=f"Playbook {playbook_id!r} not found.")
    data["total"] = len(data["tasks"])
    path.write_text(yaml.safe_dump(data, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return {"ok": True, "deleted": playbook_id, "total": len(data["tasks"])}


__all__ = ["router"]
