"""Collaboration module — thin transport layer over common_lib.modules.collaboration.

Routes are mounted at /api/v1/collaboration and delegate to
common_lib.modules.collaboration.CollaborationService. All behaviour is
feature-flag gated (COLLABORATION_*; OFF by default, rule 13).
"""

from __future__ import annotations

from common_lib.modules.collaboration.routes import router

__all__ = ["router"]
