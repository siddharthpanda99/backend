"""
agents/runtime/core/streaming.py
----------------------------------
SSE stream generator for the agent runtime route.

Consumed by ``POST /api/v1/agents/runtime/stream``.
All state is read via getters from agent_loader — no module globals here.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
import traceback
import uuid
from datetime import datetime
from typing import AsyncGenerator, Any, Optional, Dict

from langchain_core.agents import AgentFinish

from app.modules.agents.runtime.utils.logging import get_logger

logger = get_logger(__name__)

VERSION_ID = "2.0.0"

# ── INSW live instructions: one shared watcher + SSE subscriber fan-out ──
# The watcher core lives in common_lib (cli.runtime.instruction_watch);
# Backend imports it lazily (transport layer may import common_lib) and
# fails open to no-op when unavailable. Each active stream registers one
# asyncio.Queue; publish fans out non-blocking (full queues drop — a
# notice is never worth back-pressuring a turn). Streams drain their
# queue at turn start and between graph events (cooperative yield).
_INSTRUCTIONS_SUBSCRIBERS: set[asyncio.Queue] = set()
_SHARED_INSTRUCTIONS_WATCHER: Any = None
_INSTRUCTIONS_POLLER_TASK: asyncio.Task | None = None
_INSTRUCTIONS_WATCHER_FAILED = False


def register_instructions_subscriber(queue: asyncio.Queue) -> None:
    _INSTRUCTIONS_SUBSCRIBERS.add(queue)


def unregister_instructions_subscriber(queue: asyncio.Queue) -> None:
    _INSTRUCTIONS_SUBSCRIBERS.discard(queue)


def publish_instructions_update(payload: dict) -> int:
    """Fan one instructions_updated payload out to active streams."""
    delivered = 0
    for queue in list(_INSTRUCTIONS_SUBSCRIBERS):
        try:
            queue.put_nowait(payload)
            delivered += 1
        except asyncio.QueueFull:
            pass
    return delivered


def get_shared_instruction_watcher() -> Any | None:
    """The process-wide watcher (baselined once), or None when unavailable."""
    global _SHARED_INSTRUCTIONS_WATCHER, _INSTRUCTIONS_WATCHER_FAILED
    if _SHARED_INSTRUCTIONS_WATCHER is not None:
        return _SHARED_INSTRUCTIONS_WATCHER
    if _INSTRUCTIONS_WATCHER_FAILED:
        return None
    try:
        from pathlib import Path as _Path

        from common_lib.modules.cli.runtime.instruction_watch import (
            watcher_from_config,
        )

        base = _Path.cwd()
        for parent in [base, *base.parents]:
            if (parent / "AGENTS.md").is_file():
                base = parent
                break
        watcher = watcher_from_config(None, base_dir=base)
        watcher.set_baseline(watcher.snapshot_now())
        _SHARED_INSTRUCTIONS_WATCHER = watcher
        return watcher
    except Exception as exc:  # noqa: BLE001 — watching must never break streaming
        _INSTRUCTIONS_WATCHER_FAILED = True
        logger.warning("[Streaming] instruction watcher unavailable: %s", exc)
        return None


def poll_instructions_now() -> dict | None:
    """Force one watcher poll; publish + return the SSE payload on change."""
    watcher = get_shared_instruction_watcher()
    if watcher is None:
        return None
    try:
        update = watcher.check_now()
    except Exception as exc:  # noqa: BLE001
        logger.debug("[Streaming] instructions poll failed: %s", exc)
        return None
    if update is None or watcher.pending_choice is not None:
        return None
    payload = update.to_sse_payload()
    publish_instructions_update(payload)
    return payload


async def _instructions_poller_loop() -> None:
    watcher = get_shared_instruction_watcher()
    interval = float(getattr(watcher, "poll_interval_s", 1.0) or 1.0)
    while True:
        await asyncio.sleep(interval)
        poll_instructions_now()


def ensure_instructions_poller_task() -> None:
    """Start the shared background poller once (no-op without a loop)."""
    global _INSTRUCTIONS_POLLER_TASK
    if get_shared_instruction_watcher() is None:
        return
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return
    if _INSTRUCTIONS_POLLER_TASK is None or _INSTRUCTIONS_POLLER_TASK.done():
        _INSTRUCTIONS_POLLER_TASK = asyncio.create_task(_instructions_poller_loop())


# Q5F: per-pull bound on the post-AgentFinish drain. Once the final
# answer is captured (agent_thinking chain_end), the remaining graph
# nodes (auto_extract -> aggregate -> finalize_turn -> END) normally
# complete in milliseconds; if a finalize/checkpoint step stalls, the
# drain stops after this timeout per pull and the terminal
# ``agent_complete`` is emitted with the already-captured answer instead
# of the SSE stream hanging open forever.
_POST_FINISH_DRAIN_TIMEOUT_S = 10.0

ALLOWED_NODES = {
    "preprocess_input",
    "agent_thinking",
    "execute_tool",
    "auto_extract",
    "aggregate_results",
    "finalize_turn",
}
NODE_TITLES = {
    "preprocess_input": "🔍 Analysing Input",
    "agent_thinking": "🧠 Agent Reasoning turn",
    "execute_tool": "🔧 Executing Tool / Procedure",
    "auto_extract": "📝 Extracting Knowledge",
    "aggregate_results": "🔗 Aggregating Results",
    "finalize_turn": "💾 Saving History",
}


def _build_approved_action(decision: Dict[str, Any]) -> Dict[str, Any]:
    """Build the ``approved_actions`` entry persisted for a HITL decision.

    Carries ``choice_id`` through when the UI decision payload provides one
    (e.g. the user picked among proposed choices); omitted when absent so
    existing approved/modify flows are unchanged.
    """
    approved: Dict[str, Any] = {
        "tool": decision.get("tool"),
        "tool_input": decision.get("tool_input") or {},
        "approved_at": datetime.now().isoformat(),
        "request_id": decision.get("request_id", ""),
    }
    choice_id = decision.get("choice_id")
    if choice_id is not None:
        approved["choice_id"] = choice_id
    return approved


# ── Cross-turn session hydration ─────────────────────────────────────────
# Every ``stream_agent_generator`` call used to start from a fresh initial
# state (``conversation_history=""``, ``structured_state={}``), so a fact
# stored on turn 1 (e.g. via the ``remember_info`` builtin) was invisible
# on turn 2 of the same session — the model correctly reported a "new
# session" (FLOW20_CHAT_LITMUS_LCA layer 4 / ETL §memory). The production
# UI sends only ``message`` + ``session_id`` per turn (no history), so
# hydration must happen server-side here.
#
# Hydration sources, in priority order (per field; explicit caller wins):
#   1. Caller-supplied ``conversation_history`` / ``structured_state``
#      (``None`` = not supplied = hydrate; any supplied value wins verbatim).
#   2. The LangGraph checkpoint values already fetched in the session-load
#      section (``existing``) — correct whenever a checkpointer is active.
#      Note: the production compile currently passes ``checkpointer=None``
#      (the lazy ``_get_checkpointer()`` is never called on the load path),
#      so this source alone is NOT sufficient today.
#   3. The trace store (``TraceRecorder`` over the shared memory store) —
#      the one durable per-session store streaming itself writes every
#      turn: ``conversation_history`` payloads ({user_message,
#      final_answer} per turn) rebuild the transcript, and ``tool_call``
#      payloads / ``tool_start`` events for ``remember_info`` rebuild the
#      structured facts. (The ``remember_info`` builtin itself is a stub
#      that mutates no state; the trace rows are where its arguments
#      actually persist. Chat-settings metadata is not written by it.)
#   4. Chat-settings session metadata (``metadata.conversation_history`` /
#      ``metadata.structured_state`` via ``ChatSettingsService``) — a
#      caller-persisted fallback, consulted only when 2+3 yielded nothing.
#
# Gated by the fail-open platform flag ``orchestration.session_hydration``
# (unregistered ⇒ enabled; an ini leaf ``orchestration.session_hydration =
# false`` disables it without a code change).

_SESSION_HYDRATION_FLAG = "orchestration.session_hydration"
_SESSION_HYDRATION_MAX_TURNS = 20
_SESSION_HYDRATION_MAX_HISTORY_CHARS = 12000


def _session_hydration_enabled() -> bool:
    """Kill-switch for cross-turn hydration (fail-open on any error)."""
    try:
        from common_lib.modules.orchestration.feature_flags import is_enabled

        return bool(is_enabled(_SESSION_HYDRATION_FLAG))
    except Exception:  # noqa: BLE001 — flag machinery must never break a turn
        return True


def _parse_remember_info_input(raw: Any) -> tuple[str, Any] | None:
    """Extract ``(key, value)`` from a recorded ``remember_info`` input.

    Accepts the shapes the trace store actually holds: a dict, a JSON
    string (``tool_call`` payloads / ``tool_start`` events), or a string
    containing such JSON. Anything else yields ``None`` (skip the fact).
    """
    candidate: Any = raw
    if isinstance(candidate, str):
        text = candidate.strip()
        if not text:
            return None
        try:
            candidate = json.loads(text)
        except (ValueError, TypeError):
            return None
    if not isinstance(candidate, dict):
        return None
    if "key" not in candidate and "input" in candidate:
        # Payload rows wrap the input: {"tool_name": ..., "input": {...}|"json"}
        return _parse_remember_info_input(candidate.get("input"))
    key = candidate.get("key")
    if not isinstance(key, str) or not key.strip():
        return None
    return key.strip(), candidate.get("value")


def _remembered_facts_from_trace_store(
    trace_recorder: Any, session_id: str
) -> dict[str, Any]:
    """Rebuild ``remember_info`` facts for a session from the trace store.

    Chronological order, later writes win. Prefers ``tool_call`` payloads
    (written when ``TRACE_FULL_PAYLOADS`` is on); falls back to
    ``tool_start`` events, which are recorded unconditionally.
    """
    facts: dict[str, Any] = {}
    try:
        payloads = (
            trace_recorder.get_payloads_for_session(
                session_id,
                limit=200,
                payload_types=["tool_call"],
            )
            or []
        )
    except Exception as exc:  # noqa: BLE001 — hydration must never break a turn
        logger.debug("[Streaming] session hydration payload read failed: %s", exc)
        payloads = []
    # Payloads arrive newest-first; replay oldest-first so later writes win.
    for row in reversed(payloads):
        if not isinstance(row, dict):
            continue
        if row.get("tool_name") != "remember_info" and row.get("payload_name") not in (
            "tool_remember_info_input",
        ):
            # payload_name is the reliable marker when tool_name is absent.
            if "remember_info" not in str(row.get("payload_name") or ""):
                continue
        parsed_payload: Any = row.get("payload_json")
        if isinstance(parsed_payload, str):
            try:
                parsed_payload = json.loads(parsed_payload)
            except (ValueError, TypeError):
                parsed_payload = None
        parsed = _parse_remember_info_input(parsed_payload)
        if parsed is not None:
            facts[parsed[0]] = parsed[1]
    if facts:
        return facts
    # Fallback: tool_start events (tool_input truncated to 1000 chars at
    # record time — a truncated JSON input simply fails to parse and is
    # skipped rather than guessed at).
    try:
        events = (
            trace_recorder.get_session_trace(
                session_id, limit=200, event_types=["tool_start"]
            )
            or []
        )
    except Exception as exc:  # noqa: BLE001 — hydration must never break a turn
        logger.debug("[Streaming] session hydration event read failed: %s", exc)
        return facts
    for row in events:  # already oldest-first
        if not isinstance(row, dict) or row.get("tool_name") != "remember_info":
            continue
        parsed = _parse_remember_info_input(row.get("tool_input"))
        if parsed is not None:
            facts[parsed[0]] = parsed[1]
    return facts


def _bind_tool_session_context(session_id: str, active_session: Any) -> None:
    """Bind this turn's chat ``session_id`` into the load-time builtin
    tool contexts (fail-open).

    Builtin tools (``compact_session`` above all) close over the
    ``RuntimeContext`` created once at ``load_agent`` time, whose
    ``session_config`` never receives the per-turn chat session id — the
    streaming dispatcher held it only in graph state. Writing it into
    every live ctx before the graph runs makes the tools' closures see
    the current session. Gated by the same fail-open hydration flag as
    the state hydration below (kill-switch symmetry).
    """
    try:
        if isinstance(active_session, dict) and session_id:
            active_session["session_id"] = session_id
    except Exception:  # noqa: BLE001 — binding must never break a turn
        pass
    if not _session_hydration_enabled():
        return
    try:
        from common_lib.modules.orchestration.agents.agent.execution.tools.builtins import (
            bind_builtin_session_context,
        )

        bound = bind_builtin_session_context(
            session_id,
            active_session if isinstance(active_session, dict) else None,
        )
        logger.debug(
            "[Streaming] Tool ctx session binding session=%s contexts=%d",
            session_id,
            bound,
        )
    except Exception as exc:  # noqa: BLE001 — binding must never break a turn
        logger.debug("[Streaming] tool ctx session binding unavailable: %s", exc)


# ── Prior-turn tool-result facts (FLOW20_CHAT_BELLS_ETRM B2/B4cont/B6) ────
# Only ``remember_info`` inputs and user/final pairs hydrated across
# turns; actual tool OUTPUTS (trade.get, valuation MTM, ...) lived only
# in ``tool_end`` trace events and never reached later prompts, so a
# follow-up turn denied numbers that earlier turns had computed. The
# facts below are rebuilt from those same ``tool_end`` events (result
# truncated to 1000 chars at record time — enough for scalar fields),
# bounded and deduped, and injected as structured_state
# ``prior_tool_facts`` plus a ``tool-evidence:`` block on the hydrated
# transcript. Caller/checkpoint precedence is unchanged: facts are only
# merged when the caller supplied no structured state (underneath
# checkpoint values), and the transcript block only appears on the
# trace-store history path.

_TOOL_FACT_MAX_LINES = 25
_TOOL_FACT_MAX_CHARS = 2500
_TOOL_FACT_PER_TOOL_MAX = 12
_TOOL_FACT_VALUE_MAX_CHARS = 80
_TOOL_FACT_EXCLUDED_TOOLS = frozenset(
    {"categorize_conversation_intent", "compact_session"}
)
_TOOL_FACT_SKIP_KEYS = frozenset({"created_at", "updated_at", "timestamp", "tool_name"})


def _tool_fact_scalars(parsed: Any, depth: int = 0) -> list[tuple[str, str]]:
    """Scalar ``(key, value)`` leaves of a parsed tool result (bounded)."""
    if depth > 3:
        return []
    out: list[tuple[str, str]] = []
    if isinstance(parsed, dict):
        items = list(parsed.items())
    elif isinstance(parsed, list):
        # Scalar list entries carry no key semantics; only recurse.
        items = [(None, child) for child in parsed]
    else:
        return out
    for key, value in items:
        if isinstance(value, (dict, list)):
            out.extend(_tool_fact_scalars(value, depth + 1))
        elif key is None or value is None:
            continue
        elif str(key).lower() in _TOOL_FACT_SKIP_KEYS:
            continue
        elif isinstance(value, bool):
            out.append((str(key), "true" if value else "false"))
        elif isinstance(value, (int, float)):
            out.append((str(key), str(value)))
        elif isinstance(value, str):
            text = value.strip()
            if text:
                out.append((str(key), text[:_TOOL_FACT_VALUE_MAX_CHARS]))
        if len(out) >= _TOOL_FACT_PER_TOOL_MAX:
            break
    return out


def _extract_tool_result_facts(tool_name: str, raw: Any) -> list[tuple[str, str]]:
    """Key scalar fields from one recorded tool result.

    Results are recorded as (≤1000-char) strings — usually JSON. A
    truncated JSON object still yields its complete leading pairs via a
    regex fallback; anything unparseable yields no facts (never guessed).
    """
    if not tool_name or tool_name in _TOOL_FACT_EXCLUDED_TOOLS:
        return []
    if raw is None:
        return []
    text = raw if isinstance(raw, str) else json.dumps(raw, default=str)
    text = text.strip()
    if not text:
        return []
    parsed: Any = None
    try:
        parsed = json.loads(text)
    except (ValueError, TypeError):
        match = re.search(r"\{.*\}", text, re.S)
        if match:
            try:
                parsed = json.loads(match.group(0))
            except (ValueError, TypeError):
                parsed = None
    if parsed is not None:
        return _tool_fact_scalars(parsed)
    pairs: list[tuple[str, str]] = []
    for key, value in re.findall(
        r'"([A-Za-z0-9_.\-]{1,40})"\s*:\s*("(?:[^"\\]|\\.){0,80}"|-?\d[\d,.]*)',
        text[:1000],
    ):
        if key.lower() in _TOOL_FACT_SKIP_KEYS:
            continue
        if value.startswith('"'):
            try:
                value = str(json.loads(value))
            except (ValueError, TypeError):
                value = value[1:-1]
        pairs.append((key, value[:_TOOL_FACT_VALUE_MAX_CHARS]))
        if len(pairs) >= _TOOL_FACT_PER_TOOL_MAX:
            break
    return pairs


def _prior_tool_facts_from_trace_store(
    trace_recorder: Any, session_id: str, since_created_at: str | None = None
) -> list[str]:
    """Compact ``tool: key=value, ...`` fact lines from prior tool ends.

    Chronological; the latest value wins per (tool, key) and moves to
    the end. Bounded to the most recent lines / characters. When a
    compaction cutoff is given, only tool results recorded after it are
    used (the summary replaces older evidence).
    """
    try:
        # API default limit (rows are oldest-first): recent facts win via
        # the ordered-dict overwrite below, bounded by the line/char caps.
        events = (
            trace_recorder.get_session_trace(
                session_id, limit=1000, event_types=["tool_end"]
            )
            or []
        )
    except Exception as exc:  # noqa: BLE001 — hydration must never break a turn
        logger.debug("[Streaming] prior tool facts read failed: %s", exc)
        return []
    ordered: dict[tuple[str, str], str] = {}
    for row in events:  # oldest-first
        if not isinstance(row, dict):
            continue
        if since_created_at:
            created_at = row.get("created_at")
            if isinstance(created_at, str) and created_at < since_created_at:
                continue
        tool_name = row.get("tool_name")
        if not isinstance(tool_name, str) or not tool_name:
            continue
        for key, value in _extract_tool_result_facts(tool_name, row.get("tool_result")):
            fact_key = (tool_name, key)
            ordered.pop(fact_key, None)  # latest wins, moves to the end
            ordered[fact_key] = value
    grouped: dict[str, list[tuple[str, str]]] = {}
    for (tool_name, key), value in ordered.items():
        grouped.setdefault(tool_name, []).append((key, value))
    lines = [
        f"{tool_name}: " + ", ".join(f"{key}={value}" for key, value in items)
        for tool_name, items in grouped.items()
    ]
    lines = lines[-_TOOL_FACT_MAX_LINES:]
    while lines and len("\n".join(lines)) > _TOOL_FACT_MAX_CHARS:
        lines.pop(0)
    return lines


def _parse_trace_payload(row: Any) -> dict[str, Any] | None:
    """Parsed ``payload_json`` dict for a trace payload row, else None."""
    if not isinstance(row, dict):
        return None
    parsed: Any = row.get("payload_json")
    if isinstance(parsed, str):
        try:
            parsed = json.loads(parsed)
        except (ValueError, TypeError):
            return None
    return parsed if isinstance(parsed, dict) else None


def _is_compaction_payload(row: dict[str, Any], parsed: dict[str, Any]) -> bool:
    return row.get("payload_name") == "compaction_summary" or (
        "compaction_summary" in parsed
    )


def _latest_compaction(
    trace_recorder: Any, session_id: str
) -> tuple[str | None, str | None]:
    """``(summary_text, created_at)`` of the newest compaction payload."""
    try:
        payloads = (
            trace_recorder.get_payloads_for_session(
                session_id,
                limit=200,
                payload_types=["conversation_history"],
            )
            or []
        )
    except Exception as exc:  # noqa: BLE001 — hydration must never break a turn
        logger.debug("[Streaming] compaction lookup failed: %s", exc)
        return None, None
    for row in payloads:  # newest-first: first match is the latest
        parsed = _parse_trace_payload(row)
        if parsed is None or not _is_compaction_payload(row, parsed):
            continue
        text = str(
            parsed.get("compaction_summary") or parsed.get("summary") or ""
        ).strip()
        created_at = row.get("created_at")
        return text or None, created_at if isinstance(created_at, str) else None
    return None, None


def _conversation_history_from_trace_store(trace_recorder: Any, session_id: str) -> str:
    """Rebuild the ``user:/assistant:`` transcript from trace payloads.

    Uses the per-turn ``conversation_history`` payloads streaming records
    at turn end (``{user_message, final_answer}``), bounded to the most
    recent turns / characters so a long session cannot blow the prompt.

    A ``compaction_summary`` payload (written by the ``compact_session``
    builtin) replaces every older turn: the summary leads, turns after
    it follow verbatim (bounded). Prior-turn tool-result facts are
    appended as a ``tool-evidence:`` block (post-compaction ones only
    when a compaction cutoff exists) so numbers computed by earlier
    turns' tools are visible to this turn's prompt.
    """
    try:
        payloads = (
            trace_recorder.get_payloads_for_session(
                session_id,
                limit=200,
                payload_types=["conversation_history"],
            )
            or []
        )
    except Exception as exc:  # noqa: BLE001 — hydration must never break a turn
        logger.debug("[Streaming] session hydration history read failed: %s", exc)
        return ""
    summary_line: str | None = None
    compaction_cutoff: str | None = None
    turns: list[str] = []
    for row in reversed(payloads):  # newest-first → oldest-first
        parsed = _parse_trace_payload(row)
        if parsed is None:
            continue
        if _is_compaction_payload(row, parsed):
            text = str(
                parsed.get("compaction_summary") or parsed.get("summary") or ""
            ).strip()
            if text:
                summary_line = f"assistant: [Session summary from compaction] {text}"
                turns = []  # summary replaces all older turns
            created_at = row.get("created_at")
            compaction_cutoff = (
                created_at if isinstance(created_at, str) else compaction_cutoff
            )
            continue
        user_message = str(parsed.get("user_message") or "").strip()
        final_answer = str(parsed.get("final_answer") or "").strip()
        if user_message:
            turns.append(f"user: {user_message}")
        if final_answer:
            turns.append(f"assistant: {final_answer}")
    keep_turns = _SESSION_HYDRATION_MAX_TURNS * 2 - (1 if summary_line else 0)
    turns = turns[-keep_turns:] if keep_turns > 0 else []
    facts = _prior_tool_facts_from_trace_store(
        trace_recorder, session_id, since_created_at=compaction_cutoff
    )
    evidence_block: list[str] = []
    if facts:
        evidence_block = ["[Prior tool evidence from earlier turns in this session]"]
        evidence_block.extend(f"tool-evidence: {line}" for line in facts)

    def _assemble() -> str:
        head = [summary_line] if summary_line else []
        return "\n".join(head + turns + evidence_block)

    # Bounded assembly: drop oldest ordinary turns first; the summary
    # line and the (already capped) evidence block are protected.
    while turns and len(_assemble()) > _SESSION_HYDRATION_MAX_HISTORY_CHARS:
        turns.pop(0)
    parts = ([summary_line] if summary_line else []) + turns + evidence_block
    history = "\n".join(parts)
    if len(history) > _SESSION_HYDRATION_MAX_HISTORY_CHARS:
        history = history[-_SESSION_HYDRATION_MAX_HISTORY_CHARS:]
    return history


def _session_state_from_chat_settings(
    session_id: str,
) -> tuple[str, dict[str, Any]]:
    """Caller-persisted history/state from chat-settings metadata (read-only).

    Reads ``metadata.conversation_history`` / ``metadata.structured_state``
    through the chat-settings service. Best-effort: any failure (no DB,
    no service) degrades to empty — hydration from trace/checkpoint has
    already been attempted by the caller.
    """
    try:
        from common_lib.modules.agents.chat_settings.service import (
            get_chat_settings_service,
        )

        svc = get_chat_settings_service()
        if svc is None:
            return "", {}
        persisted = svc.get_session_state(session_id)
        if not isinstance(persisted, dict):
            return "", {}
        history = persisted.get("conversation_history")
        structured = persisted.get("structured_state")
        return (
            history if isinstance(history, str) else "",
            structured if isinstance(structured, dict) else {},
        )
    except Exception as exc:  # noqa: BLE001 — fallback source, never fatal
        logger.debug("[Streaming] chat-settings session state unavailable: %s", exc)
        return "", {}


def _hydrate_session_state(
    session_id: str,
    trace_recorder: Any,
    existing: dict[str, Any],
    caller_history: str | None,
    caller_structured: dict[str, Any] | None,
) -> tuple[str, dict[str, Any]]:
    """Resolve ``(conversation_history, structured_state)`` for a new turn.

    Per field: an explicitly supplied caller value (not ``None``) wins
    verbatim. Otherwise the LangGraph checkpoint values (``existing``)
    win, with trace-store facts merged underneath (the ``remember_info``
    builtin mutates no graph state, so its facts only exist in the trace
    store). Chat-settings metadata is the last resort, consulted only
    when nothing above produced a value.
    """
    if not _session_hydration_enabled():
        return (
            caller_history if caller_history is not None else "",
            dict(caller_structured) if caller_structured is not None else {},
        )

    checkpoint_history = existing.get("conversation_history") if existing else None
    checkpoint_structured = existing.get("structured_state") if existing else None

    if caller_history is not None:
        history = caller_history
    elif isinstance(checkpoint_history, str) and checkpoint_history.strip():
        # Checkpoint wins — unless it is a strict prefix of the
        # trace-store rebuild, i.e. stale by one or more turns (the
        # graph never appends the just-finished turn to the
        # checkpointed field, so it lags the durable trace). Equal
        # keeps the checkpoint verbatim; a non-prefix checkpoint
        # (checkpoint-only turns) also keeps it.
        history = checkpoint_history
        _trace_history = _conversation_history_from_trace_store(
            trace_recorder, session_id
        )
        if (
            _trace_history
            and len(_trace_history) > len(checkpoint_history)
            and _trace_history.startswith(checkpoint_history)
        ):
            history = _trace_history
    else:
        history = _conversation_history_from_trace_store(trace_recorder, session_id)

    if caller_structured is not None:
        structured: dict[str, Any] = dict(caller_structured)
    else:
        structured = _remembered_facts_from_trace_store(trace_recorder, session_id)
        # Prior-turn tool-result facts merge underneath checkpoint values
        # (checkpoint wins on conflict, mirroring the remember_info merge).
        _summary_text, _compaction_cutoff = _latest_compaction(
            trace_recorder, session_id
        )
        _tool_facts = _prior_tool_facts_from_trace_store(
            trace_recorder,
            session_id,
            since_created_at=_compaction_cutoff
            if isinstance(_compaction_cutoff, str)
            else None,
        )
        if _tool_facts:
            structured["prior_tool_facts"] = _tool_facts
        if isinstance(checkpoint_structured, dict) and checkpoint_structured:
            structured.update(checkpoint_structured)

    if (
        caller_history is None
        and caller_structured is None
        and not history
        and not structured
    ):
        settings_history, settings_structured = _session_state_from_chat_settings(
            session_id
        )
        history = history or settings_history
        structured = structured or settings_structured

    return history, structured


def _token_counts_from_usage(raw: Any) -> tuple[int | None, int | None]:
    """(input_tokens, output_tokens) from any usage shape, else (None, None).

    Accepts LangChain ``usage_metadata`` (input/output spellings),
    OpenAI-compat flat keys (prompt/completion spellings), a nested
    ``token_usage`` dict, and SDK objects. ``None`` = provider
    reported nothing — callers omit the fields instead of emitting
    zeros that read as measured usage.
    """
    if raw is None:
        return None, None
    if hasattr(raw, "model_dump"):
        try:
            raw = raw.model_dump()
        except Exception:  # noqa: BLE001 — fall through to attribute reads
            pass
    if not isinstance(raw, dict):
        raw = {
            "input_tokens": getattr(raw, "input_tokens", None),
            "output_tokens": getattr(raw, "output_tokens", None),
            "prompt_tokens": getattr(raw, "prompt_tokens", None),
            "completion_tokens": getattr(raw, "completion_tokens", None),
        }

    def _coerce(value: Any) -> int | None:
        return (
            int(value)
            if isinstance(value, (int, float)) and not isinstance(value, bool)
            else None
        )

    input_tokens = _coerce(raw.get("input_tokens", raw.get("prompt_tokens")))
    output_tokens = _coerce(raw.get("output_tokens", raw.get("completion_tokens")))
    return input_tokens, output_tokens


def _extract_token_usage(output: Any) -> tuple[int | None, int | None]:
    """Token counts from an ``on_chat_model_end`` output payload.

    LangGraph events carry an ``AIMessage`` object (not a dict), a
    ``ChatResult``, or a ``{"messages": [...]}`` dict. Previously only
    the dict shape was read, so real provider usage always surfaced
    as zeros. Checks, in order: ``usage_metadata``, flat
    ``response_metadata`` keys, nested ``response_metadata["token_usage"]``,
    and a direct ``usage`` attribute/dict.
    """
    candidates: list[Any] = []
    if isinstance(output, dict):
        messages = output.get("messages") or []
        if isinstance(messages, list) and messages:
            candidates.append(messages[-1])
        candidates.append(output)
    else:
        generations = getattr(output, "generations", None) or []
        if generations:
            first = generations[0]
            candidates.append(getattr(first, "message", first))
        candidates.append(output)
    for candidate in candidates:
        if candidate is None:
            continue
        usage_metadata = (
            candidate.get("usage_metadata")
            if isinstance(candidate, dict)
            else getattr(candidate, "usage_metadata", None)
        )
        counts = _token_counts_from_usage(usage_metadata)
        if counts != (None, None):
            return counts
        metadata = (
            candidate.get("response_metadata")
            if isinstance(candidate, dict)
            else getattr(candidate, "response_metadata", None)
        )
        if isinstance(metadata, dict):
            counts = _token_counts_from_usage(metadata)
            if counts != (None, None):
                return counts
            counts = _token_counts_from_usage(metadata.get("token_usage"))
            if counts != (None, None):
                return counts
        direct = (
            candidate.get("usage")
            if isinstance(candidate, dict)
            else getattr(candidate, "usage", None)
        )
        counts = _token_counts_from_usage(direct)
        if counts != (None, None):
            return counts
    return None, None


def _content_to_text(content: Any) -> str:
    """Flatten any LangChain message-content shape to plain text.

    Shapes seen on the openai-compatible path: a plain string, a list of
    content blocks (``{"type": "text", "text": ...}`` dicts or block
    objects), or a single block dict. Non-text blocks contribute nothing.
    """
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, (list, tuple)):
        return "".join(_content_to_text(item) for item in content)
    if isinstance(content, dict):
        for key in ("text", "content", "thinking", "reasoning_content", "reasoning"):
            value = content.get(key)
            if value is None:
                continue
            text = value if isinstance(value, str) else _content_to_text(value)
            if text:
                return text
        return ""
    for attr in ("text", "content"):
        value = getattr(content, attr, None)
        if isinstance(value, str) and value:
            return value
        if isinstance(value, (list, tuple)):
            text = _content_to_text(value)
            if text:
                return text
    return ""


def _message_text(message: Any) -> str:
    """Assistant text carried by one message object/dict.

    ``content`` wins; reasoning-style providers (gpt-oss class) may leave
    ``content`` empty and carry the text in ``additional_kwargs``
    (``reasoning_content``/``reasoning``) — mirror the openai_compat
    normalizer's fallback so that text is not lost.
    """
    if message is None:
        return ""
    if isinstance(message, str):
        return message
    if isinstance(message, dict):
        text = _content_to_text(message.get("content"))
        if text:
            return text
        for key in ("text", "reasoning_content", "reasoning"):
            text = _content_to_text(message.get(key))
            if text:
                return text
        kwargs = message.get("additional_kwargs")
        if isinstance(kwargs, dict):
            for key in ("reasoning_content", "reasoning", "content", "text"):
                text = _content_to_text(kwargs.get(key))
                if text:
                    return text
        return ""
    text = _content_to_text(getattr(message, "content", None))
    if text:
        return text
    kwargs = getattr(message, "additional_kwargs", None)
    if isinstance(kwargs, dict):
        for key in ("reasoning_content", "reasoning", "content", "text"):
            text = _content_to_text(kwargs.get(key))
            if text:
                return text
    for attr in ("reasoning_content", "reasoning", "text"):
        text = _content_to_text(getattr(message, attr, None))
        if text:
            return text
    return ""


def _extract_llm_response_text(output: Any) -> str:
    """Assistant text from an ``on_chat_model_end`` output payload.

    LangGraph v2 yields an ``AIMessage`` object or a ``ChatResult``
    (``generations[0][0].message``), not only the legacy
    ``{"messages": [...]}`` dict — the dict-only read recorded every
    ``llm_response`` payload as ``""`` despite real output tokens.
    """
    if output is None:
        return ""
    if isinstance(output, str):
        return output
    candidates: list[Any] = []
    if isinstance(output, dict):
        messages = output.get("messages")
        if isinstance(messages, list):
            candidates.extend(reversed(messages))
        generations = output.get("generations")
    else:
        generations = getattr(output, "generations", None)
    if generations:
        flat: list[Any] = []
        for group in generations:
            if isinstance(group, (list, tuple)):
                flat.extend(group)
            elif group is not None:
                flat.append(group)
        for gen in flat:
            message = (
                gen.get("message", gen)
                if isinstance(gen, dict)
                else getattr(gen, "message", gen)
            )
            candidates.append(message)
            candidates.append(
                gen.get("text") if isinstance(gen, dict) else getattr(gen, "text", None)
            )
    candidates.append(output)
    for candidate in candidates:
        text = _message_text(candidate)
        if text:
            return text
    return ""


# ── Final-answer selection (FLOW20_CHAT_RELITMUS_LCA T3) ─────────────────
# The terminal user-visible answer used to have exactly one source: an
# AgentFinish captured on on_chain_end under a narrow shape (dict
# output + "agent_outcome" key + isinstance(AgentFinish) +
# return_values["output"] only), overwritten by every later chain_end.
# Any shape/key/class drift silently emptied it, and an upstream
# extractive-fallback finish (evidence concatenated) was delivered
# unchecked — the model FINAL sat in the llm_response payload while
# the user got the tool-evidence dump. Selection precedence is now:
#   1. AgentFinish final_answer (unless it is an evidence dump),
#   2. last assistant LLM text (FINAL:-marked or plain non-action),
#   3. last tool output (fallback only).

_FINAL_MARKER_RE = re.compile(
    r"(?i)(?:FINAL ANSWER|FINAL|CONCLUSION|RESPONSE):\s*(.*)", re.DOTALL
)
_AGENT_FINISH_OUTPUT_KEYS = (
    "output",
    "final_answer",
    "answer",
    "text",
    "result",
    "final_output",
)


def _final_marker_text(text: Any) -> str:
    """Text after a FINAL:/Final Answer:/CONCLUSION:/RESPONSE: marker."""
    if not isinstance(text, str) or not text.strip():
        return ""
    match = _FINAL_MARKER_RE.search(text)
    if match and match.group(1).strip():
        return match.group(1).strip()
    return ""


def _is_action_like_text(text: Any) -> bool:
    """True when assistant text is a tool-call instruction, not a final."""
    if not isinstance(text, str) or not text.strip():
        return False
    stripped = text.strip()
    if stripped.startswith("Action:"):
        return True
    if re.search(r"(?m)^Action\s*:", stripped):
        return True
    if stripped.startswith("{"):
        try:
            parsed = json.loads(stripped)
        except (ValueError, TypeError):
            parsed = None
        if isinstance(parsed, dict) and "tool" in parsed:
            return True
    return False


def _outcome_return_values(outcome: Any) -> dict:
    """``return_values`` dict of an AgentFinish-like outcome, else {}.

    Duck-typed (attribute or dict shape, optionally wrapped under an
    ``agent_outcome`` key) so a finish built against a sibling
    AgentFinish class — or keyed ``final_answer``/``answer`` instead
    of ``output`` — is still captured instead of silently emptying.
    """
    if isinstance(outcome, dict):
        if "agent_outcome" in outcome:
            return _outcome_return_values(outcome.get("agent_outcome"))
        values = outcome.get("return_values")
        return values if isinstance(values, dict) else {}
    values = getattr(outcome, "return_values", None)
    return values if isinstance(values, dict) else {}


def _agent_finish_output(outcome: Any) -> str:
    """Final text carried by an AgentFinish-like outcome, else ""."""
    if outcome is None or isinstance(outcome, str):
        return ""
    values = _outcome_return_values(outcome)
    for key in _AGENT_FINISH_OUTPUT_KEYS:
        value = values.get(key)
        if value is not None and str(value).strip():
            return str(value)
    log = (
        outcome.get("log")
        if isinstance(outcome, dict)
        else getattr(outcome, "log", None)
    )
    if isinstance(log, str) and log.strip():
        return _final_marker_text(log)
    return ""


def _looks_like_evidence_dump(text: Any, tool_outputs: Any) -> bool:
    """True when ``text`` is a tool-evidence dump, not an authored final.

    Covers the extractive-fallback shape ("Based on tool results:"
    plus every observation), loop/hallucination aborts carrying the
    gathered evidence, and texts embedding a whole tracked tool
    output verbatim.
    """
    if not isinstance(text, str) or not text.strip():
        return False
    stripped = text.strip()
    if stripped.startswith("Based on tool results:"):
        return True
    if stripped.startswith("Stopped:") and "Gathered so far:" in stripped:
        return True
    for output in tool_outputs or []:
        candidate = str(output).strip()
        if len(candidate) >= 100 and candidate in stripped:
            return True
    return False


def _assistant_final_text(text: Any) -> str:
    """User-visible final carried by the last assistant LLM text.

    A FINAL:-family marker wins (marker stripped); plain text is
    delivered as-is unless it is a tool Action (an intermediate turn,
    never a final answer).
    """
    if not isinstance(text, str) or not text.strip():
        return ""
    marked = _final_marker_text(text)
    if marked:
        return marked
    if _is_action_like_text(text):
        return ""
    return text.strip()


def _select_final_answer(
    agent_finish_text: Any, assistant_text: Any, tool_outputs: Any
) -> str:
    """Precedence: AgentFinish final > assistant FINAL > tool fallback.

    A dump-shaped AgentFinish never beats an existing assistant
    FINAL; it is only delivered when nothing better exists.
    """
    finish = str(agent_finish_text) if isinstance(agent_finish_text, str) else ""
    if finish.strip() and not _looks_like_evidence_dump(finish, tool_outputs):
        return finish
    assistant_final = _assistant_final_text(assistant_text)
    if assistant_final:
        return assistant_final
    if finish.strip():
        return finish
    for output in reversed(list(tool_outputs or [])):
        if isinstance(output, str) and output.strip():
            return output
        if output is not None and str(output).strip():
            return str(output)
    return ""


# ── Graph recursion headroom (usecase 014 shared-infra fit) ──────────
# LangGraph ``recursion_limit`` counts Pregel supersteps (ticks), NOT LLM
# turns. The ReAct graph (workflows/agentic/builder.py) spends ticks as:
#   preprocess_input -> cognitive_preprocess          (2 initial ticks)
#   per LLM turn: agent_thinking (+ execute_tool when the turn issues a
#     tool; ``should_finish`` is the conditional-edge router, not a tick)
#                                                     (≤2 ticks/turn)
#   finish chain: auto_extract -> aggregate_results ->
#     finalize_turn -> cognitive_finalize             (4 ticks)
#   optional saga_rollback detour before auto_extract (1 tick)
# The former hardcoded recursion_limit=25 therefore died after ~8 tool
# iterations (014 T1: 2 + 10*2 ticks, killed advancing to finalize_turn
# with a verified FINAL already drafted) — far below the shared
# LoopBreakerConfig ceiling of 25 LLM *turns*, whose ladder never got to
# deliver its finish. Headroom is derived from that same single-sourced
# ceiling so the breaker stays the terminating policy and this limit is
# only the backstop that lets its finalize ticks run (default 25 -> 57).
_GRAPH_TICKS_INITIAL = 2
_GRAPH_TICKS_PER_TURN = 2
_GRAPH_TICKS_FINISH = 4
_GRAPH_TICKS_SAGA_ROLLBACK = 1


def _graph_recursion_limit(max_steps: int) -> int:
    """Superstep budget for the ReAct graph given the breaker step ceiling."""
    steps = max(1, int(max_steps))
    return (
        _GRAPH_TICKS_INITIAL
        + _GRAPH_TICKS_PER_TURN * steps
        + _GRAPH_TICKS_FINISH
        + _GRAPH_TICKS_SAGA_ROLLBACK
    )


def _is_recursion_limit_error(exc: BaseException) -> bool:
    """True iff ``exc`` is LangGraph's recursion-limit termination."""
    if type(exc).__name__ == "GraphRecursionError":
        return True
    return "recursion limit" in str(exc).lower()


