"""Open Code Review Routes Package."""

from app.modules.open_code_review.routes import diff_notes_routes
from app.modules.open_code_review.routes.router import router

__all__ = ["diff_notes_routes", "router"]
