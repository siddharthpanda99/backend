"""
App Ecosystem — FLOWVERIF Usecase Registry Routes (thin delegates)

Mounted under the ecosystem router, so the final URLs are
``/api/v1/ecosystem/usecases`` (+ ``/{slug}``, ``/{slug}/resources``,
``/{slug}/launch-context``, ``POST /register``). All logic lives in
``common_lib.modules.app_builder.usecases``; these handlers only parse
input, delegate, and translate typed errors to HTTP codes. The
image-processing usecases router is a separate surface and is untouched.
"""

import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from common_lib.modules.app_builder.usecases.schemas import (
    UsecaseManifestError,
    UsecaseNotFoundError,
    UsecaseRegistryError,
)
from common_lib.modules.app_builder.usecases.service import UsecaseRegistryService
from common_lib.modules.data_storage.database.connection import get_session

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/usecases", tags=["Ecosystem — Usecases"])
service = UsecaseRegistryService()


def _translate(exc: Exception) -> HTTPException:
    if isinstance(exc, UsecaseNotFoundError):
        return HTTPException(status_code=404, detail=exc.message)
    if isinstance(exc, UsecaseManifestError):
        return HTTPException(status_code=422, detail=exc.message)
    if isinstance(exc, ValueError):
        return HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, UsecaseRegistryError):
        return HTTPException(status_code=500, detail=exc.message)
    return HTTPException(status_code=500, detail=str(exc))


@router.get("/")
async def list_usecases():
    """List all registered FLOWVERIF usecase manifests (disk-read, no DB)."""
    try:
        return {
            "usecases": service.list_usecases(),
            "warnings": service.pack_warnings(),
        }
    except UsecaseRegistryError as exc:
        raise _translate(exc) from exc


@router.get("/{slug}")
async def get_usecase(slug: str):
    """Get one usecase manifest by slug (FQ id also accepted by the service)."""
    try:
        return service.get_usecase(slug)
    except UsecaseRegistryError as exc:
        raise _translate(exc) from exc


@router.get("/{slug}/resources")
async def list_usecase_resources(slug: str):
    """Tagged index-only resource list (workflows/nodes/data) for a usecase."""
    try:
        return service.list_resources(slug)
    except UsecaseRegistryError as exc:
        raise _translate(exc) from exc


@router.get("/{slug}/launch-context")
async def usecase_launch_context(slug: str, flow_id: str | None = Query(None)):
    """Chat-dock launch bundle (tools_allow/modules/kb/page/pack), per tier."""
    try:
        return service.launch_context(slug, flow_id=flow_id)
    except UsecaseRegistryError as exc:
        raise _translate(exc) from exc


@router.post("/register")
async def register_usecases(db: Session = Depends(get_session)):
    """Idempotently upsert Ecosystem AppRecords for all usecases (category usecase)."""
    try:
        return service.register_usecases(db)
    except (UsecaseRegistryError, ValueError) as exc:
        raise _translate(exc) from exc
