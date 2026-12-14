"""AI-authoring conversion API — thin router delegating to the
``workflows.ai_authoring`` converter in common_lib (Wave 10).

``POST /workflows/ai-authoring/convert`` maps an
``instruction_to_workflow`` plan dict or an ``entity_studio`` organism
dict onto the canvas graph shape (``{nodes, edges}`` + deterministic
``suggestions``) so AI-authored plans can be opened and run in the
Workflow Studio canvas. The conversion is pure/deterministic (no LLM
calls); all logic lives in
``common_lib.modules.workflows.ai_authoring`` — this handler only
parses, gates, and delegates (rule 07).

Flag gating (G9): ``WORKFLOW_AI_AUTHORING``
(``common_lib.modules.workflows.ai_authoring_flags``, default OFF).
While OFF the route answers 404 — the feature behaves as if
unmounted, matching the Wave 2 debug pause route's fail-closed
posture. The router is always registered in ``ROUTER_DEFINITIONS``
so enabling the feature is a flag flip, not a redeploy.
"""

import logging
from typing import Any

from common_lib.modules.workflows.ai_authoring import SUPPORTED_SOURCES, convert_payload
from common_lib.modules.workflows.ai_authoring_flags import is_ai_authoring_enabled
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

logger = logging.getLogger(__name__)

router = APIRouter()


class AiAuthoringConvertRequest(BaseModel):
    source: str
    payload: dict[str, Any]


@router.post("/convert")
async def convert_ai_authoring(request: AiAuthoringConvertRequest):
    """Convert an AI-authored plan/organism dict to a canvas graph.

    Flag OFF → 404 (feature unmounted posture). Unknown ``source`` or
    an unmappable ``payload`` → 422 with the converter's reason.
    Success → the converter result verbatim (``nodes``, ``edges``,
    ``suggestions``, plus ``source`` / ``node_count`` / ``edge_count``).
    """
    if not is_ai_authoring_enabled():
        raise HTTPException(
            status_code=404,
            detail="AI authoring conversion is not enabled",
        )
    if request.source not in SUPPORTED_SOURCES:
        raise HTTPException(
            status_code=422,
            detail=(
                f"unsupported source {request.source!r}; "
                f"expected one of {list(SUPPORTED_SOURCES)}"
            ),
        )
    result = convert_payload(request.source, request.payload)
    if not result.get("success"):
        raise HTTPException(
            status_code=422,
            detail=result.get("reason") or "payload could not be converted",
        )
    return result
