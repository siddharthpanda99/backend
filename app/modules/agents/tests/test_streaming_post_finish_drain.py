"""Q5F post-finish drain bound for ``_stream_agent_generator_inner``.

Q4 browser wedge: the backend captured ``final_answer="42"`` but the
post-finish graph drain (finalize/checkpoint) stalled, so the terminal
``agent_complete`` was never emitted and the SSE stream hung open.
Contract: once AgentFinish is captured, each further drain pull is
bounded by ``_POST_FINISH_DRAIN_TIMEOUT_S``; on timeout the generator
stops draining and emits ``agent_complete`` with the captured answer.

Fakes: agent_loader accessors + TraceRecorder patched; the graph yields
one AgentFinish chain_end then hangs forever (the Q4 shape). No
provider, no DB.
"""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest
from langchain_core.agents import AgentFinish

from app.modules.agents.runtime.core import streaming as streaming_mod


class _FakeRecorder:
    def __init__(self, *_a, **_kw) -> None:
        pass

    def __getattr__(self, _name):
        return lambda *a, **kw: None


class _FakeGraph:
    def get_state(self, _config):  # fresh-thread path (no checkpointer)
        raise ValueError("no checkpointer")

    def update_state(self, *_a, **_kw):
        raise ValueError("no checkpointer")

    def astream_events(self, _input, config=None, version=None):
        async def _gen():
            yield {
                "event": "on_chain_end",
                "name": "agent_thinking",
                "data": {
                    "output": {
                        "agent_outcome": AgentFinish(
                            return_values={"output": "42"},
                            log="FINAL: 42",
                        )
                    }
                },
            }
            await asyncio.sleep(3600)  # stalled finalize/checkpoint (Q4 shape)
            yield {
                "event": "on_chain_end",
                "name": "finalize_turn",
                "data": {"output": {}},
            }

        return _gen()


@pytest.fixture()
def _patched(monkeypatch):
    import app.modules.agents.runtime.core.agent_loader as loader
    import common_lib.modules.orchestration.agents.agent.tracing as tracing_mod

    fake_agent = SimpleNamespace(graph=_FakeGraph())
    monkeypatch.setattr(loader, "get_master_agent", lambda: fake_agent)
    monkeypatch.setattr(
        loader,
        "get_active_session",
        lambda: {
            "provider": "fake",
            "model": "fake-model",
            "agent_id": "tester",
            "agent": "Tester",
            "tools": [],
        },
    )
    monkeypatch.setattr(tracing_mod, "TraceRecorder", _FakeRecorder)
    monkeypatch.setattr(streaming_mod, "_POST_FINISH_DRAIN_TIMEOUT_S", 0.5)


def _event_types(chunks: list[str]) -> list[str]:
    types = []
    for chunk in chunks:
        payload = json.loads(chunk[len("data: ") :].strip())
        types.append(payload.get("event_type", ""))
    return types


def test_stalled_post_finish_drain_still_emits_agent_complete(_patched):
    async def _collect() -> list[str]:
        chunks: list[str] = []

        async def _run() -> None:
            async for chunk in streaming_mod._stream_agent_generator_inner(
                "What is 17+25?", "sess-drain-test"
            ):
                chunks.append(chunk)

        await asyncio.wait_for(_run(), timeout=20)
        return chunks

    chunks = asyncio.run(_collect())
    types = _event_types(chunks)
    assert types[-1] == "agent_complete"
    payloads = [json.loads(c[len("data: ") :]) for c in chunks]
    complete = payloads[types.index("agent_complete")]
    assert complete["content"] == "42"
