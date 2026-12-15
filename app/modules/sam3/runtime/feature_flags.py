"""Env kill-switch for SAM3 inference inside the API process.

``SAM3_ENABLED=0`` (alias ``SAM3_SCHEDULER_ENABLED=0``) disables every
model-loading SAM3 entry point in this process: the segment/batch/
session-action routes return 503 and the job executors fail fast,
without importing or building the model. Read-only endpoints (model
status, feature catalog, job/session lookups) stay available. Unset or
truthy = enabled (current behaviour). Read at call time, not import
time, so the value is whatever the process was launched with.
"""

from __future__ import annotations

import logging
import os

from fastapi import HTTPException

logger = logging.getLogger(__name__)

_TRUTHY = {"1", "true", "yes", "on", "enabled"}
_FALSY = {"0", "false", "no", "off", "disabled", ""}

#: Canonical env var, then the QA/demo alias.
_ENV_VARS = ("SAM3_ENABLED", "SAM3_SCHEDULER_ENABLED")

SAM3_DISABLED_DETAIL = (
    "SAM3 inference is disabled in this process "
    "(SAM3_ENABLED=0 / SAM3_SCHEDULER_ENABLED=0); the model is not "
    "loaded. Unset it (or set =1) and restart to re-enable."
)


def _explicit_state(name: str) -> bool | None:
    raw = os.getenv(name)
    if raw is None:
        return None
    val = raw.strip().lower()
    if val in _TRUTHY:
        return True
    if val in _FALSY:
        return False
    logger.warning("Unrecognised value %r for %s; treating as enabled", raw, name)
    return None


def sam3_inference_enabled() -> bool:
    """False only when an env var explicitly disables SAM3 inference."""
    for name in _ENV_VARS:
        if _explicit_state(name) is False:
            return False
    return True


def require_sam3_inference_enabled() -> None:
    """Raise 503 when SAM3 inference is env-disabled (router entry points)."""
    if not sam3_inference_enabled():
        raise HTTPException(status_code=503, detail=SAM3_DISABLED_DETAIL)


__all__ = [
    "SAM3_DISABLED_DETAIL",
    "require_sam3_inference_enabled",
    "sam3_inference_enabled",
]
