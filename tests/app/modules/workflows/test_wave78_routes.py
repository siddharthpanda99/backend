"""Waves 7+8 (Backend routes): collab persistence delegation + follow
relay, authenticated comment author, POST /workflows/validate and the
strict pre-run gate.

Handler-level fakes (no app boot), mirroring test_wave2_*. Async
handlers are driven with asyncio.run.
"""

import asyncio
import json
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.modules.workflows.routes import collaboration as collab_routes
from app.modules.workflows.routes import dynamic as dynamic_routes
from app.modules.workflows.routes import index as index_routes

# ── fakes ────────────────────────────────────────────────────────────────────


class _FakeWS:
    def __init__(self, name="ws"):
        self.name = name
        self.sent = []

    async def send_text(self, text):
        self.sent.append(json.loads(text))


@pytest.fixture(autouse=True)
def _clean_collab_state():
    collab_routes._comments.clear()
    collab_routes._connections.clear()
    collab_routes._presence.clear()
    collab_routes._node_locks.clear()
    collab_routes._collab_service_singleton = None
    yield
    collab_routes._comments.clear()
    collab_routes._connections.clear()


def _create_req(**over):
    base = {
        "workflow_id": "wf-1",
        "user_id": "client-user",
        "username": "Client",
        "x": 1.0,
        "y": 2.0,
        "body": "hello",
    }
    base.update(over)
    return collab_routes.CommentCreateRequest(**base)


def _run(coro):
    return asyncio.run(coro)


# ── collaboration: legacy flag-off path unchanged ────────────────────────────


class TestCollabLegacyFlagOff:
    def test_create_list_reply_resolve_delete(self, monkeypatch):
        monkeypatch.setattr(collab_routes, "_collab_persistence_enabled", lambda: False)

        created = _run(collab_routes.create_comment(_create_req(), identity=None))
        comment = created["comment"]
        assert comment["user_id"] == "client-user"
        assert comment["replies"] == []

        listed = _run(collab_routes.get_comments("wf-1"))
        assert listed["comments"][0]["id"] == comment["id"]

        reply_req = collab_routes.CommentReplyRequest(
            user_id="client-user", username="Client", body="re"
        )
        replied = _run(
            collab_routes.reply_comment(comment["id"], reply_req, identity=None)
        )
        assert replied["reply"]["body"] == "re"

        resolved = _run(collab_routes.resolve_comment(comment["id"]))
        assert resolved == {"ok": True}

        deleted = _run(collab_routes.delete_comment(comment["id"]))
        assert deleted == {"ok": True}
        assert _run(collab_routes.get_comments("wf-1"))["comments"] == []

    def test_authenticated_author_overrides_client_user_id(self, monkeypatch):
        monkeypatch.setattr(collab_routes, "_collab_persistence_enabled", lambda: False)
        identity = SimpleNamespace(subject_id="auth-42")
        created = _run(collab_routes.create_comment(_create_req(), identity=identity))
        assert created["comment"]["user_id"] == "auth-42"


# ── collaboration: Wave 7 persisted delegation ───────────────────────────────


class TestCollabPersisted:
    def _service(self, tmp_path):
        from common_lib.modules.workflows.collaboration_service import (
            CollaborationService,
        )
        from sqlmodel import create_engine

        engine = create_engine(f"sqlite:///{tmp_path / 'collab.db'}")
        return CollaborationService(persist_to_db=True, engine=engine), engine

    def test_create_reply_resolve_delete_roundtrip(self, monkeypatch, tmp_path):
        svc, engine = self._service(tmp_path)
        monkeypatch.setattr(collab_routes, "_collab_persistence_enabled", lambda: True)
        monkeypatch.setattr(collab_routes, "_get_collab_service", lambda: svc)

        created = _run(collab_routes.create_comment(_create_req(), identity=None))
        cid = created["comment"]["id"]

        reply_req = collab_routes.CommentReplyRequest(
            user_id="client-user", username="Client", body="persisted reply"
        )
        replied = _run(collab_routes.reply_comment(cid, reply_req, identity=None))
        assert replied["reply"]["body"] == "persisted reply"

        listed = _run(collab_routes.get_comments("wf-1"))
        assert listed["comments"][0]["replies"][0]["body"] == "persisted reply"

        # Restart survival: fresh service instance, same engine.
        from common_lib.modules.workflows.collaboration_service import (
            CollaborationService,
        )

        svc2 = CollaborationService(persist_to_db=True, engine=engine)
        monkeypatch.setattr(collab_routes, "_get_collab_service", lambda: svc2)
        assert _run(collab_routes.resolve_comment(cid)) == {"ok": True}
        listed = _run(collab_routes.get_comments("wf-1"))
        assert listed["comments"][0]["resolved"] is True
        assert listed["comments"][0]["replies"][0]["body"] == "persisted reply"

        assert _run(collab_routes.delete_comment(cid)) == {"ok": True}
        assert _run(collab_routes.get_comments("wf-1"))["comments"] == []
        engine.dispose()

    def test_persisted_reply_missing_comment_404_tuple(self, monkeypatch, tmp_path):
        svc, engine = self._service(tmp_path)
        monkeypatch.setattr(collab_routes, "_collab_persistence_enabled", lambda: True)
        monkeypatch.setattr(collab_routes, "_get_collab_service", lambda: svc)
        reply_req = collab_routes.CommentReplyRequest(
            user_id="u", username="u", body="b"
        )
        result = _run(collab_routes.reply_comment("missing", reply_req, identity=None))
        assert result == ({"error": "Comment not found"}, 404)
        engine.dispose()


