"""Session routes for platform_controls.

Thin transport layer — session CRUD delegates to
``VoiceService`` (voice sessions) and ``ChatService`` (chat sessions)
in ``common_lib.modules.platform_controls``.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from common_lib.modules.platform_controls.service import PlatformControlService

logger = __import__("logging").getLogger(__name__)

router = APIRouter(tags=["Platform Controls — Sessions"])

_service = PlatformControlService()


class OpenVoiceSessionRequest(BaseModel):
    user_id: str = Field(..., description="Calling user id.")
    device_id: str | None = Field(None, description="Optional device id.")
    mode: str = Field("voice", description="voice | voice-chat | ptt.")
    locale: str = Field("en-US", description="BCP-47 locale.")


class OpenVoiceSessionResponse(BaseModel):
    status: str
    session_id: str | None = None
    mode: str | None = None
    locale: str | None = None
    error: str | None = None


class CloseVoiceSessionRequest(BaseModel):
    session_id: str = Field(..., description="Voice session id to close.")


class CloseVoiceSessionResponse(BaseModel):
    status: str
    session_id: str
    closed: bool


class CreateChatSessionRequest(BaseModel):
    user_id: str = Field(..., description="Calling user id.")
    title: str | None = Field(None, description="Session title.")
    voice_chat: bool = Field(True, description="Whether voice chat is enabled.")
    model: str | None = Field(None, description="LLM model id.")


@router.post(
    "/sessions/voice/open",
    summary="Open a voice session",
    description="Open a voice / voice-chat / PTT session.",
    response_model=OpenVoiceSessionResponse,
)
def open_voice_session(req: OpenVoiceSessionRequest) -> OpenVoiceSessionResponse:
    try:
        result = _service.open_voice_session(
            user_id=req.user_id,
            device_id=req.device_id,
            mode=req.mode,
            locale=req.locale,
        )
    except Exception as exc:  # pragma: no cover - defensive
        logger.exception("open_voice_session endpoint failed")
        raise HTTPException(status_code=500, detail=str(exc))
    if result.get("status") == "disabled":
        raise HTTPException(status_code=503, detail=result.get("error", "disabled"))
    if result.get("status") == "failed":
        raise HTTPException(
            status_code=400, detail=result.get("error", "session open failed")
        )
    return OpenVoiceSessionResponse(
        status=result.get("status", "ok"),
        session_id=result.get("session_id"),
        mode=result.get("mode"),
        locale=result.get("locale"),
        error=result.get("error"),
    )


@router.post(
    "/sessions/voice/close",
    summary="Close a voice session",
    description="Close an open voice session.",
    response_model=CloseVoiceSessionResponse,
)
def close_voice_session(req: CloseVoiceSessionRequest) -> CloseVoiceSessionResponse:
    try:
        result = _service.close_voice_session(session_id=req.session_id)
    except Exception as exc:  # pragma: no cover - defensive
        logger.exception("close_voice_session endpoint failed")
        raise HTTPException(status_code=500, detail=str(exc))
    return CloseVoiceSessionResponse(
        status=result.get("status", "ok"),
        session_id=req.session_id,
        closed=result.get("closed", False),
    )


@router.post(
    "/sessions/chat",
    summary="Create a chat session",
    description="Create a voice-chat session (Phase 9 — chat).",
    response_model=dict[str, Any],
)
def create_chat_session(req: CreateChatSessionRequest) -> dict[str, Any]:
    try:
        return _service.create_chat_session(
            user_id=req.user_id,
            title=req.title,
            voice_chat=req.voice_chat,
            model=req.model,
        )
    except Exception as exc:  # pragma: no cover - defensive
        logger.exception("create_chat_session endpoint failed")
        raise HTTPException(status_code=500, detail=str(exc))


__all__ = ["router"]
