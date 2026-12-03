"""Transport error mapping (rule 10/G8). common_lib typed errors -> HTTP."""

from __future__ import annotations

from fastapi import HTTPException

from common_lib.modules.etrm.errors import EtrmError


def http_error(exc: BaseException, prefix: str = "") -> HTTPException:
    if isinstance(exc, EtrmError):
        return HTTPException(
            status_code=getattr(exc, "status_hint", 400),
            detail={
                "code": exc.code,
                "message": f"{prefix}{exc.message}",
                "details": exc.details,
            },
        )
    return HTTPException(
        status_code=500,
        detail={"code": "etrm_internal_error", "message": f"{prefix}{exc}"},
    )