# ── viewport.follow relay ────────────────────────────────────────────────────


class TestViewportFollowRelay:
    def test_follow_relayed_verbatim_with_sender_id(self):
        sender, peer, other_room = _FakeWS("sender"), _FakeWS("peer"), _FakeWS("other")
        collab_routes._connections["wf-1"] = {sender, peer}
        collab_routes._connections["wf-2"] = {other_room}

        payload = _run(
            collab_routes._relay_viewport_follow(
                "wf-1",
                "user-1",
                {"type": "viewport.follow", "target_user_id": "user-2"},
                exclude=sender,
            )
        )
        assert payload == {
            "type": "viewport.follow",
            "target_user_id": "user-2",
            "user_id": "user-1",
        }
        assert peer.sent == [payload]
        assert sender.sent == []
        assert other_room.sent == []

    def test_unfollow_relayed(self):
        sender, peer = _FakeWS("sender"), _FakeWS("peer")
        collab_routes._connections["wf-1"] = {sender, peer}
        payload = _run(
            collab_routes._relay_viewport_follow(
                "wf-1", "user-9", {"type": "viewport.unfollow"}, exclude=sender
            )
        )
        assert peer.sent == [{"type": "viewport.unfollow", "user_id": "user-9"}]
        assert payload["user_id"] == "user-9"


# ── Wave 8: POST /workflows/validate ─────────────────────────────────────────


def _valid_result(**over):
    base = {
        "valid": True,
        "issues": [],
        "cycles_found": [],
        "execution_order": ["a"],
        "node_count": 1,
        "edge_count": 0,
        "summary": "VALID",
        "validation_unavailable": False,
    }
    base.update(over)
    return base


class TestValidateRoute:
    def test_validate_route_delegates_with_strict(self, monkeypatch):
        seen = {}

        def fake_validate(graph, strict=False):
            seen["graph"] = graph
            seen["strict"] = strict
            return _valid_result()

        monkeypatch.setattr(index_routes, "_validate_canvas_graph", fake_validate)
        req = index_routes.CanvasValidateRequest(
            nodes=[{"id": "a", "toolId": "src.image", "properties": {"p": 1}}],
            edges=[{"from": "a", "to": "b", "fromPort": "image"}],
            strict=True,
        )
        out = index_routes.validate_canvas(req)
        assert out["data"]["valid"] is True
        assert out["data"]["execution_order"] == ["a"]
        assert seen["strict"] is True
        assert seen["graph"]["nodes"][0]["toolId"] == "src.image"
        assert seen["graph"]["edges"][0]["fromPort"] == "image"

    def test_validate_route_returns_cycles(self, monkeypatch):
        monkeypatch.setattr(
            index_routes,
            "_validate_canvas_graph",
            lambda graph, strict=False: _valid_result(
                valid=False, cycles_found=[["a", "b", "a"]]
            ),
        )
        req = index_routes.CanvasValidateRequest(nodes=[{"id": "a", "type": "t"}])
        out = index_routes.validate_canvas(req)
        assert out["data"]["cycles_found"] == [["a", "b", "a"]]


# ── Wave 8: strict pre-run gate (index graph submit) ─────────────────────────


class _FakeRecord:
    def __init__(self):
        self.id = "job-1"
        self.status = "queued"


@pytest.fixture()
def _index_submit_patch(monkeypatch):
    submitted = []

    def fake_submit(nodes, edges, inputs):
        submitted.append((nodes, edges, inputs))
        return _FakeRecord()

    monkeypatch.setattr(index_routes, "_submit_graph_run", fake_submit)
    monkeypatch.setattr(index_routes, "_pep_enforce_or_403", lambda *a: None)
    return submitted