def _resolve_hitl_choice_from_decision(
    decision: Dict[str, Any], session_id: str
) -> None:
    """Forward a UI choice resolution to the execution-side registry.

    U's ReAct ladder L4 emits ``waiting_for_approval`` (pending_action.choice,
    run_id derived session/execution-side) and polls
    ``react_master_agent.pop_hitl_resolution(run_id)``. The resolver seam is
    ``resolve_hitl_choice(run_id, choice_id)`` (react_master_agent.py:248).
    run_id resolution mirrors U's ``_breaker_run_id``: explicit
    ``run_id``/``execution_id`` in the decision payload wins, else the
    streaming ``session_id`` (thread key). Failure/missing registry entry
    logs a warning and never blocks the stream — the approved action above
    already governs resumption.
    """
    choice_id = decision.get("choice_id")
    if not choice_id:
        return
    run_id = str(
        decision.get("run_id") or decision.get("execution_id") or session_id or ""
    )
    if not run_id:
        logger.warning(
            "[Streaming] HITL choice_id present but no run_id/session to resolve against; skipping"
        )
        return
    try:
        from common_lib.modules.orchestration.agents.agent.execution.react_master_agent import (
            resolve_hitl_choice,
        )

        resolve_hitl_choice(run_id, str(choice_id))
    except Exception as exc:  # noqa: BLE001 — resolver errors never block the stream
        logger.warning(
            "[Streaming] HITL choice resolution failed (run_id=%s): %s; approving as before",
            run_id,
            exc,
        )


