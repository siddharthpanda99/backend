"""Game Configurator Backend module — thin transport only (rule 07).

All logic lives in ``common_lib.modules.game_configurator``; this
package only re-exports the router mounted by ``ROUTER_DEFINITIONS``.
"""

from __future__ import annotations

from app.modules.game_configurator.routes import router

__all__ = ["router"]