class TestStrictGateIndex:
    def test_gate_422_when_validate_first_and_invalid(
        self, monkeypatch, _index_submit_patch
    ):
        monkeypatch.setattr(
            index_routes, "_strict_validation_gate_enabled", lambda: True
        )
        monkeypatch.setattr(
            index_routes,
            "_validate_canvas_graph",
            lambda graph, strict=False: _valid_result(
                valid=False,
                issues=[{"severity": "error", "category": "cycle", "message": "c"}],
                cycles_found=[["a", "b", "a"]],
            ),
        )
        with pytest.raises(HTTPException) as excinfo:
            index_routes.submit_graph_run(
                nodes=[{"id": "a"}], edges=[], inputs={}, validate_first=True
            )
        assert excinfo.value.status_code == 422
        assert excinfo.value.detail["cycles_found"] == [["a", "b", "a"]]
        assert _index_submit_patch == []  # no job submitted

    def test_gate_off_means_legacy_submit(self, monkeypatch, _index_submit_patch):
        monkeypatch.setattr(
            index_routes, "_strict_validation_gate_enabled", lambda: False
        )

        def exploding_validate(graph, strict=False):
            raise AssertionError("validator must not run when gate is off")

        monkeypatch.setattr(index_routes, "_validate_canvas_graph", exploding_validate)
        out = index_routes.submit_graph_run(
            nodes=[{"id": "a"}], edges=[], inputs={}, validate_first=True
        )
        assert out == {"job_id": "job-1", "status": "queued"}
        assert len(_index_submit_patch) == 1

    def test_validate_first_absent_means_legacy_even_when_gate_on(
        self, monkeypatch, _index_submit_patch
    ):
        monkeypatch.setattr(
            index_routes, "_strict_validation_gate_enabled", lambda: True
        )

        def exploding_validate(graph, strict=False):
            raise AssertionError("validator must not run without validate_first")

        monkeypatch.setattr(index_routes, "_validate_canvas_graph", exploding_validate)
        out = index_routes.submit_graph_run(nodes=[{"id": "a"}], edges=[], inputs={})
        assert out["job_id"] == "job-1"


# ── Wave 8: strict pre-run gate (dynamic run) ────────────────────────────────


class _FakeRunner:
    def load_workflow(self, source, workflow_id=None):
        return {"id": "wf-dry"}

    def load_config(self, config):
        return {}

    def merge(self, workflow, config, overrides):
        return {"id": "wf-dry", "nodes": [{"id": "a"}], "edges": []}


class TestStrictGateDynamic:
    def _patch(self, monkeypatch, *, valid):
        submitted = []
        monkeypatch.setattr(dynamic_routes, "_get_runner", lambda: _FakeRunner())
        monkeypatch.setattr(
            dynamic_routes, "_strict_validation_gate_enabled", lambda: True
        )
        monkeypatch.setattr(
            dynamic_routes,
            "_submit_dynamic_run",
            lambda **kw: submitted.append(kw) or _FakeRecord(),
        )

        def fake_validate(graph, strict=False):
            assert strict is True
            return _valid_result(valid=valid)

        monkeypatch.setattr(
            "common_lib.modules.workflows.canvas_validation.validate_canvas_graph",
            fake_validate,
        )
        return submitted

    def test_dynamic_gate_422(self, monkeypatch):
        submitted = self._patch(monkeypatch, valid=False)
        req = dynamic_routes.DynamicRunRequest(workflow="wf-dry", validate_first=True)
        with pytest.raises(HTTPException) as excinfo:
            dynamic_routes.dynamic_run(req)
        assert excinfo.value.status_code == 422
        assert excinfo.value.detail["error"] == "validation_failed"
        assert submitted == []

    def test_dynamic_gate_passes_valid_graph(self, monkeypatch):
        submitted = self._patch(monkeypatch, valid=True)
        req = dynamic_routes.DynamicRunRequest(workflow="wf-dry", validate_first=True)
        out = dynamic_routes.dynamic_run(req)
        assert out == {"job_id": "job-1", "status": "queued"}
        assert len(submitted) == 1

    def test_dynamic_validate_first_false_skips_gate(self, monkeypatch):
        submitted = self._patch(monkeypatch, valid=False)
        req = dynamic_routes.DynamicRunRequest(workflow="wf-dry")
        out = dynamic_routes.dynamic_run(req)
        assert out["job_id"] == "job-1"
        assert len(submitted) == 1