async def _stream_agent_generator_inner(
    message: str,
    session_id: str,
    decision: Optional[Dict[str, Any]] = None,
    agent_id: Optional[str] = None,
    system_prompt: Optional[str] = None,
    model_path: Optional[str] = None,
    provider: Optional[str] = None,
    loop_id: Optional[str] = None,
    reasoning_mode: bool = False,
    reasoning_plan_id: Optional[str] = None,
    reasoning_level: str = "brief",
    trace_id_override: str | None = None,
    tool_ids: Optional[list[str]] = None,
    conversation_history: str | None = None,
    structured_state: Optional[Dict[str, Any]] = None,
) -> AsyncGenerator[str, None]:
    """
    Stream LangGraph ``astream_events`` as SSE-formatted trace events.

    Args:
        message:    The user's input message.
        session_id: Persistent thread ID for checkpointing.
        conversation_history: Explicit prior transcript. ``None`` (the
            default) hydrates from the persisted session (checkpoint /
            trace store / chat settings) for this ``session_id``; any
            supplied value — including ``""`` — wins verbatim.
        structured_state: Explicit structured state, same rule as
            ``conversation_history``. ``None`` hydrates.

    Yields:
        ``data: <json>\\n\\n`` strings (Server-Sent Events).
    """
    from app.modules.agents.runtime.core.agent_loader import (
        get_master_agent,
        get_active_session,
    )
    from app.core.common_lib_integration import common_memory
    from common_lib.modules.orchestration.agents.agent.tracing import TraceRecorder
    from common_lib.modules.integration.ports.observability.tracing_port import (
        get_current_correlation_id,
    )
    from common_lib.modules.observability.constants import TRACE_FULL_PAYLOADS
    from common_lib.modules.agentic_loop.service import _get_circuit_breaker_service
    from common_lib.modules.common.feature_flags import is_enabled_fail_closed

    active_session = get_active_session()

    req_provider = provider
    req_model = model_path

    current_provider = active_session.get("provider")
    current_model = active_session.get("model")

    # FLOWVERIF: effective tool_ids (chat settings merged with usecase
    # launch tools_allow globs by apply_settings_to_request) reload the
    # agent when they differ from the active whitelist. Empty/None keeps
    # legacy behaviour (active whitelist reused, no reload on this alone).
    _effective_tool_ids = (
        list(tool_ids) if tool_ids else active_session.get("whitelist")
    )
    _tool_ids_changed = bool(tool_ids) and set(tool_ids) != set(
        active_session.get("whitelist") or []
    )
    if (
        (req_provider and req_provider != current_provider)
        or (req_model and req_model != current_model)
        or _tool_ids_changed
    ):
        logger.info(
            f"[Streaming] Hot-swapping agent model/provider: "
            f"Current: {current_provider}/{current_model} -> Requested: {req_provider}/{req_model}"
        )
        from app.modules.agents.runtime.core.agent_loader import load_agent

        load_agent(
            model_path=req_model,
            provider=req_provider or "vllm",
            agent_id=agent_id or active_session.get("agent_id", "master_agent"),
            agent_display_name=active_session.get("agent", "Master Agent"),
            tool_ids=_effective_tool_ids,
            system_prompt=system_prompt or active_session.get("system_prompt"),
            use_mcp_discovery=active_session.get("use_mcp_discovery", False),
            global_search_enabled=active_session.get("global_search_enabled", False),
            preload=True,
            skip_engine_deploy=False,
        )
        active_session = get_active_session()
        # Keep agent_id in active_session
        active_session["agent_id"] = agent_id or active_session.get(
            "agent_id", "master_agent"
        )

    agent = get_master_agent()
    # Bind this turn's chat session_id into the load-time builtin tool
    # contexts (compact_session closes over that ctx; without the binding
    # it can never find the session — FLOW20_CHAT_BELLS_ETRM B4).
    _bind_tool_session_context(session_id, active_session)
    trace_recorder = TraceRecorder(common_memory)
    # F2: when the wrapper opened a continued OTel span, its trace_id is
    # the DB recorder's trace_id too — one segment joins SSE events, span,
    # and trace rows. Absent tracing, legacy uuid behaviour is unchanged.
    trace_id = trace_id_override or str(uuid.uuid4())
    correlation_id = get_current_correlation_id()
    agent_id = active_session.get("agent_id", "unknown")
    provider = active_session.get("provider", "unknown")
    model_name = active_session.get("model", "unknown")

    # INSW: subscribe this stream to instructions_updated fan-out.
    _instructions_queue: asyncio.Queue | None = None
    try:
        _instructions_queue = asyncio.Queue(maxsize=64)
        register_instructions_subscriber(_instructions_queue)
        ensure_instructions_poller_task()
    except Exception as _instr_err:  # noqa: BLE001 — never break the stream
        logger.debug(
            "[Streaming] instructions subscription unavailable: %s", _instr_err
        )
        _instructions_queue = None

    # Loop breaker (shared sensor, rules-driven policy via integration.core).
    # Step budget is the SHARED LoopBreakerConfig policy (max_steps default
    # 25, env-overridable via from_settings) — the same single source the
    # ReAct graph breaker uses — NOT a streaming-local override. The former
    # local max_steps=8 (preserved from the pre-breaker hard-kill-8) burned
    # tool-heavy turns before synthesis could run: every arg-error retry,
    # productive tool step, and the synthesis turn itself counts as an LLM
    # turn (observe_step per llm_start), so 8 was exhausted mid-investigation
    # (FLOW20_CHAT_RELITMUS_ETL T1/T2). max_same_tool_total=8 (config
    # default) still preserves the per-tool guard. Trip semantics are >=.
    # Per-turn identity (session_id/agent_id below) is unchanged, and
    # seeding isolation is untouched: LoopBreaker seeds registry defaults
    # from LoopBreakerConfig() dataclass defaults, never from this
    # instance's config, so this breaker cannot become global policy.
    # None -> legacy counters below.
    _loop_breaker = None
    # Wave E1: legacy backstop limits single-sourced from LoopBreakerConfig.
    # _STREAMING_MAX_STEPS mirrors this breaker's effective max_steps so
    # the breaker-disabled backstop compare below uses the same budget;
    # the literal 25 is used ONLY if LoopBreakerConfig itself cannot be
    # imported (the dataclass default). The same-tool backstop tracks the
    # effective config's max_same_tool_total; the literal 8 is used ONLY
    # if LoopBreakerConfig itself cannot be imported.
    _STREAMING_MAX_STEPS = 25
    _legacy_same_tool_limit = 8
    try:
        from common_lib.modules.integration.core.loop_breaker import (
            LoopBreaker,
            LoopBreakerConfig,
        )

        _lb_cfg = LoopBreakerConfig.from_settings(None)
        _legacy_same_tool_limit = int(_lb_cfg.max_same_tool_total)
        _STREAMING_MAX_STEPS = int(_lb_cfg.max_steps)
        _loop_breaker = LoopBreaker(
            _lb_cfg, session_id=session_id, agent_id=str(agent_id)
        )
    except Exception as _lb_err:  # noqa: BLE001 — breaker absence must not break streaming
        logger.warning(
            "[Streaming] loop breaker unavailable (%s); legacy guards active", _lb_err
        )

    # Graph recursion headroom, derived from the same breaker ceiling
    # (see _graph_recursion_limit): supersteps, not turns — the breaker
    # (25 LLM turns by default) still terminates runaway loops; this
    # budget only guarantees its finalize ticks can run first.
    _recursion_limit = _graph_recursion_limit(_STREAMING_MAX_STEPS)

    # Track timing for instrumentation
    llm_start_times: dict[int, float] = {}
    tool_start_times: dict[str, float] = {}
    chain_start_times: dict[str, float] = {}

    try:
        if not agent or not agent.graph:
            yield _enc(
                {
                    "event_type": "error",
                    "content": "Agent not deployed. Call /deploy first.",
                }
            )
            return

        # ── Hot-swap system_prompt if provided ─────────────────
        if system_prompt and system_prompt != active_session.get("system_prompt", ""):
            active_session["system_prompt"] = system_prompt
            active_session["agent_id"] = agent_id or active_session.get(
                "agent_id", "unknown"
            )
            if hasattr(agent, "definition") and hasattr(
                agent.definition, "system_prompt_override"
            ):
                agent.definition.system_prompt_override = system_prompt
            logger.info("[Streaming] System prompt hot-swapped for turn.")

        initial: dict[str, Any] = {
            "input": message,
            "session_id": session_id,
            "intermediate_steps": [],
            # --- Provide defaults for ALL ReActState keys so LangGraph does not
            # silently reject the input on the first call to a fresh thread_id.
            # conversation_history / structured_state start from the caller's
            # explicit values (if any) and are replaced by the hydrated
            # session state in the session-load section below.
            "conversation_history": (
                conversation_history if conversation_history is not None else ""
            ),
            "agent_outcome": None,
            "structured_state": (
                dict(structured_state) if structured_state is not None else {}
            ),
            "hints": [],
            "operational_metadata": {},
            "context_metrics": {},
            "execution_constraints": {},
            "approved_actions": [],
        }

        # Extract chat-setting fields from structured_state into top-level
        # graph state so agent nodes can read them directly (e.g.
        # state["objective_id"], state["skill_id"], state["max_passes"],
        # state["quality_threshold"]) in addition to via
        # state["structured_state"].
        if structured_state:
            initial["objective_id"] = structured_state.get("objective_id")
            initial["skill_id"] = structured_state.get("skill_id")
            initial["skill_lifecycle_state"] = structured_state.get(
                "skill_lifecycle_state"
            )
            initial["max_passes"] = structured_state.get("max_passes", 3)
            initial["quality_threshold"] = structured_state.get(
                "quality_threshold", 0.8
            )
            initial["role_id"] = structured_state.get("role_id")
            initial["user_id"] = structured_state.get("user_id")

        # Objective ID for traceability (SSOT §19.1) — passed to every
        # trace_recorder call so traces link back to the originating objective.
        _objective_id = (
            structured_state.get("objective_id") if structured_state else None
        )

        # Handle HITL Decision: If the user approved/modified a tool call
        if decision:
            action = decision.get("action")
            if action in ("approve", "modify"):
                from common_lib.modules.governance.hitl.approval_service import (
                    get_hitl_service,
                )

                hitl_service = get_hitl_service()
                request_id = decision.get("request_id", "")
                decided_by = decision.get("decided_by", "runtime-user")
                tool_input = decision.get("tool_input") or {}
                if request_id:
                    if action == "modify":
                        hitl_service.modify(
                            request_id,
                            decided_by,
                            tool_input,
                            decision.get("notes", ""),
                        )
                    else:
                        hitl_service.approve(
                            request_id, decided_by, decision.get("notes", "")
                        )
                    hitl_service.execute(
                        request_id, "Agent runtime resumed after human decision"
                    )
                # Inject approval into high-level state so execute_tool_node sees it
                approved = _build_approved_action(decision)
                # We need to update the state BEFORE streaming. Without a
                # checkpointer the injection is impossible — log honestly
                # and continue rather than failing the whole turn.
                try:
                    agent.graph.update_state(
                        {"configurable": {"thread_id": session_id}},
                        {"approved_actions": [approved]},
                        as_node="agent_thinking",  # conditional edge resumes at tool execution
                    )
                except Exception as exc:  # noqa: BLE001 — no checkpointer set
                    logger.warning(
                        "[Streaming] approval injection unavailable (%s); "
                        "continuing without checkpointed state",
                        exc,
                    )
                logger.info(
                    "[Streaming] Injected approval for tool: %s", approved["tool"]
                )
                # HITL ladder resolution forward (after the approved action
                # is stored): a choice_id decision resolves U's pending
                # waiting_for_approval poll. Never blocks/errors the stream.
                _resolve_hitl_choice_from_decision(decision, session_id)
            elif action == "reject":
                from common_lib.modules.governance.hitl.approval_service import (
                    get_hitl_service,
                )

                request_id = decision.get("request_id", "")
                if request_id:
                    get_hitl_service().deny(
                        request_id,
                        decision.get("decided_by", "runtime-user"),
                        decision.get("notes", ""),
                    )
                yield _enc(
                    {
                        "event_type": "agent_complete",
                        "content": "Tool execution rejected by user.",
                    }
                )
                return
            elif action == "workflow_execute":
                # Handle workflow form submission - execute workflow with parameters
                workflow_id = decision.get("workflow_id")
                parameters = decision.get("parameters") or {}
                if workflow_id:
                    logger.info(
                        f"[Streaming] Executing workflow: {workflow_id} with params: {list(parameters.keys())}"
                    )
                    # Trace event for workflow start
                    yield trace(
                        "workflow",
                        f"▶ Workflow Started: {workflow_id}",
                        f"Parameters: {list(parameters.keys())}",
                    )
                    yield _enc(
                        {
                            "event_type": "workflow_start",
                            "workflow_id": workflow_id,
                            "content": f"Starting workflow: {workflow_id}",
                        }
                    )

                    try:
                        # Execute workflow via workflow service
                        result = await _execute_workflow_async(
                            workflow_id, parameters, session_id
                        )

                        if result.get("status") == "success":
                            output_files = result.get("output_files", [])
                            output_text = result.get("output_text", "")

                            # Trace event for workflow completion
                            yield trace(
                                "workflow",
                                f"✅ Workflow Completed: {workflow_id}",
                                f"Generated {len(output_files)} file(s)",
                            )
                            # Yield workflow completion event
                            yield _enc(
                                {
                                    "event_type": "workflow_complete",
                                    "workflow_id": workflow_id,
                                    "output_files": output_files,
                                    "output_text": output_text,
                                    "metadata": result.get("metadata", {}),
                                    "content": output_text
                                    or f"Workflow completed. Generated {len(output_files)} file(s).",
                                }
                            )

                            # Also yield as final answer for chat
                            if output_text:
                                _wf_content, _wf_sidecars = _extract_sidecars(
                                    output_text
                                )
                                yield _enc(
                                    _with_sidecars(
                                        {
                                            "event_type": "final_answer",
                                            "content": _wf_content,
                                        },
                                        _wf_sidecars,
                                    )
                                )
                        else:
                            yield trace(
                                "error",
                                f"❌ Workflow Failed: {workflow_id}",
                                result.get("error", "Unknown error"),
                            )
                            yield _enc(
                                {
                                    "event_type": "workflow_error",
                                    "workflow_id": workflow_id,
                                    "error": result.get("error", "Unknown error"),
                                    "content": f"Workflow failed: {result.get('error', 'Unknown error')}",
                                }
                            )
                    except Exception as e:
                        logger.error(f"[Streaming] Workflow execution failed: {e}")
                        yield trace(
                            "error", f"❌ Workflow Error: {workflow_id}", str(e)
                        )
                        yield _enc(
                            {
                                "event_type": "workflow_error",
                                "workflow_id": workflow_id,
                                "error": str(e),
                                "content": f"Workflow execution failed: {e}",
                            }
                        )
                    return

        # Inject operational metadata on the very first turn of this thread.
        # Graphs compiled without a checkpointer (e.g. cloud-provider agents
        # when the Postgres checkpointer is unavailable) raise ValueError
        # from get_state — treat that as "no prior state" instead of dying.
        try:
            current = agent.graph.get_state({"configurable": {"thread_id": session_id}})
        except Exception as exc:  # noqa: BLE001 — no checkpointer set
            logger.warning(
                "[Streaming] get_state unavailable (%s); treating as fresh thread",
                exc,
            )
            current = None
        existing = current.values if current and current.values else {}
        logger.info(
            "[Streaming] Checkpointed state keys=%s steps=%d outcome_type=%s",
            list(existing.keys()) if existing else "[]",
            len(existing.get("intermediate_steps", [])),
            type(existing.get("agent_outcome")).__name__,
        )

        # ── Cross-turn session hydration ────────────────────────────────
        # Without this, every turn started from the fresh initial state
        # above (``""`` / ``{}``) and clobbered any checkpointed state:
        # turn-1 ``remember_info`` facts were unreachable on turn 2 of the
        # same session. Explicit caller values win verbatim; otherwise
        # hydrate from checkpoint -> trace store -> chat-settings metadata
        # (see ``_hydrate_session_state``). Logs keys/lengths only.
        _hydrated_history, _hydrated_structured = _hydrate_session_state(
            session_id,
            trace_recorder,
            existing,
            conversation_history,
            structured_state,
        )
        initial["conversation_history"] = _hydrated_history
        initial["structured_state"] = _hydrated_structured
        logger.info(
            "[Streaming] Session hydration session=%s history_chars=%d "
            "structured_keys=%s caller_history=%s caller_structured=%s",
            session_id,
            len(_hydrated_history),
            sorted(_hydrated_structured.keys()),
            conversation_history is not None,
            structured_state is not None,
        )

        # Reset stale execution state so the graph runs fresh on each new message.
        # Without this, a previous AgentFinish/intermediate_steps in the checkpointer
        # causes the graph to immediately route to END with zero events.
        if not decision and existing and current is not None:
            try:
                agent.graph.update_state(
                    {"configurable": {"thread_id": session_id}},
                    {"agent_outcome": None, "intermediate_steps": []},
                )
                logger.info(
                    "[Streaming] Reset stale agent_outcome and intermediate_steps."
                )
            except Exception as exc:  # noqa: BLE001 — no checkpointer set
                logger.warning(
                    "[Streaming] update_state unavailable (%s); skipping reset", exc
                )

        if current is None or not current.values.get("operational_metadata"):
            vram = {}
            try:
                from common_lib.modules.ai_models.llm.vllm_fleet_manager import (
                    vllm_fleet,
                )

                vram = vllm_fleet.get_gpu_memory()
            except:
                pass

            op_meta = {
                "agent_name": active_session.get("agent", "Agent"),
                "agent_id": active_session.get("agent_id", "unknown"),
                "model": active_session.get("model", "unknown"),
                "provider": active_session.get("provider", "unknown"),
                "deployed_at": datetime.now().isoformat(),
                "status": "active",
                "vram_usage": vram,
                "tools": active_session.get("tools", []),
                "capabilities": active_session.get("capabilities", {}),
                "discovery_status": active_session.get("discovery_status", {}),
                "system_prompt": active_session.get("system_prompt", ""),
                "full_definition": active_session.get("full_definition", {}),
            }
            initial["operational_metadata"] = op_meta

            # ── DB SYNC: Hydrate AgentSession & SessionState ──────────────────
            try:
                from app.modules.agents.routes.session_routes import get_db_session
                from app.modules.agents.runtime.session_models import (
                    AgentSession,
                    SessionState,
                )
                from sqlmodel import select

                # Use a local session context to ensure commit
                from common_lib.modules.data_pipeline.storage.db.engine import (
                    get_engine as _get_engine,
                )

                db_engine = _get_engine()
                from sqlmodel import Session as SQLSession

                with SQLSession(db_engine) as db_sync:
                    session_record = db_sync.get(AgentSession, session_id)
                    if session_record:
                        # Hydrate summary if missing
                        if not session_record.summary:
                            caps = op_meta.get("capabilities", {})
                            summary_parts = [
                                f"Active session with {op_meta['agent_name']} using {op_meta['model']}.",
                                f"Accessible: {len(op_meta['tools'])} tools",
                                f"{len(caps.get('skills', []))} skills",
                                f"{len(caps.get('workflows', []))} workflows",
                                f"{len(caps.get('prompts', []))} prompts",
                                f"{len(caps.get('procedures', []))} procedures",
                                f"{len(caps.get('knowledge_bases', []))} knowledge bases",
                            ]
                            session_record.summary = ", ".join(summary_parts) + "."

                        # Update metadata
                        if not session_record.session_metadata:
                            session_record.session_metadata = op_meta

                        # Ensure SessionState exists
                        state_record = db_sync.exec(
                            select(SessionState).where(
                                SessionState.session_id == session_id
                            )
                        ).first()
                        if not state_record:
                            state_record = SessionState(
                                id=f"state_{session_id}",
                                session_id=session_id,
                                status="active",
                                state_variables=json.dumps({"tools": op_meta["tools"]}),
                                metrics=json.dumps({"vram": vram}),
                            )
                            db_sync.add(state_record)
                        else:
                            state_record.status = "active"
                            if not state_record.state_variables:
                                state_record.state_variables = json.dumps(
                                    {"tools": op_meta["tools"]}
                                )

                        db_sync.add(session_record)
                        db_sync.commit()
                        logger.info(
                            f"[Streaming] Hydrated session state for {session_id}"
                        )
            except Exception as sync_err:
                logger.warning(f"[Streaming] DB Hydration failed: {sync_err}")

        # Use direct graph.astream_events — the agent.astream_events() wrapper
        # breaks event emission (do not await it).
        stream_input = initial if not decision else None
        logger.info(
            "[Streaming] Calling graph.astream_events | decision=%s | input_keys=%s",
            bool(decision),
            list(stream_input.keys()) if stream_input else "None (resume)",
        )
        stream = agent.graph.astream_events(
            stream_input,
            config={
                "configurable": {"thread_id": session_id},
                "recursion_limit": _recursion_limit,
            },
            version="v2",
        )

        step = 0
        final_answer = None
        final_answer_thought = None
        # Final-selection tiers 2/3 (see _select_final_answer): last
        # assistant LLM text and recent tool outputs, tracked across
        # the whole turn regardless of the TRACE_FULL_PAYLOADS gate.
        last_assistant_text = ""
        tool_outputs: list[str] = []
        accum = ""
        tool_call_counts: dict[str, int] = {}
        consecutive_same_tool = 0
        last_tool_name = ""
        llm_call_count = (
            0  # hard kill guard: abort after too many LLM turns with no answer
        )
        # Doom loop detection: track tool call history for signature-based detection
        _doom_loop_tool_history: list[dict] = []
        _doom_loop_svc = None
        try:
            from common_lib.modules.agents.services.doom_loop_service import (
                DoomLoopService,
            )

            _doom_loop_svc = DoomLoopService()
        except Exception:
            pass

        def ts() -> str:
            return datetime.now().strftime("%H:%M:%S.%f")[:-3]

        def trace(category: str, title: str, body: str = "", meta: dict = None) -> str:
            nonlocal step
            step += 1
            logger.info("[Step %d] %s | %s", step, category.upper(), title)
            return _enc(
                {
                    "event_type": "trace",
                    "step": step,
                    "ts": ts(),
                    "category": category,
                    "title": title,
                    "body": body,
                    "metadata": _clean(meta or {}),
                }
            )

        logger.info(
            ">>> [RUNTIME %s] Stream started | session=%s <<<", VERSION_ID, session_id
        )
        yield trace(
            "transition", f"▶ Agent started ({VERSION_ID})", f'Input: "{message}"'
        )

        # INSW: turn-boundary poll — a confirmed change publishes to all
        # active streams (incl. this one); drain ours before graph events.
        poll_instructions_now()
        if _instructions_queue is not None:
            while not _instructions_queue.empty():
                yield _enc(_instructions_queue.get_nowait())

        # ── Reasoning Mode: load (or derive) the requirement plan and emit
        # brief `reasoning` SSE events while the agent works through it. ----
        reasoning_state: Optional[Dict[str, Any]] = None

        def reasoning_event(
            phase: str, text: str, plan_step_id: Optional[str] = None
        ) -> str:
            # Persist every reasoning step (incl. explain_step briefs, tool
            # act/result) into the trace payloads table so the TraceInspector
            # can show the full reasoning trail for a request.
            if TRACE_FULL_PAYLOADS:
                try:
                    trace_recorder.record_payload(
                        session_id=session_id,
                        trace_id=trace_id,
                        payload_type="reasoning_step",
                        payload_name=f"reasoning_{phase}_{step}",
                        payload_json=json.dumps(
                            {
                                "phase": phase,
                                "text": text,
                                "level": reasoning_level,
                                "plan_step_id": plan_step_id,
                            },
                            default=str,
                        ),
                        step_number=step,
                        agent_id=agent_id,
                        correlation_id=correlation_id,
                    )
                except Exception as _re_err:
                    logger.warning(
                        "[Streaming] Reasoning step payload failed: %s", _re_err
                    )
            return _enc(
                {
                    "event_type": "reasoning",
                    "phase": phase,
                    "text": text,
                    "level": reasoning_level,
                    "plan_step_id": plan_step_id,
                    "step": step,
                }
            )

        # Feature-flag gate: when `reasoning.mode` is off, no plan is loaded and
        # no reasoning events are emitted even if the client sent reasoning_mode.
        # When `reasoning.levels` is off, only the brief level is produced.
        try:
            from common_lib.modules.reasoning.features import (  # noqa: lazy
                FLAG_LEVELS as _FLAG_LEVELS,
                FLAG_MODE as _FLAG_MODE,
                get_reasoning_flags as _get_reasoning_flags,
            )

            _flags_enabled = _get_reasoning_flags().is_enabled(_FLAG_MODE)
            if not _flags_enabled:
                reasoning_level = "brief"
            elif not _get_reasoning_flags().is_enabled(_FLAG_LEVELS):
                reasoning_level = "brief"
        except Exception:
            _flags_enabled = True
        if reasoning_mode and not _flags_enabled:
            reasoning_mode = False
        if reasoning_mode:
            try:
                from common_lib.modules.reasoning import (  # noqa: lazy
                    ReasoningPlannerService,
                )

                _rsvc = ReasoningPlannerService()
                _plan = None
                if reasoning_plan_id:
                    _plan = _rsvc.get_plan(reasoning_plan_id)
                if _plan is None:
                    # No persisted plan — derive a lightweight template plan on
                    # the fly so reasoning events still have structure.
                    _plan = _rsvc.create_plan(
                        message, session_id, context={}, use_llm=False
                    )
                if _plan and not _plan.get("error"):
                    reasoning_state = {
                        "plan": _plan,
                        "step_index": 0,
                        "current_step_id": None,
                    }
                    _reqs = _plan.get("requirements", []) or []
                    yield reasoning_event(
                        "orient",
                        f"Captured {len(_reqs)} requirement(s) in the plan — "
                        "working through them step by step.",
                    )
                    # Record the reasoning context as a trace payload so the
                    # trace inspector can show the under-prompt / instructions.
                    if TRACE_FULL_PAYLOADS:
                        try:
                            trace_recorder.record_payload(
                                session_id=session_id,
                                trace_id=trace_id,
                                payload_type="reasoning_context",
                                payload_name="reasoning_plan_context",
                                payload_json=json.dumps(
                                    {
                                        "plan_id": _plan.get("id"),
                                        "summary": _plan.get("summary", ""),
                                        "level": reasoning_level,
                                        "instructions": _plan.get("instructions") or [],
                                        "requirements": (_reqs or [])[:10],
                                        "plan": (_plan.get("plan") or [])[:10],
                                    },
                                    default=str,
                                ),
                                step_number=step,
                                agent_id=agent_id,
                                correlation_id=correlation_id,
                            )
                        except Exception as _rc_err:
                            logger.warning(
                                "[Streaming] Reasoning context payload failed: %s",
                                _rc_err,
                            )
            except Exception as _reasoning_err:
                logger.warning(
                    "[Streaming] Reasoning mode init failed: %s", _reasoning_err
                )

        event_count = 0
        _stream_iter = stream.__aiter__()
        while True:
            # Q5F: manual pull so the post-finish drain can be bounded.
            # Pre-finish pulls are unbounded (identical to the former
            # ``async for``); once ``final_answer`` is set each pull gets
            # ``_POST_FINISH_DRAIN_TIMEOUT_S`` — on timeout we stop draining
            # and emit the terminal agent_complete below with the answer
            # already captured, instead of hanging the stream open.
            try:
                if final_answer is not None:
                    ev = await asyncio.wait_for(
                        _stream_iter.__anext__(),
                        timeout=_POST_FINISH_DRAIN_TIMEOUT_S,
                    )
                else:
                    ev = await _stream_iter.__anext__()
            except StopAsyncIteration:
                break
            except asyncio.TimeoutError:
                logger.warning(
                    "[Streaming] post-finish drain timeout (%.0fs) with final_answer "
                    "set; emitting agent_complete without full graph drain",
                    _POST_FINISH_DRAIN_TIMEOUT_S,
                )
                break
            # INSW: cooperative drain between graph events (never mid-call).
            if _instructions_queue is not None:
                while not _instructions_queue.empty():
                    yield _enc(_instructions_queue.get_nowait())
            kind = ev.get("event", "")
            name = ev.get("name", "")
            event_count += 1
            # Only log every 50 events for streaming chunks to avoid log spam
            if (
                event_count <= 30
                or event_count % 50 == 0
                or kind not in ("on_chat_model_stream",)
            ):
                logger.info(
                    "[Streaming] Event #%d: kind=%s name=%s", event_count, kind, name
                )

            if kind in ("on_llm_start", "on_chat_model_start"):
                llm_call_count += 1
                llm_start_times[llm_call_count] = time.time()
                logger.info("[Streaming] LLM call #%d started", llm_call_count)
                # Loop breaker: step budget is the shared LoopBreakerConfig
                # policy (max_steps, default 25; see breaker construction
                # above). Nudge cannot inject into a running LangGraph
                # stream, so only abort terminates here.
                _step_tripped = False
                if _loop_breaker is not None:
                    _sv = _loop_breaker.observe_step()
                    if _sv.action == "abort":
                        _step_tripped = True
                        yield _enc(
                            {
                                "event_type": "loop_detected",
                                "reason": _sv.reason,
                                "fingerprint": _sv.fingerprint,
                                "count": _sv.count,
                                "tool_name": _sv.tool_name,
                                "step": _sv.step,
                                "content": (
                                    "Loop breaker: agent exceeded its reasoning-turn "
                                    f"budget ({_sv.count} steps); terminating."
                                ),
                            }
                        )
                if _step_tripped or (
                    _loop_breaker is None and llm_call_count > _STREAMING_MAX_STEPS
                ):
                    yield trace(
                        "error",
                        f"🛑 Loop detected: LLM called {_STREAMING_MAX_STEPS}+ times without final answer",
                        "Terminating to prevent infinite loop.",
                    )
                    yield _enc(
                        {
                            "event_type": "agent_complete",
                            "content": "Agent terminated: exceeded maximum reasoning turns.",
                        }
                    )
                    return
                prompt_content = _prompt_preview(ev)
                yield trace(
                    "llm_payload",
                    f"📤 LLM Payload (~{len(prompt_content) // 4} tokens)",
                    prompt_content,
                )
                # Full untruncated payload (for the trace inspector's detail view)
                full_prompt = _full_prompt(ev)
                # Reasoning Mode: level-aware "what am I about to do" line.
                if reasoning_state:
                    _steps = reasoning_state["plan"].get("plan", []) or []
                    _idx = reasoning_state["step_index"] % max(len(_steps), 1)
                    _cur = _steps[_idx] if _steps else {}
                    _title = _cur.get("title", "process this step")
                    _desc = (_cur.get("description") or "")[:140]
                    _tools = _cur.get("tools") or []
                    reasoning_state["step_index"] = (_idx + 1) % max(len(_steps), 1)
                    reasoning_state["current_step_id"] = _cur.get("id")
                    yield reasoning_event(
                        "reason",
                        _reasoning_step_text(reasoning_level, _title, _desc, _tools),
                        _cur.get("id"),
                    )
                # Record LLM start trace event
                trace_recorder.record_llm_start(
                    session_id=session_id,
                    trace_id=trace_id,
                    provider=provider,
                    model=model_name,
                    llm_call_number=llm_call_count,
                    step_number=step,
                    agent_id=agent_id,
                    prompt_preview=prompt_content[:500] if prompt_content else None,
                    correlation_id=correlation_id,
                    objective_id=_objective_id,
                )
                # Record full LLM prompt payload (for the tracing UI detail view)
                if TRACE_FULL_PAYLOADS and full_prompt:
                    trace_recorder.record_payload(
                        session_id=session_id,
                        trace_id=trace_id,
                        payload_type="llm_prompt",
                        payload_name=f"llm_{llm_call_count}_prompt",
                        payload_json=json.dumps(full_prompt, default=str),
                        step_number=step,
                        agent_id=agent_id,
                        correlation_id=correlation_id,
                    )

            elif kind == "on_chat_model_stream":
                chunk = ev.get("data", {}).get("chunk")
                # Content may be a str or a list of content blocks — flatten
                # via the shared extractor (``accum += <list>`` crashed and
                # ``str(<list>)`` emitted repr noise as the thought text).
                content = _message_text(chunk)
                if content:
                    accum += content
                    yield _enc({"event_type": "thought", "content": str(content)})

            elif kind == "on_chat_model_end":
                # Capture streamed text BEFORE clearing ``accum`` — it is
                # the fallback llm_response content when the end-of-message
                # output carries its text in a shape we cannot read.
                _streamed_text = accum
                if accum:
                    yield trace("think", "💭 Model reasoning", accum.strip())
                    accum = ""
                # Extract token usage from LLM response. LangGraph
                # on_chat_model_end output is an AIMessage/ChatResult
                # object (not a dict) — the shared extractor handles
                # object, dict, usage_metadata and flat/nested metadata
                # shapes. None = provider reported no usage.
                result = ev.get("data", {}).get("output", {})
                _in_tokens, _out_tokens = _extract_token_usage(result)
                input_tokens = _in_tokens or 0
                output_tokens = _out_tokens or 0
                llm_duration = 0.0

                if llm_call_count in llm_start_times:
                    llm_duration = (
                        time.time() - llm_start_times[llm_call_count]
                    ) * 1000

                # Compute cost
                cost_usd = 0.0
                if input_tokens or output_tokens:
                    from common_lib.modules.observability.cost_tracker import (
                        compute_cost,
                    )

                    cost_usd = compute_cost(
                        provider, model_name, input_tokens, output_tokens
                    )

                # Record LLM end trace event
                trace_recorder.record_llm_end(
                    session_id=session_id,
                    trace_id=trace_id,
                    provider=provider,
                    model=model_name,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    cost_usd=cost_usd,
                    duration_ms=llm_duration,
                    llm_call_number=llm_call_count,
                    step_number=step,
                    agent_id=agent_id,
                    correlation_id=correlation_id,
                    objective_id=_objective_id,
                )
                # Last assistant text (final-selection tier 2): computed
                # unconditionally — never gated on TRACE_FULL_PAYLOADS,
                # which only controls payload recording below.
                response_content = _extract_llm_response_text(result)
                if not response_content:
                    response_content = _streamed_text
                if response_content:
                    last_assistant_text = response_content
                # Emit full LLM response payload to trace payloads table (if enabled)
                if TRACE_FULL_PAYLOADS:
                    # Capture the model's response content (assistant
                    # message). The output is an AIMessage/ChatResult
                    # object on the real provider path — the former
                    # dict-only ``messages`` read recorded "" for every
                    # call despite real output tokens. Fall back to the
                    # text streamed for this call when the final output
                    # object yields nothing readable.
                    trace_recorder.record_payload(
                        session_id=session_id,
                        trace_id=trace_id,
                        payload_type="llm_response",
                        payload_name=f"llm_{llm_call_count}_response",
                        payload_json=json.dumps(response_content, default=str),
                        step_number=step,
                        agent_id=agent_id,
                        correlation_id=correlation_id,
                    )
                # Emit token usage SSE event for frontend. When the
                # provider reported no usage, OMIT the token/cost
                # fields honestly (consumers fall back to estimates)
                # instead of emitting zeros that read as measured.
                _usage_payload: dict[str, Any] = {
                    "event_type": "token_usage",
                    "provider": provider,
                    "model": model_name,
                    "duration_ms": round(llm_duration, 2),
                    "llm_call_number": llm_call_count,
                }
                if _in_tokens is not None or _out_tokens is not None:
                    _usage_payload["input_tokens"] = input_tokens
                    _usage_payload["output_tokens"] = output_tokens
                    _usage_payload["cost_usd"] = cost_usd
                yield _enc(_usage_payload)

            elif kind == "on_tool_start":
                inp = ev.get("data", {}).get("input", "")
                if not isinstance(inp, str):
                    inp = json.dumps(inp, default=str)

                # Track timing
                tool_start_times[name] = time.time()

                # Track tool call frequency for loop detection
                tool_call_counts[name] = tool_call_counts.get(name, 0) + 1
                if name == last_tool_name:
                    consecutive_same_tool += 1
                else:
                    consecutive_same_tool = 1
                    last_tool_name = name

                # Record tool start trace event
                trace_recorder.record_tool_start(
                    session_id=session_id,
                    trace_id=trace_id,
                    tool_name=name,
                    tool_input=inp[:1000] if len(inp) > 1000 else inp,
                    step_number=step,
                    agent_id=agent_id,
                    correlation_id=correlation_id,
                    objective_id=_objective_id,
                )
                # Record full tool-call payload (input + context) for the UI
                if TRACE_FULL_PAYLOADS and inp:
                    trace_recorder.record_payload(
                        session_id=session_id,
                        trace_id=trace_id,
                        payload_type="tool_call",
                        payload_name=f"tool_{name}_input",
                        payload_json=json.dumps(
                            {"tool_name": name, "input": inp}, default=str
                        ),
                        step_number=step,
                        agent_id=agent_id,
                        tool_name=name,
                        correlation_id=correlation_id,
                    )

                # Doom loop detection via signature-based scanning
                _doom_loop_tool_history.append(
                    {"tool_name": name, "arguments": inp[:500]}
                )
                if _doom_loop_svc and len(_doom_loop_tool_history) >= 3:
                    try:
                        from common_lib.modules.data_storage.database.connection import (
                            get_session as _get_db,
                        )

                        with next(_get_db()) as _db:
                            detection = _doom_loop_svc.check_loop(
                                _db, session_id, _doom_loop_tool_history
                            )
                            if detection:
                                summary_msg = (
                                    f"Doom loop detected: {detection['pattern']} "
                                    f"(period {detection['period']}, "
                                    f"{detection['occurrences']} occurrences)"
                                )
                                yield trace(
                                    "error",
                                    f"🛑 {summary_msg}",
                                    json.dumps(
                                        {
                                            "signatures": detection["signatures"][-3:],
                                            "action": "terminate",
                                        }
                                    ),
                                )
                                yield _enc(
                                    {
                                        "event_type": "error",
                                        "content": summary_msg,
                                    }
                                )
                                return
                    except Exception as _dl_err:
                        logger.warning(
                            "[Streaming] Doom loop check failed: %s", _dl_err
                        )

                # Loop breaker: same-tool/consecutive/cycle/search signals
                # replace the former hard kill at 8+ calls of one tool
                # (max_same_tool_total default 8 preserved). Nudge emits a
                # loop_detected warning and lets the graph self-correct;
                # abort terminates with the legacy error shape retained.
                _tool_tripped = None
                if _loop_breaker is not None:
                    try:
                        _targs = (
                            json.loads(inp)
                            if isinstance(inp, str)
                            and inp.strip().startswith(("{", "["))
                            else inp
                        )
                    except Exception:
                        _targs = inp
                    _tv = _loop_breaker.observe_tool(
                        name, _targs, is_search=("search" in str(name).lower())
                    )
                    if _tv.action == "abort" or str(_tv.action) == "extractive_finish":
                        # Ladder exhausted within a running LangGraph stream:
                        # terminate like the legacy hard kill (the graph
                        # cannot be steered mid-stream; extractive summary
                        # is the CLI/tool_loop fulfilment of this rung).
                        _tool_tripped = _tv
                    elif _tv.action == "nudge" or str(_tv.action) in {
                        "compact_restrict",
                        "escalate_hitl",
                    }:
                        yield _enc(
                            {
                                "event_type": "loop_detected",
                                "reason": _tv.reason,
                                "fingerprint": _tv.fingerprint,
                                "count": _tv.count,
                                "tool_name": _tv.tool_name,
                                "step": _tv.step,
                                "content": (
                                    f"Loop breaker warning: repeated '{name}' "
                                    f"({_tv.reason} x{_tv.count}); continue with a fresh approach."
                                ),
                            }
                        )
                if _tool_tripped is not None:
                    yield trace(
                        "error",
                        f"🛑 Loop detected: '{name}' ({_tool_tripped.reason} x{_tool_tripped.count})",
                        "Terminating to prevent infinite recursion.",
                    )
                    yield _enc(
                        {
                            "event_type": "loop_detected",
                            "reason": _tool_tripped.reason,
                            "fingerprint": _tool_tripped.fingerprint,
                            "count": _tool_tripped.count,
                            "tool_name": _tool_tripped.tool_name,
                            "step": _tool_tripped.step,
                            "content": f"Agent entered a loop calling '{name}'. Terminated.",
                        }
                    )
                    yield _enc(
                        {
                            "event_type": "error",
                            "content": f"Agent entered a loop calling '{name}'. Terminated.",
                        }
                    )
                    return
                if (
                    _loop_breaker is None
                    and tool_call_counts[name] > _legacy_same_tool_limit
                ):
                    yield trace(
                        "error",
                        f"🛑 Loop detected: '{name}' called {tool_call_counts[name]} times",
                        "Terminating to prevent infinite recursion.",
                    )
                    yield _enc(
                        {
                            "event_type": "error",
                            "content": f"Agent entered a loop calling '{name}'. Terminated.",
                        }
                    )
                    return

                # ── Circuit breaker (SSOT §2.8) ────────────────────────
                # Gated by the circuit_breaker.enabled flag (OFF by default,
                # fail-closed). When ON, every tool call is checked against
                # its per-service circuit before the external call proceeds.
                # An open circuit aborts the stream, mirroring the loop
                # breaker abort pattern above.
                if is_enabled_fail_closed("circuit_breaker.enabled"):
                    cb_svc = _get_circuit_breaker_service()
                    if cb_svc is not None:
                        allow = cb_svc.allow_request(name)
                        if not allow.allowed:
                            logger.warning(
                                "[Streaming] Circuit breaker open for tool '%s': %s",
                                name,
                                allow.reason,
                            )
                            yield trace(
                                "error",
                                f"🛑 Circuit breaker open for '{name}': {allow.reason}",
                                f"Retry after {allow.retry_after}s"
                                if allow.retry_after is not None
                                else "circuit open",
                                {
                                    "tool_name": name,
                                    "breaker_state": allow.state,
                                    "retry_after": allow.retry_after,
                                },
                            )
                            yield _enc(
                                {
                                    "event_type": "error",
                                    "content": (
                                        f"🛑 Circuit breaker open for '{name}': "
                                        f"{allow.reason}"
                                    ),
                                }
                            )
                            return

                yield _enc(
                    {
                        "event_type": "tool_start",
                        "tool_name": name,
                        "content": f"🔧 Using: {name}",
                        "tool_input": inp,
                    }
                )
                yield trace(
                    "tool_execution",
                    f"🔧 Tool called: {name}",
                    inp,
                    {"tool_name": name},
                )
                # Reasoning Mode: level-aware "why this tool" line, tied to the
                # plan step currently being executed so the Step-Executor panel
                # can render step → tool → result chains.
                if reasoning_state:
                    yield reasoning_event(
                        "act",
                        _reasoning_tool_text(reasoning_level, name),
                        reasoning_state.get("current_step_id"),
                    )

            elif kind == "on_tool_end":
                out = ev.get("data", {}).get("output", "")
                if not isinstance(out, str):
                    out = json.dumps(out, default=str)
                # Final-selection tier 3 + evidence-dump detection:
                # keep only the most recent outputs (references, no copy).
                tool_outputs.append(out)
                if len(tool_outputs) > 5:
                    tool_outputs = tool_outputs[-5:]
                _tool_content, _tool_sidecars = _extract_sidecars(out)
                # Additive per-tool cost/duration (observability track): the
                # duration is measured here from tool_start; the cost is
                # forwarded ONLY when the tool's own output reported a
                # numeric cost_usd — never estimated. Absent ⇒ field omitted.
                _tool_duration_ms = (
                    (time.time() - tool_start_times[name]) * 1000
                    if name in tool_start_times
                    else None
                )
                yield _enc(
                    _with_sidecars(
                        {
                            "event_type": "tool_end",
                            "tool_name": name,
                            "content": str(_tool_content),
                            **_tool_end_cost_fields(out, _tool_duration_ms),
                        },
                        _tool_sidecars,
                    )
                )
                yield trace(
                    "tool_result", f"📥 Result: {name}", str(out), {"tool_name": name}
                )
                # ── Circuit breaker: record success (SSOT §2.8) ─────────
                if is_enabled_fail_closed("circuit_breaker.enabled"):
                    cb_svc = _get_circuit_breaker_service()
                    if cb_svc is not None:
                        try:
                            cb_svc.record_success(name)
                        except Exception as _cb_exc:  # noqa: BLE001 — never break the stream
                            logger.debug(
                                "[Streaming] circuit_breaker.record_success(%s) failed: %s",
                                name,
                                _cb_exc,
                            )
                # Archive large tool outputs (>15KB) to DB, send truncated to model
                try:
                    from common_lib.modules.agents.services.tool_artifact_service import (
                        ToolArtifactService,
                    )

                    _artifact_svc = ToolArtifactService()
                    from common_lib.modules.data_storage.database.connection import (
                        get_session as _get_db,
                    )

                    with next(_get_db()) as _db:
                        archive_result = _artifact_svc.archive_output(
                            _db, session_id=session_id, tool_name=name, output=out
                        )
                        if archive_result and archive_result.get("truncated"):
                            logger.info(
                                "[Streaming] Archived tool output: %s (%d bytes -> pointer)",
                                name,
                                len(out),
                            )
                except Exception as _arch_err:
                    logger.warning(
                        "[Streaming] Tool output archiving failed: %s", _arch_err
                    )
                # Record tool end trace event
                tool_duration = 0.0
                if name in tool_start_times:
                    tool_duration = (time.time() - tool_start_times[name]) * 1000
                trace_recorder.record_tool_end(
                    session_id=session_id,
                    trace_id=trace_id,
                    tool_name=name,
                    tool_result=str(out)[:1000] if len(str(out)) > 1000 else str(out),
                    duration_ms=tool_duration,
                    step_number=step,
                    tool_status="completed",
                    agent_id=agent_id,
                    correlation_id=correlation_id,
                    objective_id=_objective_id,
                )
                # Reasoning Mode: brief result event so the Step-Executor panel
                # can close the step → tool → result chain.
                if reasoning_state:
                    yield reasoning_event(
                        "result",
                        _reasoning_result_text(reasoning_level, name, out),
                        reasoning_state.get("current_step_id"),
                    )

            elif kind == "on_chain_start" and name in ALLOWED_NODES:
                inputs = ev.get("data", {}).get("input", {})
                inp_s = (
                    json.dumps(inputs, indent=2, default=str)[:500]
                    if isinstance(inputs, dict)
                    else str(inputs)
                )
                yield trace(
                    "transition", NODE_TITLES.get(name, f"→ {name}"), f"Input: {inp_s}"
                )
                # Record chain start trace event
                chain_start_times[name] = time.time()
                trace_recorder.record_chain_start(
                    session_id=session_id,
                    trace_id=trace_id,
                    chain_name=name,
                    step_number=step,
                    agent_id=agent_id,
                    correlation_id=correlation_id,
                    objective_id=_objective_id,
                )

            elif kind == "on_chain_end":
                out = ev.get("data", {}).get("output", {})
                # Duck-typed finish capture (see _agent_finish_output):
                # the outcome may be wrapped under "agent_outcome", be
                # the chain output itself, or carry its text under a
                # return_values key other than "output".
                outcome = out.get("agent_outcome") if isinstance(out, dict) else out
                logger.info(
                    "[Streaming] on_chain_end name=%s | outcome=%s | keys=%s",
                    name,
                    type(outcome).__name__,
                    list(out.keys()) if isinstance(out, dict) else type(out).__name__,
                )
                ans = _agent_finish_output(outcome)
                if ans:
                    # Last-write-wins guard: a later dump-shaped finish
                    # (extractive fallback / gathered evidence) never
                    # replaces a genuine final already captured.
                    if (
                        final_answer
                        and _looks_like_evidence_dump(ans, tool_outputs)
                        and not _looks_like_evidence_dump(final_answer, tool_outputs)
                    ):
                        logger.info(
                            "[Streaming] ignoring dump-shaped AgentFinish "
                            "overwrite, len=%d",
                            len(ans),
                        )
                    else:
                        final_answer = ans
                        thought = _outcome_return_values(outcome).get("thought", "")
                        if thought:
                            # Prepend thought to final answer or send separately?
                            # Better: include in the decision trace
                            final_answer_thought = thought
                        logger.info("[Streaming] final_answer SET, len=%d", len(ans))
                if name in ALLOWED_NODES:
                    out_s = (
                        json.dumps(out, indent=2, default=str)[:1000]
                        if isinstance(out, dict)
                        else str(out)
                    )

                    # Record chain end trace event
                    chain_end_duration = 0.0
                    if name in chain_start_times:
                        chain_end_duration = (
                            time.time() - chain_start_times[name]
                        ) * 1000
                    # record_chain_end has no duration param; go through
                    # record_event so the measured duration is preserved.
                    trace_recorder.record_event(
                        session_id=session_id,
                        trace_id=trace_id,
                        event_type="chain_end",
                        event_name=name,
                        duration_ms=chain_end_duration,
                        step_number=step,
                        agent_id=agent_id,
                        correlation_id=correlation_id,
                        objective_id=_objective_id,
                    )

                    # Check for HITL Interruption
                    if isinstance(out, dict) and out.get("waiting_for_approval"):
                        pending = out.get("pending_action", {})
                        logger.info(
                            "[Streaming] Interruption detected for tool: %s",
                            pending.get("tool"),
                        )
                        yield _enc(
                            {
                                "event_type": "waiting_for_approval",
                                "content": f"Tool '{pending.get('tool')}' requires your approval.",
                                "pending_action": pending,
                            }
                        )
                        yield trace(
                            "hitl",
                            "✋ Waiting for Approval",
                            f"Tool: {pending.get('tool')}",
                            {
                                "tool": pending.get("tool"),
                                "request_id": pending.get("request_id"),
                            },
                        )
                        return  # Stop streaming at the interruption point

                    yield trace("transition", f"🏁 Done: {name}", f"Output: {out_s}")

            elif kind == "on_custom_event" and name == "hook_trace":
                # Diagnostic Hook Visibility (Sec 13)
                data = ev.get("data", {})
                phase = data.get("phase", "unknown")
                hook = data.get("hook", "")
                action = data.get("action", "")

                # Format a clean diagnostic message
                msg = f"\n[Hook] {phase.replace('HookPhase.', '').capitalize()}"
                if hook:
                    msg += f": {hook}"

                if action == "status_change":
                    status = data.get("status", "unknown")
                    msg += f" ➝ {status.replace('HookStatus.', '')}"
                    if data.get("message"):
                        msg += f" ({data.get('message')})"
                elif action == "error":
                    msg += f" ❌ Error: {data.get('error')}"

                # Only yield if it's a meaningful change or start of a phase
                if action in ("phase_start", "status_change", "error"):
                    yield _enc({"event_type": "thought", "content": f"{msg}\n"})

            elif kind == "on_custom_event" and name == "tool_trace":
                # Direct tool-emitted trace events (Option 3)
                data = ev.get("data", {})
                if data:
                    yield _enc(data)

            elif kind in ("on_llm_error", "on_tool_error", "on_chain_error"):
                err = ev.get("data", {}).get("error", "Unknown error")
                yield trace("error", f"❌ Error in {name or kind}", str(err))
                logger.error("Error in %s: %s", name, err)
                # Record error trace event
                trace_recorder.record_error(
                    session_id=session_id,
                    trace_id=trace_id,
                    error=str(err),
                    step_number=step,
                    event_name=name or kind,
                    agent_id=agent_id,
                    correlation_id=correlation_id,
                    objective_id=_objective_id,
                )
                # ── Circuit breaker: record failure (SSOT §2.8) ─────────
                if (
                    kind == "on_tool_error"
                    and name
                    and is_enabled_fail_closed("circuit_breaker.enabled")
                ):
                    cb_svc = _get_circuit_breaker_service()
                    if cb_svc is not None:
                        try:
                            cb_svc.record_failure(name, reason=str(err))
                        except Exception as _cb_exc:  # noqa: BLE001 — never break the stream
                            logger.debug(
                                "[Streaming] circuit_breaker.record_failure(%s) failed: %s",
                                name,
                                _cb_exc,
                            )

        # Final selection (see _select_final_answer): AgentFinish final
        # beats last assistant text beats last tool output; a dump-shaped
        # finish never beats an existing FINAL. Computed once here so the
        # history payload and the terminal agent_complete agree.
        selected_final = _select_final_answer(
            final_answer, last_assistant_text, tool_outputs
        )

        # Record the conversation history + context sections payloads so the
        # tracing UI can show exactly what the agent saw for this request —
        # captured on BOTH success and failure paths.
        if TRACE_FULL_PAYLOADS:
            try:
                history_payload = {
                    "user_message": message,
                    "session_id": session_id,
                    "model": model_name,
                    "provider": provider,
                    "final_answer": str(selected_final or ""),
                }
                trace_recorder.record_payload(
                    session_id=session_id,
                    trace_id=trace_id,
                    payload_type="conversation_history",
                    payload_name="request_context",
                    payload_json=json.dumps(history_payload, default=str),
                    step_number=step,
                    agent_id=agent_id,
                    correlation_id=correlation_id,
                )
                context_sections = active_session.get("context_metrics", {}) or {}
                trace_recorder.record_payload(
                    session_id=session_id,
                    trace_id=trace_id,
                    payload_type="context_sections",
                    payload_name="context_metrics",
                    payload_json=json.dumps(context_sections, default=str),
                    step_number=step,
                    agent_id=agent_id,
                    correlation_id=correlation_id,
                )
            except Exception as ctx_err:
                logger.warning(
                    "[Streaming] Context payload recording failed: %s", ctx_err
                )

        # Reasoning Mode: final verify pass against the requirements checklist.
        if reasoning_state:
            _reqs = reasoning_state["plan"].get("requirements", []) or []
            yield reasoning_event(
                "verify",
                f"Final check: reviewing the {len(_reqs)} requirement(s) against the result.",
            )

        if selected_final:
            body = selected_final
            if final_answer_thought and selected_final == final_answer:
                body = f"THOUGHT: {final_answer_thought}\nFINAL: {selected_final}"
            yield trace("decision", "✅ Final Answer", body)
            _fa_content, _fa_sidecars = _extract_sidecars(str(selected_final))
            yield _enc(
                _with_sidecars(
                    {"event_type": "agent_complete", "content": _fa_content},
                    _fa_sidecars,
                )
            )
            # Record agent complete trace event
            trace_recorder.record_agent_complete(
                session_id=session_id,
                trace_id=trace_id,
                agent_id=agent_id,
                output=str(selected_final),
                correlation_id=correlation_id,
                objective_id=_objective_id,
            )
        else:
            yield trace("error", "⚠️ Agent terminated without a final answer")
            yield _enc({"event_type": "agent_complete", "content": ""})
            trace_recorder.record_error(
                session_id=session_id,
                trace_id=trace_id,
                error="Agent terminated without a final answer",
                step_number=step,
                agent_id=agent_id,
                correlation_id=correlation_id,
                objective_id=_objective_id,
            )

    except Exception as exc:
        logger.error(traceback.format_exc())
        # Recursion-limit termination after completed steps must not
        # discard an already-drafted final (014 T1: a guard-verified
        # FINAL was captured, then Pregel raised advancing past
        # aggregate_results and this handler emitted only the stream
        # error). Deliver through the same final-selection precedence
        # as normal termination; every other exception — and a
        # recursion death with nothing drafted — keeps the stream-error
        # shape unchanged.
        _recursion_delivered = ""
        if _is_recursion_limit_error(exc):
            _recursion_delivered = _select_final_answer(
                locals().get("final_answer"),
                locals().get("last_assistant_text", ""),
                locals().get("tool_outputs") or [],
            )
        if _recursion_delivered:
            logger.warning(
                "[Streaming] graph recursion limit reached after completed "
                "steps; delivering drafted final (len=%d) instead of stream error",
                len(_recursion_delivered),
            )
            _trace_fn = locals().get("trace")
            if _trace_fn is not None:
                _body = _recursion_delivered
                if locals().get(
                    "final_answer_thought"
                ) and _recursion_delivered == locals().get("final_answer"):
                    _body = (
                        f"THOUGHT: {locals().get('final_answer_thought')}\n"
                        f"FINAL: {_recursion_delivered}"
                    )
                yield _trace_fn("decision", "✅ Final Answer", _body)
            _fa_content, _fa_sidecars = _extract_sidecars(str(_recursion_delivered))
            yield _enc(
                _with_sidecars(
                    {"event_type": "agent_complete", "content": _fa_content},
                    _fa_sidecars,
                )
            )
            trace_recorder.record_agent_complete(
                session_id=session_id,
                trace_id=trace_id,
                agent_id=agent_id,
                output=str(_recursion_delivered),
                correlation_id=correlation_id,
                objective_id=_objective_id,
            )
            trace_recorder.record_error(
                session_id=session_id,
                trace_id=trace_id,
                error=f"Stream error: {exc}",
                step_number=0,
                agent_id=agent_id,
                correlation_id=correlation_id,
                objective_id=_objective_id,
            )
        else:
            yield _enc({"event_type": "error", "content": f"Stream error: {exc}"})
            trace_recorder.record_error(
                session_id=session_id,
                trace_id=trace_id,
                error=f"Stream error: {exc}",
                step_number=0,
                agent_id=agent_id,
                correlation_id=correlation_id,
                objective_id=_objective_id,
            )
    finally:
        if _instructions_queue is not None:
            unregister_instructions_subscriber(_instructions_queue)


