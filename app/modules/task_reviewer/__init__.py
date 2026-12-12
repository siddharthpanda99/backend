"""Task Reviewer API module.

Thin FastAPI transport layer for the review_framework capability.
All business logic lives in common_lib.modules.orchestration.review_framework.
"""

from .routes import router as task_reviewer_router

__all__ = ["task_reviewer_router"]
