"""FLOWVERIF #4 — chat `tools_allow` globs actually apply.

Covers:
- agent_loader glob matching helpers (`tool_id_matches` / `expand_tool_id_globs`):
  `etrm.*` includes `etrm.trade.capture`, excludes `workflows.run`;
  concrete entries keep exact behaviour; mixed lists.
- `load_agent` central filter (non-dev mode): a glob tool_ids entry selects
  matching registry + builtin tools and excludes non-matching ones.
- chat-settings session assembly (`apply_settings_to_request`): globs from
  `metadata.usecase_launch.toolsAllow` merge into effective `tool_ids`;
  glob strings pass ChatSettings schema validation (no catalog check).
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from common_lib.modules.agents.chat_settings.schemas import (
    ChatSettings,
    ChatSettingsUpdate,
)
from common_lib.modules.agents.chat_settings.service import (
    apply_settings_to_request,
    launch_tools_allow_from_metadata,
    merge_launch_tool_ids,
)
from common_lib.modules.orchestration.agent_loader import (
    expand_tool_id_globs,
    is_tool_id_glob,
    tool_id_matches,
)


# ── Helper unit tests ───────────────────────────────────────────────────────


class TestGlobHelpers:
    def test_star_glob_matches_prefixed_id(self):
        assert tool_id_matches("etrm.trade.capture", ["etrm.*"]) is True

    def test_star_glob_excludes_other_namespace(self):
        assert tool_id_matches("workflows.run", ["etrm.*"]) is False

    def test_concrete_entry_exact_only(self):
        assert tool_id_matches("etrm.trade.capture", ["etrm.trade.capture"]) is True
        assert tool_id_matches("etrm.trade.capture", ["etrm.trade"]) is False
        assert tool_id_matches("etrm.trade", ["etrm.trade.capture"]) is False

    def test_mixed_list(self):
        ids = ["workflows.run", "etrm.*"]
        assert tool_id_matches("workflows.run", ids) is True
        assert tool_id_matches("etrm.trade.capture", ids) is True
        assert tool_id_matches("lca.run_monte_carlo", ids) is False

    def test_question_and_bracket_globs(self):
        assert tool_id_matches("etrm.trade.capture", ["etrm.trade.captur?"]) is True
        assert tool_id_matches("etrm.a", ["etrm.[ab]"]) is True
        assert tool_id_matches("etrm.c", ["etrm.[ab]"]) is False

    def test_is_tool_id_glob(self):
        assert is_tool_id_glob("etrm.*") is True
        assert is_tool_id_glob("etrm.trade.captur?") is True
        assert is_tool_id_glob("etrm.[ab]") is True
        assert is_tool_id_glob("etrm.trade.capture") is False
        assert is_tool_id_glob(None) is False
        assert is_tool_id_glob(42) is False

    def test_empty_allow_list_matches_nothing(self):
        # Callers keep legacy `not tool_ids` = unfiltered semantics.
        assert tool_id_matches("etrm.trade.capture", []) is False
        assert tool_id_matches("etrm.trade.capture", None) is False
        assert expand_tool_id_globs([], ["etrm.trade.capture"]) == []

    def test_expand_preserves_candidate_order(self):
        candidates = ["workflows.run", "etrm.trade.capture", "etrm.risk.run", "lca.x"]
        assert expand_tool_id_globs(["etrm.*"], candidates) == [
            "etrm.trade.capture",
            "etrm.risk.run",
        ]
        assert expand_tool_id_globs(["workflows.run", "etrm.*"], candidates) == [
            "workflows.run",
            "etrm.trade.capture",
            "etrm.risk.run",
        ]
        assert expand_tool_id_globs(["etrm.trade.capture"], candidates) == [
            "etrm.trade.capture"
        ]


# ── Session assembly: launch globs merge into effective tool_ids ────────────


class TestLaunchMerge:
    def test_metadata_camel_and_snake_keys(self):
        meta = {"usecase_launch": {"toolsAllow": ["etrm.*"]}}
        assert launch_tools_allow_from_metadata(meta) == ["etrm.*"]
        meta2 = {"usecase_launch": {"tools_allow": ["lca.*", " etrm.* "]}}
        assert launch_tools_allow_from_metadata(meta2) == ["lca.*", "etrm.*"]

    def test_metadata_garbage_yields_empty(self):
        assert launch_tools_allow_from_metadata(None) == []
        assert launch_tools_allow_from_metadata("nope") == []
        assert launch_tools_allow_from_metadata({"usecase_launch": "x"}) == []
        assert (
            launch_tools_allow_from_metadata(
                {"usecase_launch": {"toolsAllow": "etrm.*"}}
            )
            == []
        )
        assert (
            launch_tools_allow_from_metadata(
                {"usecase_launch": {"toolsAllow": [1, None, ""]}}
            )
            == []
        )

    def test_merge_dedups_and_preserves_order(self):
        meta = {"usecase_launch": {"toolsAllow": ["etrm.*", "workflows.run"]}}
        assert merge_launch_tool_ids(["workflows.run", "etrm.*"], meta) == [
            "workflows.run",
            "etrm.*",
        ]

    def test_apply_merges_launch_globs_into_tool_ids(self):
        settings = {
            "tool_ids": ["workflows.run"],
            "metadata": {"usecase_launch": {"toolsAllow": ["etrm.*"]}},
        }
        merged = apply_settings_to_request(settings, {})
        assert merged["tool_ids"] == ["workflows.run", "etrm.*"]

    def test_apply_without_launch_metadata_unchanged(self):
        merged = apply_settings_to_request({"tool_ids": ["a"]}, {})
        assert merged["tool_ids"] == ["a"]

    def test_apply_launch_merge_is_idempotent_and_pure(self):
        settings = {
            "tool_ids": ["a"],
            "metadata": {"usecase_launch": {"toolsAllow": ["etrm.*"]}},
        }
        once = apply_settings_to_request(settings, {})
        twice = apply_settings_to_request(once, {})
        assert once["tool_ids"] == twice["tool_ids"] == ["a", "etrm.*"]
        assert settings["tool_ids"] == ["a"]  # input untouched

    def test_glob_strings_pass_chat_settings_validation(self):
        # tool_ids is a plain list[str] with no catalog check: globs that
        # match no concrete id yet must be storable as-is.
        obj = ChatSettings(tool_ids=["etrm.*", "workflows.run"])
        assert obj.model_dump()["tool_ids"] == ["etrm.*", "workflows.run"]
        upd = ChatSettingsUpdate(tool_ids=["etrm.*"])
        assert upd.model_dump(exclude_unset=True)["tool_ids"] == ["etrm.*"]


# ── load_agent central filter (mocked runtime, non-dev mode) ────────────────


def _mock_tool(name: str) -> MagicMock:
    t = MagicMock(spec=["name", "description", "args", "invoke"])
    t.name = name
    t.description = f"Mock tool: {name}"
    t.args = {}
    return t


_FAKE_BUILTIN_REGISTRY = [
    {
        "id": "get_current_weather",
        "name": "Weather",
        "description": "w",
        "category": "test",
    },
    {"id": "calculate_math", "name": "Math", "description": "m", "category": "test"},
    {
        "id": "query_capability_inventory",
        "name": "Inventory",
        "description": "i",
        "category": "test",
    },
    {"id": "remember_info", "name": "Remember", "description": "r", "category": "test"},
]

_REGISTRY_SCHEMAS = [
    {"id": "etrm.trade.capture"},
    {"id": "etrm.risk.run"},
    {"id": "workflows.run"},
    {"id": "lca.run_monte_carlo"},
]


@pytest.fixture
def loader_patches():
    import common_lib.modules.orchestration.agent_loader as al

    al._engine_manager = None
    al._master_agent = None
    al._active_session = {}

    builtin_tools = [
        _mock_tool("get_current_weather"),
        _mock_tool("calculate_math"),
        _mock_tool("query_capability_inventory"),
        _mock_tool("remember_info"),
    ]
    mock_em = MagicMock()
    mock_em.registry_svc.list_tools.return_value = list(_REGISTRY_SCHEMAS)
    mock_em.main_llm = MagicMock()

    graph = MagicMock()
    graph.compile.return_value = graph
    workflow = MagicMock()
    workflow.compile.return_value = graph

    def _react_mock(**kwargs):
        m = MagicMock()
        m.tools = kwargs.get("tools", [])
        m.graph = graph
        return m

    def _schema_to_tool(schema):
        return _mock_tool(schema["id"].replace(".", "__"))

    behaviour_cls = MagicMock()
    behaviour_cls.return_value.get_modes_enabled.return_value = {
        "dev_mode": False,
        "search_only": False,
    }

    with (
        patch.object(al, "_engine_manager", mock_em),
        patch.object(al, "build_builtin_tools", return_value=builtin_tools),
        patch.object(al, "build_knowledge_tools", return_value=[]),
        patch.object(al, "build_kb_agent_tools", return_value=[]),
        patch.object(al, "build_explainer_tools", return_value=[]),
        patch.object(al, "build_autoresearch_tools", return_value=[]),
        patch.object(al, "build_response_modifier_tools", return_value=[]),
        patch.object(
            al, "BUILTIN_TOOL_REGISTRY", [dict(e) for e in _FAKE_BUILTIN_REGISTRY]
        ),
        patch.object(al, "_can_convert_to_langchain", return_value="ok"),
        patch.object(al, "_schema_to_langchain", side_effect=_schema_to_tool),
        patch.object(al, "MasterAgent"),
        patch.object(al, "ReactMasterAgent", side_effect=_react_mock),
        patch.object(
            al, "_agent_graph_builder", return_value=lambda svc, tools: workflow
        ),
        patch(
            "common_lib.modules.integration.ports.ai_models.agentic_runtime_port.get_langchain_adapter",
            return_value=lambda provider=None: MagicMock(),
        ),
        patch(
            "common_lib.modules.orchestration.behaviour.service.BehaviourModifierService",
            behaviour_cls,
        ),
        patch(
            "common_lib.modules.orchestration.registry_service.PlatformRegistryService"
        ) as mock_reg_cls,
    ):
        mock_reg_cls.return_value.list_entities.return_value = []
        mock_reg_cls.return_value.get_agent_discovery_prompt.return_value = ""
        yield al
    al._engine_manager = None
    al._master_agent = None
    al._active_session = {}


def _loaded_tool_ids(agent) -> set[str]:
    return {t.name.replace("__", ".") for t in agent.tools if hasattr(t, "name")}


class TestLoadAgentGlobFilter:
    def test_glob_selects_matching_registry_tools_only(self, loader_patches):
        from common_lib.modules.orchestration.agent_loader import load_agent

        agent = load_agent(
            model_path="fake-model",
            provider="test",
            preload=False,
            tool_ids=["etrm.*"],
        )
        ids = _loaded_tool_ids(agent)
        assert "etrm.trade.capture" in ids
        assert "etrm.risk.run" in ids
        assert "workflows.run" not in ids
        assert "lca.run_monte_carlo" not in ids

    def test_concrete_entry_unchanged_exact_behaviour(self, loader_patches):
        from common_lib.modules.orchestration.agent_loader import load_agent

        agent = load_agent(
            model_path="fake-model",
            provider="test",
            preload=False,
            tool_ids=["etrm.trade.capture"],
        )
        ids = _loaded_tool_ids(agent)
        assert "etrm.trade.capture" in ids
        assert "etrm.risk.run" not in ids

    def test_mixed_glob_and_concrete_and_builtin_glob(self, loader_patches):
        from common_lib.modules.orchestration.agent_loader import load_agent

        agent = load_agent(
            model_path="fake-model",
            provider="test",
            preload=False,
            tool_ids=["etrm.risk.*", "workflows.run", "get_current_*"],
        )
        ids = _loaded_tool_ids(agent)
        assert "etrm.risk.run" in ids
        assert "etrm.trade.capture" not in ids
        assert "workflows.run" in ids
        assert "get_current_weather" in ids
        assert "calculate_math" not in ids

    def test_no_tool_ids_includes_all_filterable(self, loader_patches):
        from common_lib.modules.orchestration.agent_loader import load_agent

        agent = load_agent(model_path="fake-model", provider="test", preload=False)
        ids = _loaded_tool_ids(agent)
        assert {"etrm.trade.capture", "workflows.run", "calculate_math"} <= ids
