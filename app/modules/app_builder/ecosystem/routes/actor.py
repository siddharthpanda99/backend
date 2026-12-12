"""
Canonical ecosystem — shared actor / app-key resolution helpers.

``resolve_actor_user_id`` mirrors the schema-stack
``ecosystem_utils.resolve_actor_user_id`` (Batch 3) so ported ecosystem
routes resolve the acting user identically. ``resolve_app_key`` implements
Batch 4 slug transparency at the transport boundary: a slug-or-id key is
canonicalised to the app's primary-key id when the app exists; unknown
keys pass through verbatim (preserving the schema stack's orphan-key
behaviour for listing-style flows).
"""

import logging

from fastapi import HTTPException, Request, status
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

_DEV_FALLBACK_USER_ID = "dev-user"


def resolve_actor_user_id(request: Request, *, required: bool = True):
    """Resolve the acting user id (authz -> identity -> state -> DEV fallback)."""
    authz = getattr(request.state, "authz", None)
    if authz is not None:
        subject_id = getattr(authz, "subject_id", None) or ""
        if subject_id and subject_id != "anonymous":
            return str(subject_id)

    identity = getattr(request.state, "identity", None)
    if identity is not None:
        for attr in ("subject_id", "user_id", "id"):
            value = getattr(identity, attr, None)
            if value:
                return str(value)

    user_id = getattr(request.state, "user_id", None)
    if user_id:
        return str(user_id)

    if not required:
        return None

    from app.core.settings import get_settings

    if get_settings().DEV_MODE:
        return _DEV_FALLBACK_USER_ID

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentication required",
    )


def resolve_app_key(db: Session, app_key: str) -> str:
    """Canonicalise a slug-or-id app key to the app PK id when resolvable."""
    from common_lib.modules.app_builder.ecosystem.service import EcosystemService

    app = EcosystemService().resolve_app(db, app_key)
    return app.id if app is not None else app_key