def _normalize_trace_carrier(
    request_headers: Any = None,
    headers: Any = None,
    traceparent: str | None = None,
) -> dict[str, str]:
    """Normalise any header shape (mapping / pairs / Starlette Headers)."""
    carrier: dict[str, str] = {}
    for source in (headers, request_headers):
        if source is None:
            continue
        items: Any = None
        if hasattr(source, "items"):
            items = source.items()
        else:
            try:
                items = list(source)
            except TypeError:
                items = None
        for item in items or []:
            try:
                key, value = item
            except Exception:  # noqa: BLE001 — malformed entry ignored
                continue
            if isinstance(key, bytes):
                key = key.decode("latin-1")
            if isinstance(value, bytes):
                value = value.decode("latin-1")
            carrier[str(key).lower()] = str(value)
    if traceparent is not None:
        carrier["traceparent"] = str(traceparent)
    return carrier


async def stream_agent_generator(
    message: str,
    session_id: str,
    decision: Optional[Dict[str, Any]] = None,
    agent_id: Optional[str] = None,
    system_prompt: Optional[str] = None,
    model_path: Optional[str] = None,
    provider: Optional[str] = None,
    loop_id: Optional[str] = None,
    reasoning_mode: bool = False,
    reasoning_plan_id: Optional[str] = None,
    reasoning_level: str = "brief",
    request_headers: Any = None,
    headers: Any = None,
    traceparent: str | None = None,
    tool_ids: Optional[list[str]] = None,
    conversation_history: str | None = None,
    structured_state: Optional[Dict[str, Any]] = None,
) -> AsyncGenerator[str, None]:
    """Public SSE generator (F2): continue the caller's trace for the stream.

    Async-generator span lifetime (rule 14 §3.4 adapted): a plain
    ``with start_server_span(...): yield`` inside an async generator leaks
    the contextvar set by ``start_as_current_span`` across every yield to
    the consumer and tears down unpredictably on disconnect. Instead the
    span is created once (in the prologue, i.e. on first iteration) from
    the extracted ``traceparent``/``tracestate`` carrier, and each pull on
    the inner generator runs inside ``trace.use_span(span,
    end_on_exit=False)`` — so downstream code observes the continued
    ``trace_id`` during its step, while the consumer's context stays clean
    between yields. The span is ended in ``finally``, including on client
    disconnect (``GeneratorExit`` via ``aclose()``) and cancellation.
    A malformed ``traceparent`` starts a fresh trace (logged, keys only)
    and never fails the stream — mirroring the Backend cli router (F1).
    Tracing unavailable degrades to span-less delegation.
    """
    carrier = _normalize_trace_carrier(request_headers, headers, traceparent)
    span: Any = None
    trace_mod: Any = None
    span_trace_id: str | None = None
    try:
        from opentelemetry import trace as _trace_mod

        from common_lib.modules.integration.core.tracing import (
            InvalidTraceparentError as _InvalidTraceparentError,
        )
        from common_lib.modules.integration.core.tracing import (
            extract_traceparent as _extract_traceparent,
        )
        from common_lib.modules.integration.core.tracing import (
            get_tracer as _get_tracer,
        )

        trace_mod = _trace_mod
        parent_context: Any = None
        malformed = False
        if carrier.get("traceparent") is not None:
            try:
                parent_context = _extract_traceparent(carrier)
            except _InvalidTraceparentError:
                malformed = True
                logger.warning(
                    "[Streaming] malformed traceparent ignored; fresh trace header_keys=%s",
                    sorted(carrier),
                )
            except Exception as exc:  # noqa: BLE001 — telemetry never breaks stream
                logger.debug("[Streaming] trace_extract_skipped: %s", exc)
        tracer = _get_tracer(__name__)
        span = tracer.start_span(
            "POST /api/v1/agents/runtime/stream",
            context=parent_context,
            kind=_trace_mod.SpanKind.SERVER,
            attributes={
                "http.request.method": "POST",
                "traceparent.present": carrier.get("traceparent") is not None,
                "traceparent.malformed": malformed,
            },
        )
        try:
            ctx = span.get_span_context()
            if ctx is not None and getattr(ctx, "is_valid", False):
                span_trace_id = format(ctx.trace_id, "032x")
        except Exception:  # noqa: BLE001 — logging aid only
            span_trace_id = None
        logger.info(
            "[Streaming] stream span opened trace_id=%s traceparent_present=%s",
            span_trace_id,
            carrier.get("traceparent") is not None,
        )
    except Exception as exc:  # noqa: BLE001 — tracing must never break the stream
        logger.debug("[Streaming] stream tracing unavailable: %s", exc)
        span = None
        trace_mod = None

    inner = _stream_agent_generator_inner(
        message,
        session_id,
        decision=decision,
        agent_id=agent_id,
        system_prompt=system_prompt,
        model_path=model_path,
        provider=provider,
        loop_id=loop_id,
        reasoning_mode=reasoning_mode,
        reasoning_plan_id=reasoning_plan_id,
        reasoning_level=reasoning_level,
        trace_id_override=span_trace_id,
        tool_ids=tool_ids,
        conversation_history=conversation_history,
        structured_state=structured_state,
    )
    span_error = False
    try:
        while True:
            try:
                if span is not None and trace_mod is not None:
                    with trace_mod.use_span(span, end_on_exit=False):
                        chunk = await inner.__anext__()
                else:
                    chunk = await inner.__anext__()
            except StopAsyncIteration:
                break
            if span_trace_id and isinstance(chunk, str) and chunk.startswith("data: "):
                # Additive (G4): stamp the continued trace_id onto the SSE
                # payload so emitted events share the caller's segment.
                # Unparseable/non-dict chunks pass through byte-identical.
                try:
                    _payload = json.loads(chunk[6:].strip())
                except Exception:  # noqa: BLE001
                    _payload = None
                if isinstance(_payload, dict) and "trace_id" not in _payload:
                    _payload["trace_id"] = span_trace_id
                    chunk = f"data: {json.dumps(_payload, default=str)}\n\n"
            yield chunk
    except GeneratorExit:
        span_error = True
        try:
            span.set_attribute(
                "status", "client_disconnect"
            ) if span is not None else None
        except Exception:  # noqa: BLE001
            pass
        raise
    except BaseException as exc:  # noqa: BLE001 — record, then always re-raise
        span_error = True
        if span is not None:
            try:
                span.set_attribute("status", "error")
                span.set_attribute("error.type", type(exc).__name__)
            except Exception:  # noqa: BLE001
                pass
        raise
    finally:
        try:
            await inner.aclose()
        except Exception as exc:  # noqa: BLE001 — inner teardown must not mask
            logger.debug("[Streaming] inner generator close failed: %s", exc)
        if span is not None:
            try:
                if not span_error:
                    span.set_attribute("status", "ok")
                span.end()
            except Exception as exc:  # noqa: BLE001
                logger.debug("[Streaming] stream span end failed: %s", exc)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Reasoning Mode text builders (deterministic — no LLM on the hot path)
