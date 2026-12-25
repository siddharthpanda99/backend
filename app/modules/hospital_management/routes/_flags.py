"""Feature-flag guards for the hospital management transport surface (G9 / rule 13).

Fail-closed: the flags resolver returns ``False`` when the flag machinery is
unreachable, so an outage disables the surface instead of exposing it.

Call a guard first. A guard placed after the work is not a gate.
"""

from __future__ import annotations

from common_lib.modules.app_builder.usecases.apps.hospital_management.core import flags
from common_lib.modules.app_builder.usecases.apps.hospital_management.core.errors import (
    HMFeatureDisabled,
)

MASTER_FLAG = flags.FLAG_ENABLED


def _require(condition: bool, flag: str) -> None:
    if not condition:
        raise HMFeatureDisabled(
            f"Hospital management capability '{flag}' is disabled "
            f"(set {flag}=true to enable)",
            capability=flag,
        )


def require_hospital(tenant_id: str | None = None) -> None:
    """Master gate for the whole surface."""
    _require(flags.enabled(), flags.FLAG_ENABLED)


def require_persistence(tenant_id: str | None = None) -> None:
    """Writes need the master flag and the persistence flag."""
    require_hospital()
    _require(flags.persistence_enabled(), flags.FLAG_PERSISTENCE)


def require_intake(tenant_id: str | None = None) -> None:
    """Intake needs the master flag, persistence, and the encounters flag."""
    require_persistence()
    _require(flags.encounters_enabled(), flags.FLAG_ENCOUNTERS)


def require_orders(tenant_id: str | None = None) -> None:
    """Orders need the master flag, persistence, and the orders flag."""
    require_persistence()
    _require(flags.orders_enabled(), flags.FLAG_ORDERS)


def require_schema(tenant_id: str | None = None) -> None:
    """Schema-definition reads/writes need master + schema flags."""
    require_hospital()
    _require(flags.schema_enabled(), flags.FLAG_SCHEMA)


def flag_state() -> dict[str, bool]:
    """Ungated introspection so an operator can ask 'is it on?' when it is off."""
    return flags.snapshot()


__all__ = [
    "require_hospital",
    "require_persistence",
    "require_intake",
    "require_orders",
    "require_schema",
    "flag_state",
]
