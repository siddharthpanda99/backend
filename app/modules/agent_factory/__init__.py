"""Agent Factory module for Backend.

Routers are registered at runtime by ``app.core.routers.register_routers``
via lazy ``from app.modules.agent_factory.<feature>.routes import router``
factories. The package-level re-exports below are absolute (no relative
imports) and do not create any tables; services are constructed inside each
``routes`` module with the shared ``get_agent_factory_engine()`` (nexus_db).
"""

from app.modules.agent_factory.missions.routes import router as missions_router
from app.modules.agent_factory.agents.routes import router as agents_router
from app.modules.agent_factory.work_items.routes import router as work_items_router
from app.modules.agent_factory.formulas.routes import router as formulas_router
from app.modules.agent_factory.convoys.routes import router as convoys_router
from app.modules.agent_factory.events.routes import router as events_router

__all__ = [
    "missions_router",
    "agents_router",
    "work_items_router",
    "formulas_router",
    "convoys_router",
    "events_router",
]
