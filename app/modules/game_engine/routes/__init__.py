"""TerraForge Routes — thin API layer delegating to common_lib services."""

from __future__ import annotations

from app.modules.game_engine.routes.arena_ws_router import (
    router as arena_router,
)
from app.modules.game_engine.routes.customization_router import (
    router as customization_router,
)
from app.modules.game_engine.routes.mechanics_router import (
    router as mechanics_router,
)
from app.modules.game_engine.routes.router import router as world_dynamics_router
from app.modules.game_engine.routes.terraforge_router import router

__all__ = [
    "arena_router",
    "customization_router",
    "mechanics_router",
    "router",
    "world_dynamics_router",
]
