"""Causal chain & contradiction persistence API routes (SSOT §10).

Thin transport layer over
``common_lib.modules.memory.memory_causal_persistence``. All business logic
lives in common_lib; this module only parses input, calls the service, shapes
Pydantic responses, and translates typed exceptions to HTTP.

Feature-gated by ``MEMORY_CAUSAL_CHAINS`` (fail-closed, OFF by default) at the
entry point, with a second fine-grained per-tenant check inside the service.

Rule 04: absolute imports only. Rule 07: no business logic here — thin delegate
to common_lib. Rule 10: typed exceptions translated at the boundary. Rule 11:
structured logging on failure.
"""

from __future__ import annotations

import logging
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from common_lib.modules.memory.memory_causal_persistence.exceptions import (
    CausalLinkError,
    ContradictionError,
)
from common_lib.modules.memory.memory_causal_persistence.service import (
    get_causal_link_service,
    get_contradiction_service,
)
from common_lib.modules.memory.flags import MEMORY_CAUSAL_CHAINS
from common_lib.modules.common.feature_flags import is_enabled_fail_closed

router = APIRouter(tags=["memory_causal_persistence"])
logger = logging.getLogger(__name__)


def _require_causal_chains_flag() -> None:
    """Fail-closed gate: 403 when MEMORY_CAUSAL_CHAINS is not enabled."""
    if not is_enabled_fail_closed(MEMORY_CAUSAL_CHAINS):
        raise HTTPException(
            status_code=403,
            detail=f"{MEMORY_CAUSAL_CHAINS} is OFF (fail-closed)",
        )


def _translate_error(exc: Exception) -> HTTPException:
    """Map common_lib typed exceptions to HTTP status codes."""
    msg = getattr(exc, "message", str(exc))
    if "is OFF" in msg or "fail-closed" in msg:
        return HTTPException(status_code=403, detail=msg)
    if "not found" in msg.lower():
        return HTTPException(status_code=404, detail=msg)
    if "must be in [0, 1]" in msg or "required" in msg.lower():
        return HTTPException(status_code=400, detail=msg)
    return HTTPException(status_code=500, detail=msg)


# ---------------------------------------------------------------------------
# Request / response models
# ---------------------------------------------------------------------------


class CausalLinkRequest(BaseModel):
    from_memory_id: str
    to_memory_id: str
    link_type: str = "causes"
    weight: float = Field(default=0.5, ge=0.0, le=1.0)
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    tenant_id: Optional[str] = None


class CausalLinkResponse(BaseModel):
    link_id: str
    from_memory_id: str
    to_memory_id: str
    link_type: str
    weight: float
    confidence: float
    tenant_id: Optional[str] = None
    created_at: Optional[str] = None


class CausalLinksResponse(BaseModel):
    links: list[dict[str, Any]]
    count: int
    tenant_id: Optional[str] = None


class CausalChainResponse(BaseModel):
    chain: list[str]
    chain_length: int
    start_memory_id: str
    end_memory_id: str
    tenant_id: Optional[str] = None


class ContradictionRequest(BaseModel):
    memory_a_id: str
    memory_b_id: str
    contradiction_type: str = "direct_contradiction"
    severity: str = "medium"
    domain: str = "general"
    tenant_id: Optional[str] = None


class ContradictionResponse(BaseModel):
    contradiction_id: str
    memory_a_id: str
    memory_b_id: str
    contradiction_type: str
    severity: str
    domain: str
    status: str
    detected_at: Optional[str] = None
    tenant_id: Optional[str] = None


class ContradictionsListResponse(BaseModel):
    contradictions: list[dict[str, Any]]
    count: int
    tenant_id: Optional[str] = None


class ContradictionResolveRequest(BaseModel):
    strategy: str = "recency_wins"
    winner_memory_id: Optional[str] = None
    rationale: Optional[str] = None
    tenant_id: Optional[str] = None


class ContradictionResolveResponse(BaseModel):
    contradiction_id: str
    status: str
    strategy: str
    winner_memory_id: Optional[str] = None
    rationale: Optional[str] = None
    tenant_id: Optional[str] = None


# ---------------------------------------------------------------------------
# Causal links
# ---------------------------------------------------------------------------