# ---------------------------------------------------------------------------


def _reasoning_step_text(
    level: str, title: str, description: str, tools: list = None
) -> str:
    """Level-aware brief explanation for the upcoming plan step."""
    tools = tools or []
    if level == "final":
        return (
            f"Decision: proceed with {title} — {description[:100]}"
            if description
            else f"Decision: proceed with {title}"
        )
    if level == "detailed":
        parts = [f"Next step: {title}."]
        if description:
            parts.append(f"It {description[:180]}")
        if tools:
            parts.append("May use: " + ", ".join(str(t) for t in tools[:6]) + ".")
        return " ".join(parts)
    return (
        f"Reasoning: {title} — {description}" if description else f"Reasoning: {title}"
    )


def _reasoning_tool_text(level: str, tool_name: str) -> str:
    """Level-aware brief explanation for the tool about to be called."""
    if level == "final":
        return f"Using '{tool_name}' to advance."
    if level == "detailed":
        return (
            f"Using '{tool_name}' now — it is the right tool for this step "
            "and maps to the plan's tool requirement."
        )
    return f"Using '{tool_name}' now — it is the right tool to advance this step."


def _reasoning_result_text(level: str, tool_name: str, output: str) -> str:
    """Level-aware brief summary of a tool result (Step-Executor panel)."""
    out_s = str(output or "").strip()
    if len(out_s) > 140:
        out_s = out_s[:140].rstrip() + "…"
    if level == "final":
        return f"'{tool_name}' finished — result recorded."
    if level == "detailed" and out_s:
        return f"'{tool_name}' returned: {out_s}"
    return f"'{tool_name}' completed." + (f" Result: {out_s}" if out_s else "")


