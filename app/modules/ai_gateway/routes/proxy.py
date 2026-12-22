"""
AI Gateway — Proxy REST API routes.

Route definitions moved from common_lib/modules/ai_gateway/proxy.py per rule 07
(common_lib has no FastAPI routing).
"""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(prefix="/chat/completions", tags=["ai_gateway"])


# Route handlers will be imported from common_lib modules
# and added here via router.include_router() or direct decoration.
