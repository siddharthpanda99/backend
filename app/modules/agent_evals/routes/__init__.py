"""Thin routes for `agent_evals` (rule 07/16).

Re-export ``router``. No business logic. No schema. No FastAPI in `common_lib`.
Feature flag ``agent_evals.enabled`` OFF. Absolute imports only.
"""

from __future__ import annotations

from app.modules.agent_evals.routes.router import router

__all__ = ["router"]
