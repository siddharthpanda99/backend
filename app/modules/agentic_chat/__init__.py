"""Agentic Chat — embeddable chat API endpoints.

Thin transport layer for the embeddable chat interface.
All business logic lives in common_lib.modules.agentic_chat.
"""

from .routes import router

__all__ = ["router"]