def _tool_end_cost_fields(output: Any, duration_ms: float | None) -> dict[str, Any]:
    """Additive ``tool_end`` fields: measured duration + reported cost only.

    ``duration_ms`` is the stream's own wall-clock measurement (tool start →
    end), included only when a start was actually tracked. ``cost_usd`` is
    forwarded only when the tool's JSON output itself reported a numeric
    ``cost_usd`` (top-level or under ``usage``); a missing/non-numeric cost
    omits the field — a consumer must never see an estimated tool cost.
    """
    fields: dict[str, Any] = {}
    if duration_ms is not None:
        fields["duration_ms"] = round(float(duration_ms), 2)
    parsed: Any = None
    if isinstance(output, dict):
        parsed = output
    elif isinstance(output, str):
        stripped = output.strip()
        if stripped.startswith("{"):
            try:
                parsed = json.loads(stripped)
            except (ValueError, TypeError):
                parsed = None
    if isinstance(parsed, dict):
        candidates: list[Any] = [parsed.get("cost_usd")]
        usage = parsed.get("usage")
        if isinstance(usage, dict):
            candidates.append(usage.get("cost_usd"))
        for candidate in candidates:
            if isinstance(candidate, (int, float)) and not isinstance(candidate, bool):
                fields["cost_usd"] = float(candidate)
                break
    return fields


