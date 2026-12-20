"""Thin transport for ``nex_engine`` data packs (rule 07).

Handlers parse input, call exactly one ``NexEngineService`` method, and
translate typed ``nex_engine`` exceptions at the boundary:

- ``CapabilityDeniedError`` (restore flag OFF) → 403
- ``ApprovalRequiredError`` (foreign unsigned pack) → 403
- ``SignatureError`` (signing enforcement ON, pack unsigned/invalid/test-key) → 403
- ``ManifestSchemaError`` / ``InvalidArgumentError`` → 400
- ``DomainUnavailableError`` → 503
- ``RestoreError`` → 409
- other ``NexEngineError`` → 400

All business logic (inventory, export packing, restore planning and
execution, flag/approval/PII gates, snapshots) lives in
``common_lib.modules.nex_engine``; this module contains no logic beyond
request shaping and error translation.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import logging
import re
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from common_lib.modules.nex_engine.exceptions import (
    ApprovalRequiredError,
    CapabilityDeniedError,
    DomainUnavailableError,
    ExecutionError,
    InvalidArgumentError,
    ManifestSchemaError,
    NexEngineError,
    PackageNotFoundError,
    RestoreError,
    SignatureError,
)
from common_lib.modules.nex_engine.service import (
    NexEngineService,
    resolve_production_signing_key,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["NEX Engine"])


def _service() -> NexEngineService:
    return NexEngineService()


def _translate(exc: NexEngineError) -> HTTPException:
    if isinstance(exc, PackageNotFoundError):
        return HTTPException(
            status_code=404, detail={"error": exc.message, "details": exc.details}
        )
    if isinstance(exc, ExecutionError):
        return HTTPException(
            status_code=502, detail={"error": exc.message, "details": exc.details}
        )
    if isinstance(exc, (CapabilityDeniedError, ApprovalRequiredError, SignatureError)):
        return HTTPException(
            status_code=403, detail={"error": exc.message, "details": exc.details}
        )
    if isinstance(exc, DomainUnavailableError):
        return HTTPException(
            status_code=503, detail={"error": exc.message, "details": exc.details}
        )
    if isinstance(exc, RestoreError):
        return HTTPException(
            status_code=409, detail={"error": exc.message, "details": exc.details}
        )
    if isinstance(exc, (ManifestSchemaError, InvalidArgumentError)):
        return HTTPException(
            status_code=400, detail={"error": exc.message, "details": exc.details}
        )
    return HTTPException(
        status_code=400, detail={"error": exc.message, "details": exc.details}
    )


def _decode_b64(value: str | None, *, field_name: str) -> bytes | None:
    if value is None or value == "":
        return None
    try:
        return base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(
            status_code=400, detail={"error": f"{field_name} is not valid base64"}
        ) from exc


class InventoryRequest(BaseModel):
    tenant_id: str | None = Field(default=None, description="Caller-context tenant id.")


class PackRequest(BaseModel):
    selection: dict[str, Any] | None = Field(
        default=None, description="Selection manifest ({sections: {...}})."
    )
    include_pii: bool = Field(
        default=False, description="Explicitly opt in PII domains (chats) at export."
    )
    tenant_id: str | None = Field(default=None, description="Caller-context tenant id.")
    title: str | None = Field(default=None, description="Pack title.")


# Snapshot ids are pack ids minted by NexEngineService._snapshot_affected_scopes
# (``nxf_<instance>_<hex>``) or the ``snapshot_<hex>`` fallback. The strict
# pattern doubles as the path-traversal guard for the fetch endpoint below.
_SNAPSHOT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")


class RestorePreviewRequest(BaseModel):
    data_b64: str = Field(description="Base64-encoded .nxf data-pack bytes.")
    selection: dict[str, Any] | None = Field(
        default=None, description="Selection manifest."
    )
    key_b64: str | None = Field(
        default=None, description="Optional base64 signing key."
    )
    include_pii: bool = Field(
        default=False, description="Treat PII sections as selected."
    )
    tenant_id: str | None = Field(default=None, description="Caller-context tenant id.")


class RestoreRequest(BaseModel):
    data_b64: str = Field(description="Base64-encoded .nxf data-pack bytes.")
    selection: dict[str, Any] | None = Field(
        default=None, description="Selection manifest."
    )
    key_b64: str | None = Field(
        default=None, description="Optional base64 signing key."
    )
    include_pii: bool = Field(
        default=False, description="Explicitly restore PII sections."
    )
    approved: bool = Field(
        default=False, description="Approve foreign/unverified packs."
    )
    skip_snapshot: bool = Field(
        default=False, description="Skip pre-restore snapshot (explicit override)."
    )
    tenant_id: str | None = Field(default=None, description="Caller-context tenant id.")


def _ctx(tenant_id: str | None) -> Any:
    if not tenant_id:
        return None
    from common_lib.modules.nex_engine.exporters.registry import NexContext

    return NexContext(tenant_id=tenant_id)


@router.post("/inventory")
async def inventory(req: InventoryRequest) -> dict[str, Any]:
    """Live per-domain inventory for the export/restore pickers."""
    try:
        return _service().inventory(_ctx(req.tenant_id))
    except NexEngineError as exc:
        raise _translate(exc) from exc


@router.post("/pack")
async def pack(req: PackRequest) -> dict[str, Any]:
    """Export a selective data-pack slice, server-signed when a key resolves.

    Thin wiring over ``NexEngineService.pack_sections`` (the same method the
    ``nex.pack_sections`` @node wraps): the platform signing key is resolved
    server-side via the credentials port (``config.ini [keys]``
    ``nex_engine_signing_key``) and used with key id ``platform``. When no
    key is configured the pack is unsigned and ``signed`` is ``false`` in
    the response — the UI must surface that honestly (foreign approval on
    restore), never imply a signature exists.
    """
    try:
        signing_key = resolve_production_signing_key()
        data = _service().pack_sections(
            req.selection or {},
            ctx=_ctx(req.tenant_id),
            include_pii=req.include_pii,
            signing_key=signing_key,
            key_id="platform" if signing_key is not None else None,
            title=req.title or "nex_engine data-pack slice",
        )
    except NexEngineError as exc:
        raise _translate(exc) from exc
    return {
        "data_b64": base64.b64encode(data).decode("ascii"),
        "sha256": hashlib.sha256(data).hexdigest(),
        "sizeBytes": len(data),
        "signed": signing_key is not None,
        "keyId": "platform" if signing_key is not None else None,
    }


def _snapshots_dir(tenant_id: str | None) -> Any:
    from common_lib.modules.nex_engine.exporters.registry import NexContext

    ctx = NexContext(tenant_id=tenant_id) if tenant_id else NexContext()
    return ctx.pack_store_dir() / "snapshots"


@router.get("/snapshots")
async def list_snapshots(tenant_id: str | None = None) -> dict[str, Any]:
    """List pre-restore snapshot packs (ids + sizes) for the Export Center."""
    snapshots_dir = _snapshots_dir(tenant_id)
    snapshots: list[dict[str, Any]] = []
    if snapshots_dir.is_dir():
        for path in sorted(snapshots_dir.glob("*.nxf")):
            stat = path.stat()
            snapshots.append(
                {
                    "snapshotId": path.stem,
                    "sizeBytes": stat.st_size,
                    "modifiedAt": stat.st_mtime,
                }
            )
    return {"snapshots": snapshots}


@router.get("/snapshots/{snapshot_id}")
async def get_snapshot(
    snapshot_id: str, tenant_id: str | None = None
) -> dict[str, Any]:
    """Fetch one snapshot pack's bytes (base64) for rollback via /restore."""
    if not _SNAPSHOT_ID_RE.match(snapshot_id):
        raise HTTPException(status_code=400, detail={"error": "invalid snapshot id"})
    path = _snapshots_dir(tenant_id) / f"{snapshot_id}.nxf"
    if not path.is_file():
        raise HTTPException(status_code=404, detail={"error": "snapshot not found"})
    data = path.read_bytes()
    return {
        "snapshotId": snapshot_id,
        "data_b64": base64.b64encode(data).decode("ascii"),
        "sha256": hashlib.sha256(data).hexdigest(),
        "sizeBytes": len(data),
    }


