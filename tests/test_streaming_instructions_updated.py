"""INSW live instructions in the Backend SSE streaming generator.

A shared process watcher (common_lib cli.runtime.instruction_watch, the
same core the CLI uses) confirms a change-batch; active streams receive
an ``instructions_updated`` SSE event (consumer contract 1.7). Tests
drive the real generator with a fake LangGraph source and trigger the
poll manually — no sleeps, no background poller task.
"""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest

from app.modules.agents.runtime.core import streaming as streaming_mod


class _DummyRecorder:
    def __getattr__(self, _name):
        return lambda *a, **kw: None


def _fake_agent(events):
    async def _gen():
        for ev in events:
            yield ev

    class _Graph:
        def get_state(self, _cfg):
            raise RuntimeError("no checkpointer in test")

        def update_state(self, *_a, **_kw):
            raise RuntimeError("no checkpointer in test")

        def astream_events(self, *_a, **_kw):
            return _gen()

    return SimpleNamespace(graph=_Graph())


@pytest.fixture()
def _patched_runtime(tmp_path, monkeypatch):
    import app.modules.agents.runtime.core.agent_loader as loader

    monkeypatch.setattr(
        loader,
        "get_active_session",
        lambda: {"provider": "nvidia_nim", "model": "m", "agent_id": "a1"},
    )
    monkeypatch.setattr(loader, "get_master_agent", lambda: _fake_agent([]))
    import common_lib.modules.orchestration.agents.agent.tracing as tracing_pkg

    monkeypatch.setattr(tracing_pkg, "TraceRecorder", lambda _mem: _DummyRecorder())
    import common_lib.modules.integration.ports.observability.tracing_port as tport

    monkeypatch.setattr(tport, "get_current_correlation_id", lambda: None)
    import common_lib.modules.observability.constants as consts

    monkeypatch.setattr(consts, "TRACE_FULL_PAYLOADS", False)
    import app.core.common_lib_integration as cli_mod

    monkeypatch.setattr(cli_mod, "common_memory", object(), raising=False)

    # Shared watcher on a tmp AGENTS.md, baselined; poller task disabled
    # (tests trigger poll_instructions_now manually).
    from common_lib.modules.cli.runtime.instruction_watch import (
        InstructionWatchPolicy,
        InstructionWatcher,
    )

    (tmp_path / "AGENTS.md").write_text("backend instructions v1\n", encoding="utf-8")
    watcher = InstructionWatcher(
        ["AGENTS.md"],
        base_dir=tmp_path,
        meta_config_paths=[],
        policy=InstructionWatchPolicy(debounce_s=0),
        clock=lambda: 7.0,
    )
    watcher.set_baseline(watcher.snapshot_now())
    monkeypatch.setattr(streaming_mod, "_SHARED_INSTRUCTIONS_WATCHER", watcher)
    monkeypatch.setattr(streaming_mod, "_INSTRUCTIONS_WATCHER_FAILED", False)
    monkeypatch.setattr(streaming_mod, "ensure_instructions_poller_task", lambda: None)
    return tmp_path


def _collect() -> list[dict]:
    async def _run():
        out = []
        async for chunk in streaming_mod.stream_agent_generator(
            message="hi", session_id="s1"
        ):
            if chunk.startswith("data: "):
                try:
                    out.append(json.loads(chunk[6:].strip()))
                except Exception:
                    pass
        return out

    return asyncio.run(_run())


def test_subscriber_receives_instructions_updated_on_poll(_patched_runtime):
    async def _run():
        queue: asyncio.Queue = asyncio.Queue()
        streaming_mod.register_instructions_subscriber(queue)
        try:
            (_patched_runtime / "AGENTS.md").write_text(
                "backend instructions v2\n", encoding="utf-8"
            )
            payload = streaming_mod.poll_instructions_now()
            assert payload is not None
            delivered = queue.get_nowait()
            assert delivered["event_type"] == "instructions_updated"
        finally:
            streaming_mod.unregister_instructions_subscriber(queue)
        return delivered

    delivered = asyncio.run(_run())
    assert delivered["version"] == 2
    assert delivered["old_version"] == 1
    assert delivered["files_changed"][0]["path"] == "AGENTS.md"


def test_active_stream_yields_instructions_updated_sse(_patched_runtime):
    (_patched_runtime / "AGENTS.md").write_text(
        "backend instructions v2\n", encoding="utf-8"
    )
    events = _collect()
    matches = [e for e in events if e.get("event_type") == "instructions_updated"]
    assert len(matches) == 1
    event = matches[0]
    assert event["version"] == 2
    assert event["files_changed"][0]["path"] == "AGENTS.md"
    assert "v2" in event.get("diff", "")

    # The wire payload honours consumer contract 1.7 (wrapper trace_id
    # stamp aside, which is additive transport metadata).
    from common_lib.core.runtime.consumer_contract import validate_event

    payload = {k: v for k, v in event.items() if k not in ("event_type", "trace_id")}
    validate_event("instructions_updated", payload)


def test_no_change_no_instructions_event(_patched_runtime):
    events = _collect()
    assert not [e for e in events if e.get("event_type") == "instructions_updated"]
