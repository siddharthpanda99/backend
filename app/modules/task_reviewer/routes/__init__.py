"""Task Reviewer API routes.

The combined router carries no prefix of its own — the mount prefix
(``/task-reviewer``) is declared once in
``Backend/app/core/routers.py`` ``ROUTER_DEFINITIONS``. Sub-routers
own the ``/review``, ``/kits``, and ``/runs`` segments.
"""

from fastapi import APIRouter

from common_lib.modules.orchestration.review_framework import (
    get_default_review_framework_service,
)

from .kit_routes import router as kit_router
from .review_routes import router as review_router
from .run_routes import router as run_router

router = APIRouter(tags=["task-reviewer"])
router.include_router(review_router)
router.include_router(kit_router)
router.include_router(run_router)


@router.get("/health")
async def health_check() -> dict:
    """Framework health snapshot (flag state, kit count, version)."""
    return get_default_review_framework_service().health()


__all__ = ["router"]
