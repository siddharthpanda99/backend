"""
Agentic Chat API Routes.

Endpoints for the embeddable chat interface.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any, AsyncGenerator, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, File, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from common_lib.modules.agentic_chat import (
    ChatConfig,
    ChatMessage,
    Conversation,
    EmbeddableChatInterface,
    StreamEvent,
    StreamEventType,
    ToolCall,
    ToolDefinition,
    ToolResult,
    UIBlock,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["agentic-chat"])


# ── Request/Response Models ─────────────────────────────────────────────────


class ChatRequest(BaseModel):
    """Request to send a chat message."""

    instance_id: str
    config: ChatConfig
    message: str
    conversation_id: Optional[str] = None
    messages: List[ChatMessage] = Field(default_factory=list)
    stream: bool = True


class ChatResponse(BaseModel):
    """Non-streaming chat response."""

    response: str
    blocks: List[UIBlock] = Field(default_factory=list)
    tool_calls: List[ToolCall] = Field(default_factory=list)
    tool_results: List[ToolResult] = Field(default_factory=list)
    trace_id: str
    conversation_id: str
    model: Optional[str] = None
    tokens: Optional[int] = None


class StreamEventResponse(BaseModel):
    """Streaming event response."""

    type: str
    data: Any = None
    trace_id: str = ""
    timestamp: str


class UploadResponse(BaseModel):
    """File upload response."""

    url: str
    preview: Optional[str] = None
    filename: str
    size: int
    type: str


# ── In-Memory Chat Instances ────────────────────────────────────────────────

# In production, this would be backed by Redis or a database
_chat_instances: Dict[str, EmbeddableChatInterface] = {}
_conversations: Dict[str, Conversation] = {}


def _get_or_create_chat(
    instance_id: str, config: ChatConfig
) -> EmbeddableChatInterface:
    """Get or create a chat instance."""
    if instance_id not in _chat_instances:
        _chat_instances[instance_id] = EmbeddableChatInterface(config=config)
    return _chat_instances[instance_id]


def _get_conversation(conversation_id: str) -> Optional[Conversation]:
    """Get a conversation by ID."""
    return _conversations.get(conversation_id)


def _save_conversation(conversation: Conversation) -> None:
    """Save a conversation."""
    _conversations[conversation.id] = conversation


# ── Routes ──────────────────────────────────────────────────────────────────


@router.post("/chat", response_model=ChatResponse)
async def chat(request: ChatRequest) -> ChatResponse:
    """
    Send a chat message and get response (non-streaming).

    The chat instance is identified by instance_id and configured with the provided config.
    """
    try:
        # Get or create chat instance
        chat = _get_or_create_chat(request.instance_id, request.config)

        # Get or create conversation
        conv_id = request.conversation_id or str(uuid.uuid4())
        conversation = _get_conversation(conv_id)
        if not conversation:
            conversation = Conversation(id=conv_id, title="Chat Conversation")
            _save_conversation(conversation)

        # Add user message
        user_msg = ChatMessage(
            id=str(uuid.uuid4()),
            role="user",
            content=request.message,
            type="markdown",
            timestamp=__import__("datetime")
            .datetime.now(__import__("datetime").timezone.utc)
            .isoformat(),
            trace_id=str(uuid.uuid4()),
        )
        conversation.messages.append(user_msg)

        # Delegate to the embeddable dispatch (ports-only ETRM/LCA execution,
        # flag-gated in common_lib). kwargs carry no structured payload here:
        # the transport schema is the ChatRequest above (additive evolution).
        result = await chat.send_message(request.message)

        def _ui_blocks(raw_blocks: list) -> list:
            out = []
            for b in raw_blocks or []:
                if isinstance(b, dict) and "component_id" in b:
                    out.append(
                        UIBlock(
                            component_id=b["component_id"],
                            data=b.get("data") or {},
                            title=b.get("title", ""),
                        )
                    )
            return out

        def _tool_calls(raw_calls: list) -> list:
            out = []
            for tc in raw_calls or []:
                if isinstance(tc, dict):
                    out.append(
                        ToolCall(
                            name=tc.get("name", ""),
                            arguments=tc.get("arguments") or {},
                            status=tc.get("status", "completed"),
                        )
                    )
            return out

        def _tool_results(raw_results: list) -> list:
            out = []
            for tr in raw_results or []:
                if isinstance(tr, dict):
                    out.append(
                        ToolResult(
                            tool_call_id=str(uuid.uuid4()),
                            success=bool(tr.get("success", True)),
                            result=tr.get("result"),
                        )
                    )
            return out

        _save_conversation(conversation)
        return ChatResponse(
            response=result.get("response", ""),
            blocks=_ui_blocks(result.get("blocks")),
            tool_calls=_tool_calls(result.get("tool_calls")),
            tool_results=_tool_results(result.get("tool_results")),
            trace_id=result.get("trace_id") or user_msg.trace_id,
            conversation_id=conv_id,
        )

    except Exception as exc:
        from common_lib.modules.agentic_chat.errors import (
            FeatureDisabledError,
            PortUnavailableError,
            ToolExecutionError,
            ToolNotEnabledError,
        )

        if isinstance(exc, FeatureDisabledError):
            raise HTTPException(status_code=403, detail=exc.message)
        if isinstance(exc, PortUnavailableError):
            raise HTTPException(status_code=503, detail=exc.message)
        if isinstance(exc, ToolNotEnabledError):
            raise HTTPException(status_code=400, detail=exc.message)
        if isinstance(exc, ToolExecutionError):
            raise HTTPException(status_code=502, detail=exc.message)
        logger.exception("Chat error")
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/chat/stream")
async def chat_stream(request: ChatRequest) -> StreamingResponse:
    """
    Send a chat message and get streaming response.

    Returns Server-Sent Events (SSE) stream.
    """
    try:
        # Get or create chat instance
        chat = _get_or_create_chat(request.instance_id, request.config)

        # Get or create conversation
        conv_id = request.conversation_id or str(uuid.uuid4())
        conversation = _get_conversation(conv_id)
        if not conversation:
            conversation = Conversation(id=conv_id, title="Chat Conversation")
            _save_conversation(conversation)

        # Add user message
        user_msg = ChatMessage(
            id=str(uuid.uuid4()),
            role="user",
            content=request.message,
            type="markdown",
            timestamp=__import__("datetime")
            .datetime.now(__import__("datetime").timezone.utc)
            .isoformat(),
            trace_id=str(uuid.uuid4()),
        )
        conversation.messages.append(user_msg)

        async def event_generator() -> AsyncGenerator[str, None]:
            """Generate SSE events."""
            trace_id = user_msg.trace_id

            # Yield start event
            start_event = StreamEventResponse(
                type=StreamEventType.START.value,
                trace_id=trace_id,
                timestamp=__import__("datetime")
                .datetime.now(__import__("datetime").timezone.utc)
                .isoformat(),
            )
            yield f"data: {start_event.model_dump_json()}\n\n"

            # Delegate to the same deterministic dispatch as /chat and relay
            # its events (tool_call → blocks → complete) as SSE. Errors raised
            # here occur after StreamingResponse headers are sent, so typed
            # dispatch errors surface as an SSE ERROR event (mirroring the
            # non-stream handler's HTTP mapping) instead of a dropped stream.
            from common_lib.modules.agentic_chat.errors import AgenticChatError

            try:
                result = await chat.send_message(request.message)
            except AgenticChatError as exc:
                error_event = StreamEventResponse(
                    type=StreamEventType.ERROR.value,
                    data={"message": exc.message, "error_class": type(exc).__name__},
                    trace_id=trace_id,
                    timestamp=__import__("datetime")
                    .datetime.now(__import__("datetime").timezone.utc)
                    .isoformat(),
                )
                yield f"data: {error_event.model_dump_json()}\n\n"
                return
            response_text = result.get("response", "")
            if response_text:
                token_event = StreamEventResponse(
                    type=StreamEventType.TOKEN.value,
                    data=response_text,
                    trace_id=trace_id,
                    timestamp=__import__("datetime")
                    .datetime.now(__import__("datetime").timezone.utc)
                    .isoformat(),
                )
                yield f"data: {token_event.model_dump_json()}\n\n"
            for tc in result.get("tool_calls", []):
                tc_event = StreamEventResponse(
                    type=StreamEventType.TOOL_CALL.value,
                    data=tc,
                    trace_id=trace_id,
                    timestamp=__import__("datetime")
                    .datetime.now(__import__("datetime").timezone.utc)
                    .isoformat(),
                )
                yield f"data: {tc_event.model_dump_json()}\n\n"
            for block in result.get("blocks", []):
                block_event = StreamEventResponse(
                    type=StreamEventType.BLOCK.value,
                    data=block,
                    trace_id=trace_id,
                    timestamp=__import__("datetime")
                    .datetime.now(__import__("datetime").timezone.utc)
                    .isoformat(),
                )
                yield f"data: {block_event.model_dump_json()}\n\n"

            # Yield complete event
            complete_event = StreamEventResponse(
                type=StreamEventType.COMPLETE.value,
                data={"model": request.config.model, "tokens": 100},
                trace_id=trace_id,
                timestamp=__import__("datetime")
                .datetime.now(__import__("datetime").timezone.utc)
                .isoformat(),
            )
            yield f"data: {complete_event.model_dump_json()}\n\n"

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Trace-ID": user_msg.trace_id,
            },
        )

    except Exception as exc:
        # Mirror the non-stream handler's typed mapping for errors raised
        # before the stream starts (in-stream dispatch errors are handled
        # inside event_generator as SSE ERROR events).
        from common_lib.modules.agentic_chat.errors import (
            FeatureDisabledError,
            PortUnavailableError,
            ToolExecutionError,
            ToolNotEnabledError,
        )

        if isinstance(exc, FeatureDisabledError):
            raise HTTPException(status_code=403, detail=exc.message)
        if isinstance(exc, PortUnavailableError):
            raise HTTPException(status_code=503, detail=exc.message)
        if isinstance(exc, ToolNotEnabledError):
            raise HTTPException(status_code=400, detail=exc.message)
        if isinstance(exc, ToolExecutionError):
            raise HTTPException(status_code=502, detail=exc.message)
        logger.exception("Chat stream error")
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/upload", response_model=UploadResponse)
async def upload_file(
    request: Request,
    file: UploadFile = File(...),
) -> UploadResponse:
    """
    Upload a file for the chat.

    Returns the file URL and preview.
    """
    # In a real implementation, this would save the file to storage
    # and return a URL
    raise HTTPException(status_code=501, detail="File upload not implemented yet")


@router.get("/conversations/{conversation_id}")
async def get_conversation(conversation_id: str) -> Conversation:
    """Get a conversation by ID."""
    conversation = _get_conversation(conversation_id)
    if not conversation:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return conversation


@router.get("/conversations")
async def list_conversations(instance_id: Optional[str] = None) -> List[Conversation]:
    """List all conversations."""
    conversations = list(_conversations.values())
    if instance_id:
        conversations = [
            c for c in conversations if c.metadata.get("instance_id") == instance_id
        ]
    return conversations


@router.delete("/conversations/{conversation_id}")
async def delete_conversation(conversation_id: str) -> dict:
    """Delete a conversation."""
    if conversation_id not in _conversations:
        raise HTTPException(status_code=404, detail="Conversation not found")
    del _conversations[conversation_id]
    return {"status": "deleted", "conversation_id": conversation_id}


@router.post("/conversations/{conversation_id}/export")
async def export_conversation(conversation_id: str, format: str = "json") -> dict:
    """Export a conversation."""
    conversation = _get_conversation(conversation_id)
    if not conversation:
        raise HTTPException(status_code=404, detail="Conversation not found")

    # In a real implementation, this would format the conversation
    return {
        "conversation_id": conversation_id,
        "format": format,
        "data": "Exported conversation data",
    }


@router.get("/tools")
async def list_tools(instance_id: str) -> Dict[str, List[ToolDefinition]]:
    """List available tools for a chat instance (empty when not yet created)."""
    chat = _chat_instances.get(instance_id)
    if chat is None:
        return {"tools": []}
    return {
        "tools": [
            chat.tools[name]
            for name in chat.get_available_tools()
            if name in chat.tools
        ]
    }


@router.get("/health")
async def health() -> dict:
    """Health check endpoint."""
    return {
        "status": "healthy",
        "service": "agentic-chat",
        "instances": len(_chat_instances),
        "conversations": len(_conversations),
    }
