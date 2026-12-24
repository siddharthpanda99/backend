"""Map hospital management domain errors to HTTP responses.

The domain errors live in ``common_lib`` and carry a stable ``status_hint``; this
module is the only place that turns them into HTTP. ``common_lib`` performs no
HTTP (G1 / rule 07).

Routes return the response directly instead of raising ``HTTPException``. The
platform's global HTTP handler renders ``str(detail)`` as the message, which
turns a domain payload into a Python dict string. A direct ``JSONResponse``
keeps the module envelope as clean JSON, in this app and in a bare test app.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import HTTPException
from fastapi.responses import JSONResponse

from common_lib.modules.app_builder.usecases.apps.hospital_management.core.errors import HospitalManagementError

logger = logging.getLogger(__name__)


def error_response(exc: Exception) -> JSONResponse:
    """Return the HTTP response for a domain error.

    A domain error uses its own ``status_hint`` and its ``to_dict()`` payload, so
    the client gets a stable ``code`` and structured details.

    A non-domain exception becomes a 500 with no message: it may contain patient
    data, and it is not the client's business to see it.
    """
    if isinstance(exc, HTTPException):
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": f"HTTP_{exc.status_code}",
                "message": str(exc.detail),
                "status_hint": exc.status_code,
                "details": {},
            },
        )

    if isinstance(exc, HospitalManagementError):
        return JSONResponse(status_code=exc.status_hint, content=exc.to_dict())

    # Keep the traceback in the log. The response stays generic because the
    # message may contain patient data.
    logger.exception("hospital_management route failed: %s", type(exc).__name__)
    payload: dict[str, Any] = {
        "error": "hospital_management_error",
        "message": "The hospital management request failed.",
        "status_hint": 500,
        "details": {},
    }
    return JSONResponse(status_code=500, content=payload)


__all__ = ["error_response"]