@router.post("/link", response_model=CausalLinkResponse)
async def add_causal_link(payload: CausalLinkRequest) -> CausalLinkResponse:
    _require_causal_chains_flag()
    try:
        svc = get_causal_link_service()
        result = svc.add_causal_link(
            from_memory_id=payload.from_memory_id,
            to_memory_id=payload.to_memory_id,
            link_type=payload.link_type,
            weight=payload.weight,
            confidence=payload.confidence,
            tenant_id=payload.tenant_id,
        )
        return CausalLinkResponse(**result)
    except CausalLinkError as exc:
        raise _translate_error(exc) from exc
    except Exception as exc:  # noqa: BLE001 — translate to HTTP 500
        logger.error("add_causal_link failed: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/links", response_model=CausalLinksResponse)
async def get_causal_links(
    memory_id: Optional[str] = Query(default=None),
    tenant_id: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=1000),
) -> CausalLinksResponse:
    _require_causal_chains_flag()
    try:
        svc = get_causal_link_service()
        result = svc.get_causal_links(
            memory_id=memory_id, tenant_id=tenant_id, limit=limit
        )
        return CausalLinksResponse(**result)
    except CausalLinkError as exc:
        raise _translate_error(exc) from exc
    except Exception as exc:  # noqa: BLE001 — translate to HTTP 500
        logger.error("get_causal_links failed: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/chain/{chain_id}", response_model=CausalChainResponse)
async def get_causal_chain(
    chain_id: str,
    end_memory_id: Optional[str] = Query(default=None),
    max_depth: int = Query(default=5, ge=1, le=50),
    tenant_id: Optional[str] = Query(default=None),
) -> CausalChainResponse:
    _require_causal_chains_flag()
    try:
        svc = get_causal_link_service()
        result = svc.get_causal_chain(
            start_memory_id=chain_id,
            end_memory_id=end_memory_id or chain_id,
            max_depth=max_depth,
            tenant_id=tenant_id,
        )
        return CausalChainResponse(**result)
    except CausalLinkError as exc:
        raise _translate_error(exc) from exc
    except Exception as exc:  # noqa: BLE001 — translate to HTTP 500
        logger.error("get_causal_chain failed: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail=str(exc)) from exc


# ---------------------------------------------------------------------------
# Contradictions
# ---------------------------------------------------------------------------


@router.post("/contradiction/detect", response_model=ContradictionResponse)
async def record_contradiction(
    payload: ContradictionRequest,
) -> ContradictionResponse:
    _require_causal_chains_flag()
    try:
        svc = get_contradiction_service()
        result = svc.record_contradiction(
            memory_a_id=payload.memory_a_id,
            memory_b_id=payload.memory_b_id,
            contradiction_type=payload.contradiction_type,
            severity=payload.severity,
            domain=payload.domain,
            tenant_id=payload.tenant_id,
        )
        return ContradictionResponse(**result)
    except ContradictionError as exc:
        raise _translate_error(exc) from exc
    except Exception as exc:  # noqa: BLE001 — translate to HTTP 500
        logger.error("record_contradiction failed: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.get("/contradictions", response_model=ContradictionsListResponse)
async def get_contradictions(
    memory_id: Optional[str] = Query(default=None),
    tenant_id: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=1000),
) -> ContradictionsListResponse:
    _require_causal_chains_flag()
    try:
        svc = get_contradiction_service()
        result = svc.get_contradictions(
            memory_id=memory_id, tenant_id=tenant_id, status=status, limit=limit
        )
        return ContradictionsListResponse(**result)
    except ContradictionError as exc:
        raise _translate_error(exc) from exc
    except Exception as exc:  # noqa: BLE001 — translate to HTTP 500
        logger.error("get_contradictions failed: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.post(
    "/contradiction/{contradiction_id}/resolve",
    response_model=ContradictionResolveResponse,
)
async def resolve_contradiction(
    contradiction_id: str,
    payload: ContradictionResolveRequest,
) -> ContradictionResolveResponse:
    _require_causal_chains_flag()
    try:
        svc = get_contradiction_service()
        result = svc.resolve_contradiction(
            contradiction_id=contradiction_id,
            strategy=payload.strategy,
            winner_memory_id=payload.winner_memory_id,
            rationale=payload.rationale,
            tenant_id=payload.tenant_id,
        )
        return ContradictionResolveResponse(**result)
    except ContradictionError as exc:
        raise _translate_error(exc) from exc
    except Exception as exc:  # noqa: BLE001 — translate to HTTP 500
        logger.error("resolve_contradiction failed: %s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail=str(exc)) from exc