@router.post("/restore-preview")
async def restore_preview(req: RestorePreviewRequest) -> dict[str, Any]:
    """Dry-run restore plan (read-only)."""
    try:
        data = _decode_b64(req.data_b64, field_name="data_b64")
        if data is None:
            raise HTTPException(
                status_code=400, detail={"error": "data_b64 is required"}
            )
        return _service().restore_preview(
            data,
            req.selection or {},
            ctx=_ctx(req.tenant_id),
            signing_key=_decode_b64(req.key_b64, field_name="key_b64"),
            include_pii=req.include_pii,
        )
    except NexEngineError as exc:
        raise _translate(exc) from exc


class PlanRequest(BaseModel):
    data_b64: str = Field(description="Base64-encoded .nxf executable-pack bytes.")
    inputs: dict[str, Any] | None = Field(
        default=None,
        description="Entrypoint inputs (workflow inputs or task template values).",
    )
    key_b64: str | None = Field(
        default=None, description="Optional base64 signing key."
    )
    granted_capabilities: list[str] | None = Field(
        default=None, description="Granted capabilities for plan accounting."
    )
    entrypoint_id: str | None = Field(
        default=None,
        description="Entrypoint id (default: first executable — workflow-graph, task-def, or event-subscriptions).",
    )
    tenant_id: str | None = Field(default=None, description="Caller-context tenant id.")