def _enc(payload: dict) -> str:
    return f"data: {json.dumps(payload, default=str)}\n\n"


# R5.2: optional blocks/citations sidecars for tool_end / final_answer /
# agent_complete. All five keys are Optional and omitted-when-empty so old
# payloads stay byte-identical. Unknown output_type -> frontend fallback
# (content passed through, no sidecars attached). Envelope/event names and
# terminal semantics are unchanged; sidecars travel via _enc payloads only.
_SIDECAR_KEYS = (
    "blocks",
    "rich_blocks",
    "citations",
    "island_fence",
    "registry_version",
)

_KNOWN_OUTPUT_TYPES = frozenset({"text", "markdown", "blocks", "rich"})


def _with_sidecars(payload: dict, sidecars: dict) -> dict:
    """Attach non-empty sidecar keys to an SSE payload (via _enc only)."""
    if not sidecars:
        return payload
    for _key in _SIDECAR_KEYS:
        _val = sidecars.get(_key)
        if _val is None:
            continue
        if isinstance(_val, (list, dict, str)) and len(_val) == 0:
            continue
        payload[_key] = _val
    return payload


def _extract_sidecars(output: Any) -> tuple:
    """Split an agent/tool output into (content_str, sidecars_dict).

    Accepts a plain string (possibly JSON-encoded) or a dict. Known shapes::

        {"content": "...", "blocks": [...], ...}
        {"text": "...", "citations": [...], ...}
        {"output_type": "text"|"markdown"|"blocks"|"rich", ...}

    Unknown ``output_type`` values fall back to plain content with no
    sidecars so the frontend renders the raw text.
    """
    sidecars: dict = {}
    if isinstance(output, dict):
        _data = output
    elif isinstance(output, str):
        _stripped = output.strip()
        if not _stripped.startswith("{"):
            return output, sidecars
        try:
            _data = json.loads(_stripped)
        except (ValueError, TypeError):
            return output, sidecars
        if not isinstance(_data, dict):
            return output, sidecars
    else:
        return output, sidecars

    _otype = _data.get("output_type")
    if _otype is not None and _otype not in _KNOWN_OUTPUT_TYPES:
        # Frontend fallback: render raw text, attach nothing.
        _fallback = _data.get("content")
        if _fallback is None:
            _fallback = _data.get("text", output if isinstance(output, str) else "")
        return (str(_fallback), sidecars)

    for _key in _SIDECAR_KEYS:
        _val = _data.get(_key)
        if _val is None:
            continue
        if isinstance(_val, (list, dict, str)) and len(_val) == 0:
            continue
        sidecars[_key] = _val

    _content = _data.get("content")
    if _content is None:
        _content = _data.get("text", _data.get("answer"))
    if _content is None:
        # No text field: keep plain-string outputs byte-identical,
        # otherwise fall back to the original rendering.
        return (output if isinstance(output, str) else str(output), sidecars)
    return (str(_content), sidecars)


