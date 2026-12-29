"""WebSocket route for platform_controls.

Thin transport layer — the WebSocket streams desktop-action results and
CLI script output to the client in real time. All business logic lives in
the service layer; this handler only accepts/rejects messages and
forwards results.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Platform Controls — WS"])


@router.websocket("/ws/desktop")
async def desktop_ws(websocket: WebSocket) -> None:
    """WebSocket for streaming desktop actions and results.

    Protocol (JSON frames):
      Client → Server: {"action": "click", "params": {"x": 500, "y": 400}, "user_id": "..."}
      Server → Client: {"ok": true, "action": "click", "detail": {...}, "error": null}
    """
    await websocket.accept()
    try:
        from common_lib.modules.platform_controls.desktop.service import (
            DesktopService,
        )

        service = DesktopService()
    except Exception as exc:  # pragma: no cover - service unavailable
        logger.exception("desktop WS: service unavailable")
        await websocket.close(code=1011, reason=str(exc))
        return

    try:
        while True:
            raw = await websocket.receive_text()
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                await websocket.send_text(
                    json.dumps({"ok": False, "error": "invalid JSON frame"})
                )
                continue
            action = msg.get("action")
            params = msg.get("params", {}) or {}
            user_id = msg.get("user_id", "")
            if not action:
                await websocket.send_text(
                    json.dumps({"ok": False, "error": "missing 'action'"})
                )
                continue
            result = service.run_action(action=action, params=params, user_id=user_id)
            await websocket.send_text(json.dumps(result))
    except WebSocketDisconnect:  # client went away
        logger.debug("desktop WS client disconnected")
    except Exception as exc:  # pragma: no cover - defensive
        logger.exception("desktop WS error")
        try:
            await websocket.send_text(json.dumps({"ok": False, "error": str(exc)}))
        except Exception:  # pragma: no cover - already closed
            pass


@router.websocket("/ws/cli")
async def cli_ws(websocket: WebSocket) -> None:
    """WebSocket for streaming CLI script execution.

    Protocol (JSON frames):
      Client → Server: {"script": "echo hi", "interpreter": "bash", "timeout": 30, "user_id": "..."}
      Server → Client: {"ok": true, "returncode": 0, "stdout": "hi\n", ...}
    """
    await websocket.accept()
    try:
        from common_lib.modules.platform_controls.cli.cli_service import CLIService

        service = CLIService()
    except Exception as exc:  # pragma: no cover - service unavailable
        logger.exception("cli WS: service unavailable")
        await websocket.close(code=1011, reason=str(exc))
        return

    try:
        while True:
            raw = await websocket.receive_text()
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                await websocket.send_text(
                    json.dumps({"ok": False, "error": "invalid JSON frame"})
                )
                continue
            script = msg.get("script", "")
            interpreter = msg.get("interpreter", "bash")
            timeout = msg.get("timeout", 30)
            cwd = msg.get("cwd")
            env = msg.get("env")
            user_id = msg.get("user_id", "")
            result = service.execute_script(
                script=script,
                interpreter=interpreter,
                timeout=timeout,
                cwd=cwd,
                env=env,
                user_id=user_id,
            )
            await websocket.send_text(json.dumps(result))
    except WebSocketDisconnect:  # pragma: no cover - client went away
        logger.debug("cli WS client disconnected")
    except Exception as exc:  # pragma: no cover - defensive
        logger.exception("cli WS error")
        try:
            await websocket.send_text(json.dumps({"ok": False, "error": str(exc)}))
        except Exception:  # pragma: no cover - already closed
            pass


@router.websocket("/voice/ws")
async def voice_ws(websocket: WebSocket) -> None:
    """WebSocket for real-time voice control.

    Protocol (JSON frames):
      Client → Server: {"type": "ptt_start", ...}, {"type": "ptt_end", ...},
                       {"type": "text_input", "text": "..."},
                       {"type": "audio_frame", ... (binary)}
      Server → Client: {"type": "vad_status", ...}, {"type": "stt_final", ...},
                       {"type": "intent_resolved", ...}, {"type": "action_emit", ...},
                       {"type": "tts_start", ...}, {"type": "error", ...}

    Each WebSocket connection maps to one VoiceSession. The session_id is
    extracted from the query string (?session_id=...) or a new session
    is created automatically.
    """
    await websocket.accept()
    try:
        from common_lib.modules.platform_controls.voice.service import (
            get_voice_service,
        )
        from common_lib.modules.platform_controls.voice.schemas import (
            BinaryAudioFrame,
        )
        from common_lib.modules.platform_controls.voice.ws_protocol import (
            WSProtocolHandler,
            parse_client_frame,
        )

        service = get_voice_service()
        session = service.start_session(
            session_id=websocket.query_params.get("session_id"),
            user_id=websocket.query_params.get("user_id", ""),
            device_id="ws",
            locale=websocket.query_params.get("locale", "en-US"),
        )
        handler = WSProtocolHandler(session)

        try:
            while True:
                raw = await websocket.receive()
                if raw["type"] == "websocket.disconnect":
                    break
                if raw["type"] == "websocket.receive":
                    data = raw.get("bytes") or raw.get("text")
                    if data is None:
                        continue
                    if isinstance(data, bytes):
                        # Binary audio frame
                        try:
                            frame = BinaryAudioFrame(data=data)
                        except Exception:
                            await websocket.send_text(
                                json.dumps(
                                    {
                                        "type": "error",
                                        "code": "invalid_frame",
                                        "message": "invalid binary audio frame",
                                    }
                                )
                            )
                            continue
                        frames = handler.handle_binary_audio_frame(frame)
                    else:
                        # JSON text frame
                        try:
                            parsed = parse_client_frame(data)
                        except Exception as exc:
                            await websocket.send_text(
                                json.dumps(
                                    {
                                        "type": "error",
                                        "code": "invalid_frame",
                                        "message": str(exc),
                                    }
                                )
                            )
                            continue
                        frames = handler.handle(parsed)

                    for f in frames:
                        try:
                            await websocket.send_text(json.dumps(f.to_dict()))
                        except Exception:
                            break
        except WebSocketDisconnect:
            logger.debug("voice WS client disconnected")
        finally:
            service.stop_session(session.session_id)
    except Exception as exc:  # pragma: no cover - defensive
        logger.exception("voice WS error")
        try:
            await websocket.send_text(
                json.dumps({"type": "error", "code": "internal", "message": str(exc)})
            )
        except Exception:
            pass


@router.websocket("/voice/ws")
async def voice_ws(websocket: WebSocket) -> None:
    """WebSocket for real-time voice control.

    Protocol (JSON frames):
      Client → Server: {"type": "ptt_start"}, {"type": "ptt_end"},
                       {"type": "text_input", "text": "..."},
                       {"type": "audio_frame", ... (binary)}
      Server → Client: {"type": "vad_status", ...},
                       {"type": "stt_final", ...},
                       {"type": "intent_resolved", ...},
                       {"type": "action_emit", ...},
                       {"type": "tts_ack", ...},
                       {"type": "error", ...}

    Each WebSocket connection maps to one VoiceSession. The session_id is
    extracted from the query string (?session_id=...) or a new session
    is created automatically.
    """
    await websocket.accept()
    try:
        from common_lib.modules.platform_controls.voice.service import (
            get_voice_service,
        )
        from common_lib.modules.platform_controls.voice.schemas import (
            BinaryAudioFrame,
        )
        from common_lib.modules.platform_controls.voice.ws_protocol import (
            WSProtocolHandler,
            parse_client_frame,
        )

        service = get_voice_service()
        session = service.start_session(
            session_id=websocket.query_params.get("session_id"),
            user_id=websocket.query_params.get("user_id", ""),
            device_id="ws",
            locale=websocket.query_params.get("locale", "en-US"),
        )
        handler = WSProtocolHandler(session)

        try:
            while True:
                raw = await websocket.receive()
                if raw["type"] == "websocket.disconnect":
                    break
                if raw["type"] == "websocket.receive":
                    data = raw.get("bytes") or raw.get("text")
                    if data is None:
                        continue
                    if isinstance(data, bytes):
                        # Binary audio frame
                        try:
                            frame = BinaryAudioFrame(data=data)
                        except Exception:
                            await websocket.send_text(
                                json.dumps(
                                    {
                                        "type": "error",
                                        "code": "invalid_frame",
                                        "message": "invalid binary audio frame",
                                    }
                                )
                            )
                            continue
                        frames = handler.handle_binary_audio_frame(frame)
                    else:
                        # JSON text frame
                        try:
                            parsed = parse_client_frame(data)
                        except Exception as exc:
                            await websocket.send_text(
                                json.dumps(
                                    {
                                        "type": "error",
                                        "code": "invalid_frame",
                                        "message": str(exc),
                                    }
                                )
                            )
                            continue
                        frames = handler.handle(parsed)

                    for f in frames:
                        try:
                            await websocket.send_text(json.dumps(f.to_dict()))
                        except Exception:
                            break
        except WebSocketDisconnect:
            logger.debug("voice WS client disconnected")
        finally:
            service.stop_session(session.session_id)
    except Exception as exc:  # pragma: no cover - defensive
        logger.exception("voice WS error")
        try:
            await websocket.send_text(
                json.dumps({"type": "error", "code": "internal", "message": str(exc)})
            )
        except Exception:
            pass


__all__ = ["router"]
