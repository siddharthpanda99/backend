"""Universal ASGI safety middleware for Server-Sent Events (SSE) streams.

Starlette's normal exception handlers cannot catch errors raised *after* a
StreamingResponse begins sending inside anyio.create_task_group(). This
middleware catches any unhandled exception escaping a ``text/event-stream``
response, logs it, sends a terminal ``data: {"error": ...}`` SSE event, and
closes the stream cleanly instead of crashing the ASGI connection.
"""

from __future__ import annotations

import json
import logging
from typing import Any

logger = logging.getLogger("app.core.sse_safety")


def _is_sse_content_type(headers: list[tuple[bytes, bytes]]) -> bool:
    for name, value in headers:
        if name.lower() == b"content-type" and b"text/event-stream" in value.lower():
            return True
    return False


class SSESafetyMiddleware:
    """Catch-all ASGI middleware that contains exceptions inside SSE streams."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        is_sse = False
        response_started = False

        async def wrapped_send(message: dict[str, Any]) -> None:
            nonlocal is_sse, response_started
            if message.get("type") == "http.response.start":
                response_started = True
                headers = message.get("headers") or []
                is_sse = _is_sse_content_type(headers)
            await send(message)

        try:
            await self.app(scope, receive, wrapped_send)
        except Exception as exc:
            if not (is_sse and response_started):
                raise

            logger.exception(
                "Unhandled SSE stream exception [%s] — %s %s",
                type(exc).__name__,
                scope.get("method", "HTTP"),
                scope.get("path", ""),
            )
            payload = f"data: {json.dumps({'error': str(exc), 'type': type(exc).__name__})}\n\n"
            try:
                await send(
                    {
                        "type": "http.response.body",
                        "body": payload.encode("utf-8"),
                        "more_body": False,
                    }
                )
            except Exception:
                # Client may have already disconnected; do not re-raise.
                pass