def _clean(d: dict) -> dict:
    return {
        str(k): (v if isinstance(v, (str, int, float, bool, type(None))) else str(v))
        for k, v in d.items()
    }


def _prompt_messages(ev: dict) -> list:
    """Extract the ordered ``[SYSTEM]/[USER]/[AI]`` message parts from an LLM start event."""
    inputs = ev.get("data", {}).get("input", {})
    if not isinstance(inputs, dict):
        return []
    parts = []
    for msgs in inputs.get("messages", []):
        lst = msgs if isinstance(msgs, list) else [msgs]
        for m in lst:
            # List-of-blocks content flattens to text (never its repr).
            c = _message_text(m)
            if not c:
                continue
            if hasattr(m, "type"):
                role = m.type
            elif isinstance(m, dict):
                role = m.get("type", "message")
            else:
                role = "message"
            parts.append((role, str(c)))
    return parts


def _full_prompt(ev: dict) -> str:
    """Full, untruncated prompt sent to the LLM (for the trace payloads table)."""
    parts = []
    for role, content in _prompt_messages(ev):
        if role == "system":
            parts.append(f"[SYSTEM]\n{content}")
        elif role in ("human", "user"):
            parts.append(f"[USER]\n{content}")
        elif role == "ai":
            parts.append(f"[AI]\n{content}")
        else:
            parts.append(f"[{role.upper()}]\n{content}")
    return "\n\n".join(parts)


def _prompt_preview(ev: dict) -> str:
    """Extract and format the full prompt sent to LLM with colored output."""
    full_prompt = _full_prompt(ev)

    # Log with ANSI colors to console for visibility
    import sys

    est_tokens = len(full_prompt) // 4
    print(f"\n\033[96m{'=' * 70}\033[0m", file=sys.stderr)
    print(
        f"\033[96m[LLM PAYLOAD]\033[0m \033[93m(~{est_tokens} tokens)\033[0m",
        file=sys.stderr,
    )
    print(f"\033[96m{'=' * 70}\033[0m", file=sys.stderr)
    print(f"\033[93m{full_prompt}\033[0m", file=sys.stderr)
    print(f"\033[96m{'=' * 70}\033[0m\n", file=sys.stderr)

    # Return preview for SSE trace (truncate at 2000 chars for trace)
    return full_prompt[:2000] + ("..." if len(full_prompt) > 2000 else "")


# ---------------------------------------------------------------------------
# Workflow Execution Helper
# ---------------------------------------------------------------------------


async def _execute_workflow_async(
    workflow_id: str,
    parameters: dict[str, Any],
    session_id: str,
) -> dict[str, Any]:
    """
    Execute a workflow with the given parameters.

    Returns:
        dict with status, output_files, output_text, metadata, execution_time
    """
    import time
    import uuid

    start_time = time.time()

    try:
        from common_lib.core.di_container import bridge

        memory_store = bridge.memory_store
        if not memory_store:
            return {
                "status": "failed",
                "error": "Memory store not available",
                "output_files": [],
                "output_text": "",
                "metadata": {},
                "execution_time": 0,
            }

        # Get workflow definition
        wf = memory_store.get_workflow_definition(workflow_id)
        if not wf:
            return {
                "status": "failed",
                "error": f"Workflow {workflow_id} not found",
                "output_files": [],
                "output_text": "",
                "metadata": {},
                "execution_time": 0,
            }

        wf_def = wf.get("definition", {})
        engine = wf.get("engine", "standard")

        if engine == "agentic" or wf_def.get("workflow_type") == "executable_graph":
            return await _execute_agentic_workflow(
                wf_def, parameters, session_id, start_time
            )
        else:
            return await _execute_standard_workflow(
                wf_def, parameters, session_id, start_time
            )

    except Exception as e:
        import logging

        logger = logging.getLogger(__name__)
        logger.error(f"_execute_workflow_async failed: {e}")
        return {
            "status": "failed",
            "error": str(e),
            "output_files": [],
            "output_text": "",
            "metadata": {},
            "execution_time": time.time() - start_time,
        }


async def _execute_standard_workflow(
    wf_def: dict,
    parameters: dict[str, Any],
    session_id: str,
    start_time: float,
) -> dict[str, Any]:
    """Execute a standard (DAG) workflow."""
    try:
        from common_lib.modules.workflows.standard.builder import WorkflowBuilder
        from common_lib.modules.workflows.standard.executor import WorkflowExecutor

        # Build workflow from definition
        builder = WorkflowBuilder()
        builder.load_from_dict(wf_def)
        workflow = builder.build()

        # Execute
        executor = WorkflowExecutor()
        result = executor.execute(workflow, inputs=parameters)

        execution_time = time.time() - start_time

        # Extract output files from result
        output_files = []
        output_text = ""
        if hasattr(result, "outputs") and isinstance(result.outputs, dict):
            for key, value in result.outputs.items():
                if isinstance(value, str) and (
                    value.endswith(".png")
                    or value.endswith(".jpg")
                    or value.endswith(".webp")
                ):
                    output_files.append(value)
                    output_text = value
                elif isinstance(value, list):
                    for v in value:
                        if isinstance(v, str) and (
                            v.endswith(".png")
                            or v.endswith(".jpg")
                            or v.endswith(".webp")
                        ):
                            output_files.append(v)
                            if not output_text:
                                output_text = v

        return {
            "status": "success" if getattr(result, "success", True) else "failed",
            "output_files": output_files,
            "output_text": output_text,
            "metadata": {
                "workflow_id": wf_def.get("id"),
                "parameters": parameters,
                "session_id": session_id,
            },
            "execution_time": execution_time,
        }

    except Exception as e:
        import logging

        logger = logging.getLogger(__name__)
        logger.error(f"Standard workflow execution failed: {e}")
        return {
            "status": "failed",
            "error": str(e),
            "output_files": [],
            "output_text": "",
            "metadata": {"workflow_id": wf_def.get("id"), "parameters": parameters},
            "execution_time": time.time() - start_time,
        }


async def _execute_agentic_workflow(
    wf_def: dict,
    parameters: dict[str, Any],
    session_id: str,
    start_time: float,
) -> dict[str, Any]:
    """Execute an agentic (ReAct loop) workflow."""
    try:
        from common_lib.modules.workflows.agentic.declarative_builder import (
            DeclarativeAgenticBuilder,
        )
        from common_lib.modules.workflows.agentic.schemas import AgenticWorkflowSchema
        from langgraph.checkpoint.memory import MemorySaver
        from langchain_core.agents import AgentFinish

        # Load schema
        schema = AgenticWorkflowSchema(**wf_def)

        # Build graph
        builder = DeclarativeAgenticBuilder()
        builder.load(schema, service=None, tools=[])
        graph = builder.build()

        # Compile with checkpointer for session persistence
        checkpointer = MemorySaver()
        compiled = graph.compile(checkpointer=checkpointer)

        # Prepare initial state
        from common_lib.modules.workflows.agentic.state import ReActState

        initial_state: ReActState = {
            "input": parameters.get("prompt", parameters.get("input", "")),
            "session_id": session_id,
            "conversation_history": "",
            "intermediate_steps": [],
            "agent_outcome": None,
            "structured_state": parameters,
            "hints": [],
            "operational_metadata": {},
            "context_metrics": {},
            "execution_constraints": {"max_steps": 10},
            "approved_actions": [],
            "reflection_count": 0,
        }

        # Execute
        config = {"configurable": {"thread_id": session_id}}
        result = compiled.invoke(initial_state, config)

        execution_time = time.time() - start_time

        # Extract output
        output_files = []
        outcome = result.get("agent_outcome")
        output_text = ""
        if outcome and isinstance(outcome, AgentFinish):
            output_text = outcome.return_values.get("output", "")

        # Check structured_state for output files
        structured = result.get("structured_state", {})
        if "output_files" in structured:
            output_files = structured["output_files"]
        elif "output_file" in structured:
            output_files = [structured["output_file"]]

        return {
            "status": "success",
            "output_files": output_files,
            "output_text": output_text,
            "metadata": {
                "workflow_id": wf_def.get("id"),
                "parameters": parameters,
                "session_id": session_id,
                "final_state_keys": list(result.keys()),
            },
            "execution_time": execution_time,
        }

    except Exception as e:
        import logging

        logger = logging.getLogger(__name__)
        logger.error(f"Agentic workflow execution failed: {e}")
        return {
            "status": "failed",
            "error": str(e),
            "output_files": [],
            "output_text": "",
            "metadata": {"workflow_id": wf_def.get("id"), "parameters": parameters},
            "execution_time": time.time() - start_time,
        }
