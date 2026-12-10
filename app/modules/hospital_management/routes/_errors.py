"""Map hospital management domain errors to HTTP responses.

The domain errors live in ``common_lib`` and carry a stable ``status_hint``; this
module is the only place that turns them into HTTP. ``common_lib`` performs no
HTTP (G1 / rule 07).
"""

from __future__ import annotations

import logging

from fastapi import HTTPException

from common_lib.modules.hospital_management.core.errors import HospitalManagementError

logger = logging.getLogger(__name__)


def http_error(exc: Exception) -> HTTPException:
    """Return the HTTP exception for a domain error.

    A domain error uses its own ``status_hint`` and its ``to_dict()`` payload, so
    the client gets a stable ``code`` and structured details.

    A non-domain exception becomes a 500 with no message: it may contain patient
    data, and it is not the client's business to see it.
    """
    if isinstance(exc, HTTPException):
        return exc

    if isinstance(exc, HospitalManagementError):
        return HTTPException(status_code=exc.status_hint, detail=exc.to_dict())

    # Keep the traceback in the log. The response stays generic because the
    # message may contain patient data.
    logger.exception("hospital_management route failed: %s", type(exc).__name__)
    return HTTPException(status_code=500, detail={"error": "hospital_management_error"})


__all__ = ["http_error"]
