"""Simple deterministic static-workflow run endpoint.

Thin transport only. No discovery/registry. `trace_db` controls observability
trace emission only. Static workflow ids/node types must already be known and
registered with `StaticWorkflowRunner`; workflow refs must be pre-flattened.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter
from pydantic import BaseModel, Field

router = APIRouter()


class StaticRunRequest(BaseModel):
    """Request for a static, explicitly wired workflow."""

    workflow: Dict[str, Any] | str
    overrides: Optional[Dict[str, Any]] = None
    inputs: Optional[Dict[str, Any]] = None
    outputs_def: Optional[Dict[str, Any]] = None
    halt_on_failure: bool = Field(True)
    trace_db: bool = Field(
        False,
        description="Persist per-step traces to observability DB; not used for discovery.",
    )
    workflow_id: Optional[str] = None


@router.post("/run")
async def run_static_workflow(req: StaticRunRequest) -> Dict[str, Any]:
    """Run a known static DAG; no registry scan, discovery, or DB search."""

    from common_lib.modules.workflows.dynamic_runner import StaticWorkflowRunner

    return await StaticWorkflowRunner().run(
        req.workflow,
        overrides=req.overrides,
        inputs=req.inputs,
        outputs_def=req.outputs_def,
        halt_on_failure=req.halt_on_failure,
        trace_db=req.trace_db,
        workflow_id=req.workflow_id,
    )
