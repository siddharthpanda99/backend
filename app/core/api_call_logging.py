"""Central API-call logging middleware — every ``/api/*`` call, one place.

Registered once in ``app/main.py``; no route/service code is touched.
Each HTTP request whose path starts with ``/api/`` is logged:

* mutating calls (POST/PUT/PATCH/DELETE) get a ``started`` line immediately,
  so long-running generations are visible in the terminal while they run;
* every call gets a completion line::

    [API_CALL] POST /api/v1/writing/tools/generate-content -> 200 (1,234ms) client=127.0.0.1

Two sinks, by design:

* the structured (JSON) ``server.log`` keeps a plain, grep-able
  ``[API_CALL]`` message — no ANSI escapes polluting the JSON;
* a dedicated stderr handler renders the same line in **deep green**
  (``#006400``) — dark red for HTTP >= 400 or a semantic failure
  (HTTP 200 whose body says ``"success": false``, e.g. a generation
  endpoint that failed internally) — for the developer terminal.

Request/response bodies are never logged (size/PII), only method, path
(no query string), status, duration, and client host. The body is only
*sniffed* (capped) for the ``success:false`` marker on the way through.

The frontend counterpart is ``services/apiCallLogger.ts`` in
``platform-demo/libs/ui/common``, which patches ``fetch``/``XHR`` once
in the app shell and highlights calls the same way in the browser
console.
"""

from __future__ import annotations

import logging
import re
import shutil
import sys
import time
from typing import Any

logger = logging.getLogger("app.core.api_call_logging")
# The app configures root/`app` at ERROR, which would silently suppress
# this middleware's INFO/WARNING lines (common_lib loggers are unaffected
# because observability sets their level explicitly). Opt this logger in.
logger.setLevel(logging.INFO)

_RESET = "\033[0m"
_ERROR_RE = re.compile(r"-> [45]\d\d |success=false")

# Light, high-contrast background bars (dark-green *text* on a dark
# terminal was effectively invisible in the JSON wall — owner feedback).
_BG_SUCCESS = "\033[48;2;74;222;128m"  # light green #4ade80
_BG_STARTED = "\033[48;2;56;189;248m"  # sky #38bdf8
_BG_ERROR = "\033[48;2;248;113;113m"  # light red #f87171
_FG_DARK_BOLD = "\033[1;30m"


class _ConsoleColourFormatter(logging.Formatter):
    """Render [API_CALL] lines as full-width light bars in the terminal.

    Completion lines are preceded by a blank line so each call is visually
    segregated from the surrounding structured-log wall; started lines get
    a sky bar with no separator (they pair with their completion bar).
    """

    def format(self, record: logging.LogRecord) -> str:
        message = record.getMessage()
        is_started = " started " in message
        if _ERROR_RE.search(message):
            bg = _BG_ERROR
        elif is_started:
            bg = _BG_STARTED
        else:
            bg = _BG_SUCCESS
        try:
            width = max(80, shutil.get_terminal_size().columns - 1)
        except Exception:
            width = 120
        padded = message.ljust(width)[:width]
        prefix = "" if is_started else "\n"
        return f"{prefix}{bg}{_FG_DARK_BOLD}{padded}{_RESET}"


def _ensure_console_handler() -> None:
    """Attach the coloured stderr bar handler.

    Where a root file handler already exists, this logger stops propagating
    to root (so the terminal doesn't get a second, JSON copy of every API
    line) and writes to that same file handler directly instead — the file
    sink is unchanged, plain and grep-able.
    """
    for handler in logger.handlers:
        if getattr(handler, "_api_call_console", False):
            return
    handler = logging.StreamHandler(sys.stderr)
    handler.setLevel(logging.INFO)
    handler.setFormatter(_ConsoleColourFormatter())
    handler._api_call_console = True  # type: ignore[attr-defined]
    logger.addHandler(handler)

    root_handlers = logging.getLogger().handlers
    file_handlers = [h for h in root_handlers if isinstance(h, logging.FileHandler)]
    if file_handlers:
        for file_handler in file_handlers:
            if file_handler not in logger.handlers:
                logger.addHandler(file_handler)
        logger.propagate = False


_ensure_console_handler()


def _format_line(
    method: str,
    path: str,
    status: int,
    duration_ms: float,
    client: str,
    semantic_error: bool = False,
) -> str:
    line = (
        f"[API_CALL] {method} {path} -> {status} ({duration_ms:,.0f}ms) client={client}"
    )
    if semantic_error:
        line += " success=false"
    return line


class ApiCallLoggingMiddleware:
    """ASGI middleware logging every ``/api/*`` request centrally."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "") or ""
        if not path.startswith("/api/"):
            await self.app(scope, receive, send)
            return

        method = scope.get("method", "HTTP")
        client = scope.get("client")
        client_host = client[0] if client else "-"

        # Mutating calls log at start so long generations are visible live.
        if method in ("POST", "PUT", "PATCH", "DELETE"):
            logger.info(f"[API_CALL] {method} {path} started client={client_host}")

        started = time.perf_counter()
        status = 500
        body_sniff = bytearray()

        async def wrapped_send(message: dict[str, Any]) -> None:
            nonlocal status
            if message.get("type") == "http.response.start":
                status = int(message.get("status", status))
            elif message.get("type") == "http.response.body":
                chunk = message.get("body") or b""
                if len(body_sniff) < 262144:
                    body_sniff.extend(chunk[: 262144 - len(body_sniff)])
            await send(message)

        try:
            await self.app(scope, receive, wrapped_send)
        except Exception:
            duration_ms = (time.perf_counter() - started) * 1000
            logger.error(_format_line(method, path, status, duration_ms, client_host))
            raise

        duration_ms = (time.perf_counter() - started) * 1000
        semantic_error = b'"success":false' in bytes(body_sniff).replace(b" ", b"")
        line = _format_line(
            method,
            path,
            status,
            duration_ms,
            client_host,
            semantic_error=semantic_error,
        )
        if status >= 400 or semantic_error:
            logger.warning(line)
        else:
            logger.info(line)
