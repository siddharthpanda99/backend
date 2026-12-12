"""Kit management endpoints."""

from fastapi import APIRouter, HTTPException, status
from typing import Any
from pydantic import BaseModel

from common_lib.modules.orchestration.review_framework import (
    get_default_review_framework_service,
)
from common_lib.modules.orchestration.review_framework.kits import (
    get_kit,
    list_kits,
)
from common_lib.modules.orchestration.review_framework.errors import (
    FeatureDisabledError,
    InvalidRequestError,
)
from common_lib.modules.orchestration.review_framework.schemas import (
    ReviewRequest,
    ReviewReport,
    ReviewArtefact,
)

router = APIRouter(prefix="/kits", tags=["kits"])


class KitRunRequest(BaseModel):
    """Request to run a specific kit."""

    artefact: ReviewArtefact
    config: dict[str, Any] = {}
    reviewers: list[str] = []
    consensus_mode: str = "weighted_vote"
    execution_mode: str = "hybrid"
    trace_id: str | None = None
    parent_span_id: str | None = None
    user_id: str | None = None
    tenant_id: str | None = None


class KitRunResponse(BaseModel):
    """Response from running a kit."""

    report: ReviewReport


@router.get(
    "/",
    response_model=list[dict[str, Any]],
    status_code=status.HTTP_200_OK,
    summary="List all registered kits",
    description="Returns all registered scenario kits with their metadata.",
)
async def list_kits_endpoint() -> list[dict[str, Any]]:
    """List all registered kits."""
    kits = list_kits()
    return [
        {
            "name": k.name,
            "description": k.description,
            "version": k.version,
            "enabled_by_default": k.enabled_by_default,
            "tags": k.tags,
            "audience": k.audience,
            "default_agents": k.default_agents,
            "default_workflow": k.default_workflow,
            "skills": k.skills,
            "output_schema": k.output_schema,
            "config_schema": k.config_schema,
        }
        for k in kits
    ]


@router.get(
    "/{kit_name}",
    response_model=dict,
    status_code=status.HTTP_200_OK,
    summary="Get a specific kit by name",
    description="Returns the full kit definition including skills, agents, and schemas.",
)
async def get_kit_endpoint(kit_name: str) -> dict:
    """Get a kit by name."""
    kit = get_kit(kit_name)
    if kit is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Kit '{kit_name}' not found",
        )

    return {
        "name": kit.name,
        "description": kit.description,
        "version": kit.version,
        "enabled_by_default": kit.enabled_by_default,
        "tags": kit.tags,
        "audience": kit.audience,
        "skills": kit.skills,
        "default_agents": kit.default_agents,
        "default_workflow": kit.default_workflow,
        "output_schema": kit.output_schema,
        "config_schema": kit.config_schema,
        "extends": kit.extends,
    }


@router.post(
    "/{kit_name}/run",
    response_model=KitRunResponse,
    status_code=status.HTTP_200_OK,
    summary="Run a specific kit",
    description="Execute a review using a specific scenario kit.",
)
async def run_kit_endpoint(kit_name: str, request: KitRunRequest) -> KitRunResponse:
    """Run a specific kit with the given request.

    Delegates to ``ReviewFrameworkService.run_kit()``, which resolves
    the kit and its ``extends`` chain, fills ``reviewers`` from the
    kit's ``default_agents`` when the caller did not specify any,
    records the kit + config, and executes the review.
    """
    # Check if kit exists
    kit = get_kit(kit_name)
    if kit is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Kit '{kit_name}' not found",
        )

    domain_request = ReviewRequest(
        artefact=request.artefact,
        reviewers=request.reviewers,
        consensus_mode=request.consensus_mode,
        execution_mode=request.execution_mode,
        trace_id=request.trace_id,
        parent_span_id=request.parent_span_id,
        user_id=request.user_id,
        tenant_id=request.tenant_id,
        agent_config={"_kit_config": request.config},
    )

    service = get_default_review_framework_service()
    try:
        report = service.run_kit(kit_name, domain_request, config=request.config)
        return KitRunResponse(report=report)
    except FeatureDisabledError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Review framework is disabled (set REVIEW_FRAMEWORK_ENABLED=1)",
        )
    except InvalidRequestError as e:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Kit execution failed: {str(e)}",
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Kit execution failed: {str(e)}",
        )