class ExecuteRequest(BaseModel):
    data_b64: str = Field(description="Base64-encoded .nxf executable-pack bytes.")
    inputs: dict[str, Any] | None = Field(
        default=None,
        description="Entrypoint inputs (workflow inputs or task template values).",
    )
    key_b64: str | None = Field(
        default=None, description="Optional base64 signing key."
    )
    approved: bool = Field(
        default=False, description="Approve foreign/unverified packs."
    )
    granted_capabilities: list[str] | None = Field(
        default=None, description="Granted capabilities (required ⊄ granted → 403)."
    )
    selection: dict[str, Any] | None = Field(
        default=None,
        description="Composite restore selection (restore runs before execute).",
    )
    entrypoint_id: str | None = Field(
        default=None,
        description="Entrypoint id (default: first executable — workflow-graph, task-def, or event-subscriptions).",
    )
    plan_hash: str | None = Field(
        default=None, description="Optional planHash pin from /plan (TOCTOU guard)."
    )
    trace_id: str | None = Field(default=None, description="Optional caller trace id.")
    tenant_id: str | None = Field(default=None, description="Caller-context tenant id.")


@router.post("/plan")
async def plan_execution(req: PlanRequest) -> dict[str, Any]:
    """Dry-run execution plan (read-only; zero side effects)."""
    try:
        data = _decode_b64(req.data_b64, field_name="data_b64")
        if data is None:
            raise HTTPException(
                status_code=400, detail={"error": "data_b64 is required"}
            )
        return _service().plan_execution(
            data,
            req.inputs or {},
            ctx=_ctx(req.tenant_id),
            signing_key=_decode_b64(req.key_b64, field_name="key_b64"),
            granted_capabilities=req.granted_capabilities,
            entrypoint_id=req.entrypoint_id,
        )
    except NexEngineError as exc:
        raise _translate(exc) from exc


@router.post("/execute")
async def execute_pack(req: ExecuteRequest) -> dict[str, Any]:
    """Execute a pack entrypoint by kind — workflow-graph/task-def/event-subscriptions (flag-gated; typed 403/400/502)."""
    try:
        data = _decode_b64(req.data_b64, field_name="data_b64")
        if data is None:
            raise HTTPException(
                status_code=400, detail={"error": "data_b64 is required"}
            )
        trace_context = {"trace_id": req.trace_id} if req.trace_id else None
        return _service().execute(
            data,
            req.inputs or {},
            ctx=_ctx(req.tenant_id),
            signing_key=_decode_b64(req.key_b64, field_name="key_b64"),
            approved=req.approved,
            granted_capabilities=req.granted_capabilities,
            selection=req.selection,
            trace_context=trace_context,
            entrypoint_id=req.entrypoint_id,
            expected_plan_hash=req.plan_hash,
        )
    except NexEngineError as exc:
        raise _translate(exc) from exc


@router.get("/packages")
async def list_packages(
    kind: str | None = None,
    pack_kind: str | None = None,
    signed: bool | None = None,
    sensitivity: str | None = None,
    tenant_id: str | None = None,
) -> dict[str, Any]:
    """Phase-8 package library list from registry DB rows (thin delegate).

    Filters: ``kind`` (manifest kind), ``pack_kind`` (packKind),
    ``signed`` (signature section present), ``sensitivity`` (highest
    declared section sensitivity). No filesystem scan.
    """
    try:
        return _service().list_packages(
            _ctx(tenant_id),
            tenant_id=tenant_id,
            kind=kind,
            pack_kind=pack_kind,
            signed=signed,
            sensitivity=sensitivity,
        )
    except NexEngineError as exc:
        raise _translate(exc) from exc


@router.get("/packages/{package_id}")
async def package_info(
    package_id: str,
    tenant_id: str | None = None,
    include_payloads: bool = False,
) -> dict[str, Any]:
    """One registered pack's detail (manifest summary via inspect; 404 when unknown)."""
    try:
        return _service().package_info(
            package_id,
            _ctx(tenant_id),
            tenant_id=tenant_id,
            include_payloads=include_payloads,
        )
    except NexEngineError as exc:
        raise _translate(exc) from exc


@router.post("/restore")
async def restore(req: RestoreRequest) -> dict[str, Any]:
    """Selectively restore a data pack (flag-gated; refuses with typed 403)."""
    try:
        data = _decode_b64(req.data_b64, field_name="data_b64")
        if data is None:
            raise HTTPException(
                status_code=400, detail={"error": "data_b64 is required"}
            )
        return _service().restore(
            data,
            req.selection or {},
            ctx=_ctx(req.tenant_id),
            signing_key=_decode_b64(req.key_b64, field_name="key_b64"),
            include_pii=req.include_pii,
            approved=req.approved,
            skip_snapshot=req.skip_snapshot,
        )
    except NexEngineError as exc:
        raise _translate(exc) from exc
