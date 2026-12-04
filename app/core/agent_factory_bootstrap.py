"""Agent Factory startup wiring (thin; logic lives in common_lib)."""

from __future__ import annotations

from typing import Any


def bind_agent_factory_config_service() -> Any:
    """Bind the ConfigService singleton to the application database.

    Tenant flags and hierarchical config must survive restarts, so startup
    installs a database-backed service instead of the in-memory default.
    """
    from common_lib.modules.agent_factory.config.service import bind_config_service

    return bind_config_service()
