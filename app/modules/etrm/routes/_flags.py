"""ETRM transport flag guards (G9; rule 13). Fail-closed; 503."""

from __future__ import annotations

from fastapi import HTTPException

from common_lib.modules.etrm import flags

MASTER_FLAG = flags.FLAG_ENABLED


def _require(condition: bool, flag: str) -> None:
    if not condition:
        raise HTTPException(
            status_code=503,
            detail=f"ETRM capability '{flag}' is disabled (set {flag}=true)",
        )


def require_etrm() -> None:
    _require(flags.enabled(), flags.FLAG_ENABLED)


def require_capability(capability: str) -> None:
    require_etrm()
    _require(
        flags.capability_enabled(capability),
        flags.CAPABILITY_FLAGS.get(capability, f"etrm.{capability}"),
    )


def require_schema() -> None:
    require_capability("schema")


def require_persistence() -> None:
    require_capability("persistence")


def flag_state() -> dict:
    return {"enabled": flags.enabled(), "flags": dict(flags.FLAGS)}
