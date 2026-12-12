"""Review execution endpoints."""

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel

from common_lib.modules.orchestration.review_framework import (
    get_default_review_framework_service,
)
from common_lib.modules.orchestration.review_framework.errors import (
    FeatureDisabledError,
)
from common_lib.modules.orchestration.review_framework.schemas import (
    ReviewRequest,
    ReviewReport,
    ReviewArtefact,
)

router = APIRouter(prefix="/review", tags=["review"])


# Request/Response models for the transport layer
class ReviewRequestBody(BaseModel):
    """Transport-layer review request."""

    artefact: ReviewArtefact
    reviewers: list[str] = []
    consensus_mode: str = "weighted_vote"
    execution_mode: str = "hybrid"
    trace_id: str | None = None
    parent_span_id: str | None = None
    user_id: str | None = None
    tenant_id: str | None = None
    agent_config: dict[str, dict] = {}


class ReviewResponseBody(BaseModel):
    """Transport-layer review response."""

    report: ReviewReport


@router.post(
    "/",
    response_model=ReviewResponseBody,
    status_code=status.HTTP_200_OK,
    summary="Execute a review",
    description="Execute a review with the given artefact and parameters. Returns a ReviewReport.",
)
async def execute_review(request: ReviewRequestBody) -> ReviewResponseBody:
    """Execute a review.

    Delegates to ReviewFrameworkService.review() which handles the full
    orchestration including agent selection, consensus, and persistence.
    """
    service = get_default_review_framework_service()

    # Convert transport request to domain request
    domain_request = ReviewRequest(
        artefact=request.artefact,
        reviewers=request.reviewers,
        consensus_mode=request.consensus_mode,
        execution_mode=request.execution_mode,
        trace_id=request.trace_id,
        parent_span_id=request.parent_span_id,
        user_id=request.user_id,
        tenant_id=request.tenant_id,
        agent_config=request.agent_config,
    )

    try:
        report = service.review(domain_request)
        return ReviewResponseBody(report=report)
    except FeatureDisabledError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Review framework is disabled (set REVIEW_FRAMEWORK_ENABLED=1)",
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Review execution failed: {str(e)}",
        )
