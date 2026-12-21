"""
Section Library API — REST routes for reusable section CRUD (app-layer transport).

Moved from common_lib (rule 07 / P0.3): route definitions belong in
Backend/app; the section library service stays in common_lib
(orchestration.response_templates.section_library) and is reached through
the lazy `_lib()` accessor below. URLs unchanged.

Routes:
- GET /api/v1/section-library/ — List all sections
- GET /api/v1/section-library/{id} — Get section detail
- POST /api/v1/section-library/ — Create custom section
- PUT /api/v1/section-library/{id} — Update section
- DELETE /api/v1/section-library/{id} — Delete section
- POST /api/v1/section-library/{id}/duplicate — Duplicate section
- POST /api/v1/section-library/compose — Compose sections into template
- GET /api/v1/section-library/popular — Most-used sections
- GET /api/v1/section-library/categories — Category breakdown
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/section-library", tags=["Section Library"])


def _lib():
    from common_lib.modules.orchestration.response_templates.section_library import (
        get_section_library,
    )

    return get_section_library()


# ── Request Models ──────────────────────────────────────────────


class CreateSectionRequest(BaseModel):
    name: str = Field(..., description="Section name")
    description: str = Field(..., description="What this section is for")
    category: str = Field(
        "custom",
        description="structure, content, data, evidence, action, risk, timeline, comparison, custom",
    )
    content_type: str = Field(
        "markdown",
        description="markdown, yaml, json, html, raw, table, chart, kpi, code, list",
    )
    purpose: str = Field("", description="What belongs in this section")
    guidance: str = Field("", description="Writing guidance for authors")
    requiredness: str = Field("optional", description="required, optional, conditional")
    default_content: str = Field("", description="Starter content template")
    tags: list[str] = Field(default_factory=list)
    content_schema: dict[str, Any] | None = Field(None, description="Expected data shape")
    variables_schema: list[dict[str, Any]] | None = Field(None, description="Variable definitions")


class UpdateSectionRequest(BaseModel):
    name: str | None = None
    description: str | None = None
    purpose: str | None = None
    guidance: str | None = None
    default_content: str | None = None
    tags: list[str] | None = None


class ComposeRequest(BaseModel):
    section_ids: list[str] = Field(..., description="Ordered list of section IDs")


class DuplicateRequest(BaseModel):
    new_name: str = Field(..., description="Name for the duplicated section")


# ── Routes ──────────────────────────────────────────────────────


@router.get("/")
def list_sections(
    category: str | None = None,
    content_type: str | None = None,
    search: str | None = None,
    builtin_only: bool = False,
    user_only: bool = False,
):
    sections = _lib().list(
        category=category,
        content_type=content_type,
        search=search,
        builtin_only=builtin_only,
        user_only=user_only,
    )
    return {"sections": [s.to_dict() for s in sections], "count": len(sections)}


@router.get("/popular")
def popular_sections(limit: int = 10):
    sections = _lib().get_popular(limit)
    return {"sections": [s.to_dict() for s in sections]}


@router.get("/categories")
def get_categories():
    return {
        "categories": _lib().get_by_category(),
        "counts": _lib().count(),
    }


@router.get("/{section_id}")
def get_section(section_id: str):
    sec = _lib().get(section_id)
    if not sec:
        raise HTTPException(status_code=404, detail=f"Section not found: {section_id}")
    return {"section": sec.to_dict()}


@router.post("/")
def create_section(req: CreateSectionRequest):
    sec = _lib().create(
        name=req.name,
        description=req.description,
        category=req.category,
        content_type=req.content_type,
        purpose=req.purpose,
        guidance=req.guidance,
        requiredness=req.requiredness,
        default_content=req.default_content,
        tags=req.tags,
        content_schema=req.content_schema,
        variables_schema=req.variables_schema,
    )
    return {"section": sec.to_dict(), "id": sec.id}


@router.put("/{section_id}")
def update_section(section_id: str, req: UpdateSectionRequest):
    updates = req.dict(exclude_none=True)
    sec = _lib().update(section_id, **updates)
    if not sec:
        raise HTTPException(
            status_code=404, detail=f"Section not found or is built-in: {section_id}"
        )
    return {"section": sec.to_dict()}


@router.delete("/{section_id}")
def delete_section(section_id: str):
    success = _lib().delete(section_id)
    if not success:
        raise HTTPException(
            status_code=404, detail=f"Section not found or is built-in: {section_id}"
        )
    return {"success": True}


@router.post("/{section_id}/duplicate")
def duplicate_section(section_id: str, req: DuplicateRequest):
    sec = _lib().duplicate(section_id, req.new_name)
    if not sec:
        raise HTTPException(status_code=404, detail=f"Source section not found: {section_id}")
    return {"section": sec.to_dict(), "id": sec.id}


@router.post("/compose")
def compose_sections(req: ComposeRequest):
    sections = _lib().compose_template_sections(req.section_ids)
    return {"sections": sections, "count": len(sections)}
