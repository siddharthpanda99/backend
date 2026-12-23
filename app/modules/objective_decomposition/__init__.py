"""Objective Decomposition — REST API module.

Thin router layer over ``common_lib.modules.objective_decomposition``.
Mounted at ``/api/v1/objective-decomposition``; feature-flag gated by
``objective_decomposition.enabled`` (OFF by default, fail-closed).
"""

from app.modules.objective_decomposition.routes import router

__all__ = ["router"]
