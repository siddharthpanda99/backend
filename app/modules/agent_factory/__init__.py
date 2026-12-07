"""Agent Factory module for Backend.

Routers are registered at runtime by ``app.core.routers.register_routers``
via lazy ``from app.modules.agent_factory.<feature>.routes import router``
factories.  The package-level re-exports below are lazy so importing one
submodule never builds every sibling router (and its database service) as a
collection-time side effect.
"""

from __future__ import annotations

from importlib import import_module
from typing import Any

_EXPORTS = {
    "missions_router": ("app.modules.agent_factory.missions.routes", "router"),
    "agents_router": ("app.modules.agent_factory.agents.routes", "router"),
    "work_items_router": ("app.modules.agent_factory.work_items.routes", "router"),
    "formulas_router": ("app.modules.agent_factory.formulas.routes", "router"),
    "convoys_router": ("app.modules.agent_factory.convoys.routes", "router"),
    "events_router": ("app.modules.agent_factory.events.routes", "router"),
    "orchestration_router": (
        "app.modules.agent_factory.orchestration.routes",
        "router",
    ),
}

__all__ = list(_EXPORTS)


def __getattr__(name: str) -> Any:
    try:
        module_name, attribute = _EXPORTS[name]
    except KeyError as exc:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}") from exc
    value = getattr(import_module(module_name), attribute)
    globals()[name] = value
    return value
