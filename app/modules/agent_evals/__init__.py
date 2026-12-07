"""Agent Evals transport module (thin FastAPI layer; rule 07).

All business logic lives in ``common_lib.modules.agent_evals``. This package only
mounts a thin ``APIRouter`` that reuses ``AgentEvalsService`` + ``agent_evals.nodes``.
No schema/DB/Alembic. No ``common_lib`` FastAPI. Feature flag
``agent_evals.enabled`` OFF by default (fail-closed; flag -> HTTP 404 typed
``FeatureDisabledError``). No duplicate ``evaluation`` / ``hitl`` module.
"""

from __future__ import annotations

from app.modules.agent_evals.routes import router

__all__ = ["router"]
