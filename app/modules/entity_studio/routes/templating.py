"""
Entity Studio — Templating routes.

Route definitions moved from common_lib/modules/entity_studio/templating/api.py
per rule 07 (common_lib has no FastAPI routing).
"""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix="/api/v1/templating", tags=["templating"])
