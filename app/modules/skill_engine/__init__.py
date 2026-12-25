"""Skill Engine transport module — thin router only.

All business logic lives in :mod:`common_lib.modules.skill_engine`.
This module only provides the FastAPI transport layer (rule G7).
"""

from app.modules.skill_engine.routes import router  # noqa: F401

__all__ = ["router"]
