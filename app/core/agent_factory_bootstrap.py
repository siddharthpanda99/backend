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


def seed_agent_factory_team_templates(tenant_id: str = "default") -> int:
    """Seed the built-in NAOE team templates when Agent Factory is enabled.

    Idempotent: already-present built-ins are left untouched. Returns the number
    of rows created (0 when disabled or already seeded).
    """
    from common_lib.modules.common.feature_flags import is_enabled

    try:
        if not (is_enabled("agent_factory") and is_enabled("agent_factory.agents")):
            return 0
    except Exception:  # noqa: BLE001 - seeding must never abort startup
        return 0

    from common_lib.modules.agent_factory.db import get_agent_factory_engine
    from common_lib.modules.agent_factory.teams.service import TeamService

    return TeamService(engine=get_agent_factory_engine()).ensure_builtin_templates(
        tenant_id
    )


def seed_agent_factory_swarm_compositions(tenant_id: str = "default") -> int:
    """Seed the built-in reusable swarm compositions when the swarm is enabled.

    Idempotent by name; returns the number of compositions created.
    """
    from common_lib.modules.common.feature_flags import is_enabled

    try:
        if not (is_enabled("agent_factory") and is_enabled("agent_factory.swarm")):
            return 0
    except Exception:  # noqa: BLE001 - seeding must never abort startup
        return 0

    from common_lib.modules.agent_factory.db import get_agent_factory_engine
    from common_lib.modules.agent_factory.swarm.service import SwarmService

    return SwarmService(engine=get_agent_factory_engine()).ensure_builtin_compositions(
        tenant_id
    )
