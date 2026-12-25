"""Agent Lifecycle transport module — thin router only.

All business logic lives in :mod:`common_lib.modules.agent_lifecycle`.
This module only provides the FastAPI transport layer (rule G7).
"""

from app.modules.agent_lifecycle.routes import router  # noqa: F401

__all__ = ["router"]
