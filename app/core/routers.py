"""Declarative router registry — P2-1.

All FastAPI routers are defined here as a structured list.
``register_routers(app, api_prefix, global_deps)`` is called once from
``create_app()`` in ``main.py``.

Adding a new module is a one-line change in ROUTER_DEFINITIONS.
Removing or reordering is equally safe — no hidden coupling to main.py body.

Router entry format:
    {
        "router": <APIRouter>,
        "prefix": "<path suffix appended to api_prefix>",
        "tags": ["<OpenAPI tag>"],
        "auth": True | False,   # True  = include global_deps (default)
                                 # False = no auth (e.g. auth endpoints handle their own)
        "module": "<top-level module name>",        # OPTIONAL, additive
        "feature_flag": "<explicit flag path>",     # OPTIONAL, additive
    }

Load-time feature-flag pruning
-------------------------------
``module`` and ``feature_flag`` are optional and purely additive — every existing entry
is valid without them. When present, a router whose module is *explicitly disabled*
(``set_module_enabled("memory", False)``, or ``memory = false`` in
``memory_config.ini``) is not mounted: it serves no requests and does not appear in the
OpenAPI schema. ``feature_flag`` overrides the derived flag path when a router's module
name does not match its flag namespace — e.g. the ``knowledge_hub`` routers map onto the
``knowledge_engine.*`` flag namespace, so they set ``feature_flag`` explicitly.

Entries that declare neither key are always mounted (fail-open): most of the 219 entries
do not, so pruning is opt-in per router and adding the key is the only way to make a
router prunable.

Pruning is driven by the same helpers as node discovery —
``common_lib.modules.common.module_pruning`` — and is fail-open in both directions: an
entry with no ``module``/``feature_flag`` is always mounted, and a module that merely
ships default-False (e.g. ``platform_controls``) is not pruned. If pruning itself raises,
the full unfiltered list is mounted.

Load profiles (``PLATFORM_PROFILE``)
------------------------------------
With a non-``none`` profile active (see
``common_lib.modules.common.profiles``; set once from ``create_app``), a tagged
entry whose ``module`` the profile does not allow is **not mounted and not
deferred** — even when its ``feature_flag`` is absent or enabled. The profile
check supersedes the fail-open rule for tagged entries; untagged entries stay
fail-open (after bulk-tagging those are only the five deliberately always-on
routers in ``module_registry.ALWAYS_ON_MODULES``, plus nothing else). Pruned
entries remain in the remembered unpruned registry, so a later flag toggle can
reconcile them only when the profile also allows them. Under the default
``none`` profile nothing here changes behaviour.

Pruning runs **before** any lazy loader is called: ``prune_router_definitions``
only inspects entry dicts, and ``mount_router_entry`` invokes a factory only
for entries that survived pruning — a pruned heavy module is never imported.

See ``docs/duplication-audit/MODULE-PRUNING.md``.
"""

from __future__ import annotations

import logging
from typing import Any, List

from fastapi import FastAPI

from app.core.router_hot_mount import (
    mount_router_entry,
    remember_definitions,
    remember_mount_context,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Lazy loader helpers for heavyweight / late-registered routers
# ---------------------------------------------------------------------------


def _agent_evals_router():
    """Thin `agent_evals` router; flag `agent_evals.enabled` OFF; no schema."""
    from app.modules.agent_evals.routes import router

    return router


def _failure_intelligence_router():
    """Lazy-load Failure Intelligence router; flag failure_intelligence.enabled OFF by default."""
    from app.modules.failure_intelligence.routes import router

    return router


def _dynamic_workflow_router():
    from app.modules.workflows.routes.dynamic import router

    return router


def _layouts_router():
    from app.routes.layouts import router

    return router


def _cognitive_runtime_router():
    from app.modules.cognitive_runtime.routes import router

    return router


def _flag_change_listener_router():
    from app.core.flag_change_listener import router

    return router


def _data_configs_router():
    from app.modules.workflows.routes.data_configs import router

    return router


def _character_studio_router():
    from app.modules.character_studio.routes import router

    return router


def _effects_router():
    from app.modules.effects.routes import router

    return router


def _cli_router():
    """Thin CLI HTTP bridge (`POST /api/v1/cli/invoke`); flag `cli.http.invoke` OFF in handler."""
    from app.modules.cli.routes import router

    return router


def _event_ingestion_router():
    from app.modules.event_ingestion.routes import router

    return router


def _subscriptions_router():
    from app.modules.subscriptions.routes import router

    return router


def _knowledge_router():
    from app.modules.knowledge.routes import router

    return router


def _alerts_router():
    from app.modules.knowledge_engine.alerts.routes import router

    return router


def _context_acquisition_router():
    from app.modules.knowledge_engine.acquisition.routes import router

    return router


def _compiler_router():
    from app.modules.knowledge_engine.compiler.routes import router

    return router


def _communities_router():
    from app.modules.knowledge_engine.routes.communities import router

    return router


def _knowledge_engine_router():
    from app.modules.knowledge_engine.routes import router

    return router


def _world_model_router():
    from app.modules.knowledge.routes.world_model import router

    return router


def _ontology_router():
    from app.modules.knowledge.routes.ontology import router

    return router


def _governance_router():
    from app.modules.governance.routes import router

    return router


def _obs_admin_router():
    from app.modules.observability.routes import router

    return router


def _docs_router():
    from app.modules.docs.routes import router

    return router


def _authz_router():
    from app.modules.authorization.routes.authz_router import (
        router as authz_full_router,
    )

    return authz_full_router


def _rbac_router():
    from app.modules.rbac.routes.router import router

    return router


def _sota_router():
    from app.modules.sota.routes import router

    return router


def _rip_router():
    from app.modules.rip.routes import router

    return router


def _nlp2sql_router():
    from app.modules.nlp2sql.routes import router

    return router


def _team_router():
    from app.modules.team.routes import router

    return router


def _reporting_router():
    from app.modules.reporting.routes import router

    return router


def _orchestration_router():
    from app.modules.orchestration import router

    return router


def _patterns_router():
    from app.modules.orchestration.patterns_routes import router

    return router


def _drift_router():
    from app.modules.orchestration.drift_routes import router

    return router


def _plugins_router():
    from app.modules.orchestration.plugins_routes import router

    return router


def _search_settings_router():
    from app.modules.orchestration.search_settings_routes import router

    return router


def _kpe_router():
    from app.modules.kpe.routes import router

    return router


def _kimchi_router():
    from app.modules.kimchi import router

    return router


def _ferment_router():
    from app.modules.ferment.routes.router import router

    return router


def _reasoning_router():
    from app.modules.reasoning.routes import router

    return router


def _risk_based_verification_router():
    """Lazy-load Risk Based Verification router.

    Mounted at /api/v1/verification. All business logic lives in
    common_lib.modules.risk_based_verification. Feature-flag gated by
    risk_based_verification.enabled (OFF by default, fail-closed).
    """
    from app.modules.risk_based_verification.routes import router

    return router


def _agentic_pipelines_router():
    from app.modules.agentic_pipelines.routes import router

    return router


def _agentic_os_router():
    from app.modules.agentic_os.routes import router

    return router


def _agentic_chat_router():
    from app.modules.agentic_chat.routes import router

    return router


def _document_creator_router():
    from app.modules.document_creator.routes.router import router

    return router


def _knowledge_hub_entries(api_prefix: str) -> list:
    """Build router entries for the knowledge_hub multi-router package."""
    from app.modules.knowledge_hub import (
        sources_router,
        pipelines_router,
        packets_router,
        projects_router as kh_projects_router,
        streaming_router,
        collections_router,
        scrapers_router,
    )

    # NOTE: `module` below is the load-time pruning key. These routers live in the
    # `knowledge_hub` module but the *flag namespace* is `knowledge_engine.*`, so the
    # explicit `feature_flag` is what does the work — `module` alone would never match
    # a registered flag. Submodules of knowledge_engine that merely ship default-False
    # (alerts, audit_ledger, extraction, ontology, ...) are NOT pruned: see
    # module_pruning._is_explicitly_disabled. Only an admin action turns these off.
    return [
        {
            "router": sources_router,
            "prefix": "",
            "tags": ["Knowledge Hub — Sources"],
            "auth": True,
            "module": "knowledge_engine",
            "feature_flag": "knowledge_engine",
        },
        {
            "router": pipelines_router,
            "prefix": "",
            "tags": ["Knowledge Hub — Ingestion"],
            "auth": True,
            "module": "knowledge_engine",
            "feature_flag": "knowledge_engine",
        },
        {
            "router": packets_router,
            "prefix": "",
            "tags": ["Knowledge Hub — Packets"],
            "auth": True,
            "module": "knowledge_engine",
            "feature_flag": "knowledge_engine",
        },
        {
            "router": kh_projects_router,
            "prefix": "",
            "tags": ["Knowledge Hub — Projects"],
            "auth": True,
            "module": "knowledge_engine",
            "feature_flag": "knowledge_engine",
        },
        {
            "router": streaming_router,
            "prefix": "",
            "tags": ["Knowledge Hub — Streaming"],
            "auth": True,
            "module": "knowledge_engine",
            "feature_flag": "knowledge_engine",
        },
        {
            "router": collections_router,
            "prefix": "",
            "tags": ["Knowledge Hub — Collections"],
            "auth": True,
            "module": "knowledge_engine",
            "feature_flag": "knowledge_engine",
        },
        # Scrapers (ScraperConfig CRUD + run/pause/resume/preview) were declared
        # but absent from both this list and the knowledge_hub package __init__,
        # so all 9 handlers 404'd. ScraperService implements every method the
        # handlers call. The router bakes in its own "/knowledge-hub" prefix, so
        # the entry prefix stays "". See docs/duplication-audit/DEAD-ROUTES.md.
        {
            "router": scrapers_router,
            "prefix": "",
            "tags": ["Knowledge Hub — Scrapers"],
            "auth": True,
            "module": "knowledge_engine",
            "feature_flag": "knowledge_engine",
        },
    ]


def router_prune_candidates(entry: dict) -> List[str]:
    """Flag candidates for a router entry, most specific first.

    An explicit ``feature_flag`` is used alone; otherwise the candidates are
    ``["<module>"]`` plus its dotted ancestors. Returns ``[]`` when the entry declares
    no module, which means "never prune" (fail-open) — the vast majority of entries
    are in that state today and continue to be mounted unconditionally.
    """
    explicit = entry.get("feature_flag")
    if isinstance(explicit, str) and explicit.strip():
        return [explicit.strip()]

    module = entry.get("module")
    if not isinstance(module, str) or not module.strip():
        return []
    module = module.strip()
    parts = [p for p in module.split(".") if p]
    if not parts:
        return []
    return [".".join(parts[:i]) for i in range(len(parts), 0, -1)]


def is_router_enabled(entry: dict) -> bool:
    """Should this router be mounted? Fail-open on every ambiguity.

    The load-profile check comes first and uses the entry's ``module`` key —
    never its ``feature_flag`` (a SCREAMING_SNAKE_CASE flag such as
    ``CHARACTER_IDENTITY_ENABLED`` is not a module name; the character-studio
    entry is tagged ``module="workflows"`` and must follow the profile's
    ``workflows`` membership). Untagged entries fail open under every profile.
    """
    try:
        entry_module = entry.get("module")
        if isinstance(entry_module, str) and entry_module.strip():
            from common_lib.modules.common.module_pruning import profile_allows

            if not profile_allows(entry_module):
                return False
        from common_lib.modules.common.module_pruning import resolve_flag_path

        return resolve_flag_path(router_prune_candidates(entry)) is None
    except Exception:
        logger.warning(
            "Router pruning check failed for %s — mounting it anyway (fail-open)",
            entry.get("tags"),
            exc_info=True,
        )
        return True


def prune_router_definitions(entries: List[dict]) -> List[dict]:
    """Drop routers whose module is explicitly disabled by a feature flag.

    A pruned router is never passed to ``app.include_router``, so it serves no
    requests and contributes no paths to the OpenAPI schema.
    """
    kept = [e for e in entries if is_router_enabled(e)]
    dropped = len(entries) - len(kept)
    if dropped:
        logger.info(
            "Feature-flag pruning: not mounting %d of %d routers (disabled modules)",
            dropped,
            len(entries),
        )
    return kept


# ── Agent Factory (lazy routers) ─────────────────────────────
def _agent_factory_missions_router():
    from app.modules.agent_factory.missions.routes import router

    return router


def _agent_factory_agents_router():
    from app.modules.agent_factory.agents.routes import router

    return router


def _agent_factory_work_items_router():
    from app.modules.agent_factory.work_items.routes import router

    return router


def _agent_factory_formulas_router():
    from app.modules.agent_factory.formulas.routes import router

    return router


def _agent_factory_convoys_router():
    from app.modules.agent_factory.convoys.routes import router

    return router


def _agent_factory_dispatch_router():
    from app.modules.agent_factory.dispatch.routes import router

    return router


def _agent_factory_communication_router():
    from app.modules.agent_factory.communication.routes import router

    return router


def _agent_factory_supervision_router():
    from app.modules.agent_factory.supervision.routes import router

    return router


def _agent_factory_refinery_router():
    from app.modules.agent_factory.refinery.routes import router

    return router


def _agent_factory_packs_router():
    from app.modules.agent_factory.packs.routes import router

    return router


def _agent_factory_reconciliation_router():
    from app.modules.agent_factory.reconciliation.routes import router

    return router


def _agent_factory_health_router():
    from app.modules.agent_factory.health.routes import router

    return router


def _agent_factory_events_router():
    from app.modules.agent_factory.events.routes import router

    return router


def _agent_factory_observability_router():
    from app.modules.agent_factory.observability.routes import router

    return router


def _agent_factory_commands_router():
    from app.modules.agent_factory.commands.routes import router

    return router


def _agent_factory_resources_router():
    from app.modules.agent_factory.resources.routes import router

    return router


def _agent_factory_rigs_router():
    from app.modules.agent_factory.rigs.routes import router

    return router


def _agent_factory_teams_router():
    from app.modules.agent_factory.teams.routes import router

    return router


def _agent_factory_orchestration_router():
    from app.modules.agent_factory.orchestration.routes import router

    return router


def _agent_factory_swarm_router():
    from app.modules.agent_factory.swarm.routes import router

    return router


def _agent_factory_context_router():
    from app.modules.agent_factory.context.routes import router

    return router


def _agent_factory_trust_router():
    from app.modules.agent_factory.trust.routes import router

    return router


def _agent_factory_memory_router():
    from app.modules.agent_factory.memory.routes import router

    return router


def _agent_factory_timeline_router():
    from app.modules.agent_factory.timeline.routes import router

    return router


def _agent_factory_artifacts_router():
    from app.modules.agent_factory.artifacts.routes import router

    return router


def _agent_factory_workspaces_router():
    from app.modules.agent_factory.workspaces.routes import router

    return router


def _agent_factory_verification_router():
    from app.modules.agent_factory.verification.routes import router

    return router


def _agent_factory_permission_grants_router():
    from app.modules.agent_factory.permissions.routes import router

    return router


def _monitoring_router():
    """Lazy-load Monitoring API router."""
    from app.modules.monitoring.routes.routers import router

    return router


def _hierarchical_planning_router():
    """Lazy-load Hierarchical Planning API router.

    Flag ``hierarchical_planning.enabled`` OFF by default; fail-closed.
    """
    from app.modules.hierarchical_planning.routes import router

    return router


def _skill_engine_router():
    """Skill Engine transport router.

    Mounted at ``/api/v1/skill-engine``; all business logic lives in
    ``common_lib.modules.skill_engine.SkillService``. Feature-gated by
    ``skill_engine.enabled`` (OFF by default, fail-closed).
    """
    from app.modules.skill_engine.routes import router

    return router


def _agent_lifecycle_router():
    """Agent Lifecycle transport router.

    Mounted at ``/api/v1/agent-lifecycle``; all business logic lives in
    ``common_lib.modules.agent_lifecycle.AgentLifecycleService``.
    Feature-gated by ``agent_lifecycle.enabled`` (OFF by default, fail-closed).
    """
    from app.modules.agent_lifecycle.routes import router

    return router


def register_routers(
    app: FastAPI,
    api_prefix: str,
    global_deps: List[Any],
    *,
    sync_only: bool = False,
) -> list:
    """Include all module routers onto ``app`` using the declarative registry.

    All imports are LAZY via factory functions so that startup is fast.
    Router modules are only imported when actually mounted.

    P2-1: Replaces ~600 lines of imperative include_router() calls in main.py
    with a single declarative list that is easy to audit, diff, and extend.

    If ``sync_only=True``, only mount always-on routers (no module/feature_flag).
    Returns a list of deferred router entries that can be mounted later via
    ``register_routers_background``.
    """
    # -----------------------------------------------------------------
    # Lazy router factory functions (imports happen on first call)
    # -----------------------------------------------------------------

    def _common_router():
        from app.modules.common.routes.index import router

        return router

    def _auth_router():
        from app.modules.auth.routes.index import router

        return router

    def _sessions_router():
        from app.modules.sessions.routes.index import router

        return router

    def _roles_router():
        from app.modules.authorization.routes.roles import router

        return router

    def _permissions_router():
        from app.modules.authorization.routes.permissions import router

        return router

    def _users_router():
        from app.modules.users.routes.users import router

        return router

    def _agents_router():
        from app.modules.agents.routes.index import router

        return router

    def _policy_router():
        from app.modules.agents.routes.policy_routes import router

        return router

    def _task_router():
        from app.modules.agents.routes.task_routes import router

        return router

    def _profile_router():
        from app.modules.agents.routes.profile_routes import router

        return router

    def _skill_router():
        from app.modules.agents.routes.skill_routes import router

        return router

    def _daemon_router():
        from app.modules.agents.routes.daemon_routes import router

        return router

    def _site_project_router():
        from app.modules.site_builder.routes import project_router

        return project_router

    def _site_sitemap_router():
        from app.modules.site_builder.routes import sitemap_router

        return sitemap_router

    def _site_wireframe_router():
        from app.modules.site_builder.routes import wireframe_router

        return wireframe_router

    def _site_registry_router():
        from app.modules.site_builder.routes import registry_router

        return registry_router

    def _site_theme_router():
        from app.modules.site_builder.routes import theme_router

        return theme_router

    def _site_export_router():
        from app.modules.site_builder.routes import export_router

        return export_router

    def _entities_router():
        from app.modules.entities.routes.registry import router

        return router

    def _entity_instances_router():
        from app.modules.entities.instance_routes import router

        return router

    def _workflows_router():
        from app.modules.workflows.routes.index import router

        return router

    def _custom_workflow_router():
        from app.modules.workflows.routes.custom import router

        return router

    def _static_workflow_router():
        from app.modules.workflows.routes.static import router

        return router

    def _observability_router():
        from app.modules.workflows.routes.observability import router

        return router

    def _logs_router():
        from app.modules.observability.routes import router

        return router

    def _workflow_configs_router():
        from app.modules.workflows.routes.configs import router

        return router

    def _collaboration_router():
        from app.modules.workflows.routes.collaboration import router

        return router

    def _combinatorial_router():
        from app.modules.workflows.routes.combinatorial import router

        return router

    def _failure_analysis_router():
        from app.modules.workflows.routes.failure_analysis import router

        return router

    def _workflow_compiler_router():
        from app.modules.workflows.routes.compiler import router

        return router

    def _workflow_app_mode_router():
        from app.modules.workflows.routes.app_mode_routes import router

        return router

    def _workflow_stepper_router():
        from app.modules.workflows.routes.stepper_routes import router

        return router

    def _workflow_ai_authoring_router():
        from app.modules.workflows.routes.ai_authoring_routes import router

        return router

    def _tools_router():
        from app.modules.tools.routes.index import router

        return router

    def _capabilities_router():
        from app.modules.capabilities.routes import router

        return router

    def _skills_router():
        from app.modules.skills.routes import router

        return router

    def _cognitive_memory_router():
        from app.modules.memory.routes import router

        return router

    def _memories_router():
        from app.modules.memories.routes.index import router

        return router

    def _causal_routes_router():
        from app.modules.memory.causal_routes import router

        return router

    def _decision_router():
        from app.modules.decision.routes import router

        return router

    def _vectorstores_router():
        from app.modules.vectorstores.routes import router

        return router

    def _rag_contracts_router():
        from app.modules.rag.routes import router

        return router

    def _model_loader_capabilities_router():
        # RAG-P1-005: capability discovery/validation/manifest routes (own file).
        from app.modules.model_loader.routes import router

        return router

    def _model_loader_router():
        from app.modules.model_loader.routes import router

        return router

    def _models_router():
        from app.modules.models.routes import router

        return router

    def _external_models_router():
        from app.modules.models.external_routes import router

        return router

    def _ai_models_catalog_router():
        from app.modules.ai_models.routes import router

        return router

    def _runtime_router():
        from app.modules.runtime import router

        return router

    def _data_forge_router():
        from app.modules.data_forge.routes import router

        return router

    def _grid_router():
        from app.modules.grid.routes import router

        return router

    def _plugins_router():
        from app.modules.plugins.routes.router import router

        return router

    def _daw_router():
        from app.modules.daw.routes import router

        return router

    def _hooks_router():
        from app.modules.hooks.routes import router

        return router

    def _webhooks_router():
        from app.modules.webhooks import router

        return router

    def _forms_router():
        from app.modules.app_builder.forms import router

        return router

    def _features_router():
        from app.modules.app_builder.features import router

        return router

    def _connection_health_router():
        from app.modules.connection_health import router

        return router

    def _ecosystem_router():
        from app.modules.app_builder.ecosystem import router

        return router

    def _builder_router():
        from app.modules.app_builder import router

        return router

    def _dashboard_router():
        from app.modules.dashboard.routes import router

        return router

    def _system_router():
        from app.modules.system.routes import router

        return router

    def _app_ops_router():
        from app.modules.app_ops import router

        return router

    def _settings_router():
        from app.modules.settings.routes import router

        return router

    def _dip_ingestion_router():
        from app.modules.dip.routes.ingestion import router

        return router

    def _dip_pipeline_router():
        from app.modules.dip.routes.pipeline import pipeline_router

        return pipeline_router

    def _dip_rag_router():
        from app.modules.dip.routes.rag import router

        return router

    def _dip_kg_router():
        from app.modules.dip.routes.kg import router

        return router

    def _dip_storage_router():
        from app.modules.dip.routes.storage import router

        return router

    def _dip_embeddings_router():
        from app.modules.dip.routes.embeddings import router

        return router

    def _dip_extraction_router():
        from app.modules.dip.routes.extraction import router

        return router

    def _file_browser_router():
        from app.modules.file_browser import router

        return router

    def _macro_router():
        try:
            from app.modules.file_browser.macro_routes import router

            return router
        except ImportError:
            return None  # macro_service not yet implemented

    def _notification_router():
        from app.modules.notification.routes import router

        return router

    def _wildcards_router():
        from app.modules.wildcards.routes import router

        return router

    def _sam3_router():
        from app.modules.sam3.routes import router

        return router

    def _keys_router():
        from app.modules.keys_management import router

        return router

    def _credentials_router():
        from app.modules.keys_management.credentials_routes import router

        return router

    def _proxy_router():
        from app.modules.proxy_routing import router

        return router

    def _collage_router():
        from app.modules.collage.routes import router

        return router

    def _experiments_router():
        from app.modules.experiments.routes import router

        return router

    def _evaluations_router():
        from app.modules.evaluations.routes.router import router

        return router

    def _ext_apps_router():
        from app.modules.ext_apps import router

        return router

    def _connector_router():
        from app.modules.connectors.routes import connector_router

        return connector_router

    def _connection_router():
        from app.modules.connectors.routes import connection_router

        return connection_router

    def _connectors_mcp_router():
        from app.modules.connectors.mcp.server import router

        return router

    def _plugin_router():
        from app.modules.plugins.routes import plugin_router

        return plugin_router

    def _edit_router():
        from app.modules.edit.routes import router

        return router

    def _vision_router():
        from app.modules.vision.routes import router

        return router

    def _three_d_router():
        from app.modules.three_d.routes import router

        return router

    def _game_engine_terraforge_router():
        from app.modules.game_engine.routes import router

        return router

    def _game_engine_customization_router():
        from app.modules.game_engine.routes.customization_router import router

        return router

    def _game_engine_mechanics_router():
        from app.modules.game_engine.routes.mechanics_router import router

        return router

    def _game_engine_arena_router():
        from app.modules.game_engine.routes.arena_ws_router import router

        return router

    def _world_dynamics_router():
        from app.modules.game_engine.routes.router import router

        return router

    def _mechanics_config_router():
        from app.modules.game_engine.routes.mechanics_config_router import router

        return router

    def _game_configurator_router():
        from app.modules.game_configurator.routes import router

        return router

    def _video_processing_router():
        from app.modules.video_processing.routes import router

        return router

    def _face_router():
        from app.modules.face.routes import router

        return router

    def _influencer_router():
        from app.modules.influencer.routes import router

        return router

    def _usecases_router():
        from app.modules.usecases.routes import router

        return router

    def _filters_router():
        from app.modules.filters.routes import router

        return router

    def _nodes_router():
        from app.modules.nodes.routes import router

        return router

    def _prompts_router():
        from app.modules.prompts.routes import router

        return router

    def _prompts_hero_router():
        from app.modules.prompts_hero.routes import router

        return router

    def _configs_router():
        from app.modules.configs.routes import router

        return router

    def _sd_models_router():
        from app.modules.sd_models.routes import router

        return router

    def _audio_router():
        from app.modules.audio.routes import router

        return router

    def _runtime_fabric_router():
        from app.modules.runtime_fabric.routes import router

        return router

    def _skills_gateway_router():
        from app.modules.skills_gateway.routes import router

        return router

    def _runtime_fabric_generate_router():
        from app.modules.runtime_fabric.routes.generate_routes import router

        return router

    def _open_code_review_router():
        from app.modules.open_code_review.routes import router

        return router

    def _task_reviewer_router():
        from app.modules.task_reviewer.routes import router

        return router

    def _mcp_router():
        from app.mcp.routes import router

        return router

    def _debug_router():
        from app.modules.debug.routes import router

        return router

    def _marketplace_router():
        from app.modules.marketplace.routes import router

        return router

    def _entity_audit_router():
        from app.modules.marketplace.routes.audit_routes import router

        return router

    def _creators_router():
        from app.modules.creators.routes.router import router

        return router

    def _graph_router():
        from app.modules.graph.routes import router

        return router

    def _schema_router():
        from app.modules.app_builder.schema import router

        return router

    def _entity_registry_router():
        from app.modules.app_builder.entity_registry.routes import router

        return router

    def _api_builder_router():
        from app.modules.app_builder.api_builder.routes import router

        return router

    def _yaml_app_router():
        from app.modules.app_builder.yaml_app.routes import router

        return router

    def _sync_router():
        from app.modules.sync.routes.index import router

        return router

    def _integration_router():
        from app.modules.integration.routes import router

        return router

    def _scheduler_router():
        from app.modules.scheduler.routes import router

        return router

    def _jobs_router():
        from app.modules.jobs.routes import router

        return router

    def _sandbox_router():
        from app.modules.sandbox import router

        return router

    def _doc_processing_router():
        from app.modules.doc_processing import router

        return router

    def _sd_news_router():
        from app.modules.scheduler.routes.news_routes import router

        return router

    def _prompt_studio_router():
        from app.modules.prompt_studio.routes import router

        return router

    def _evolver_router():
        from app.modules.evolver import router

        return router

    def _writing_router():
        from app.modules.writing.routes import router

        return router

    def _messaging_router():
        from app.modules.messaging.routes import router

        return router

    def _document_vault_router():
        from app.modules.document_vault import router

        return router

    def _hitl_router():
        from app.modules.hitl.routes import router

        return router

    def _verification_router():
        from app.modules.verification.routes import router

        return router

    def _control_center_router():
        from app.modules.control_center.routes import router

        return router

    def _admin_db_router():
        from app.modules.admin_db.routes import router

        return router

    def _etl_router():
        from app.modules.multi_source_etl.routes import router

        return router

    def _database_connections_router():
        from app.modules.db_studio.database_connections.routes import router

        return router

    def _query_workbench_router():
        from app.modules.db_studio.query_workbench.routes import router

        return router

    def _schema_browser_router():
        from app.modules.db_studio.schema_browser.routes import router

        return router

    def _data_browser_router():
        from app.modules.db_studio.data_browser.routes import router

        return router

    def _visual_designers_router():
        from app.modules.db_studio.visual_designers.routes import router

        return router

    def _ai_copilot_router():
        from app.modules.db_studio.ai_copilot.routes import router

        return router

    def _query_execution_router():
        from app.modules.db_studio.query_execution.routes import router

        return router

    def _data_exchange_router():
        """Lazy-load Import, Export & Data Exchange router."""
        from app.modules.db_studio.data_exchange.routes.router import get_router

        return get_router()

    def _migration_router():
        """Lazy-load Migration & Schema Versioning router."""
        from app.modules.db_studio.migration.routes.router import get_router

        return get_router()

    def _backup_router():
        """Lazy-load Backup, Restore & Snapshot Manager router."""
        from app.modules.db_studio.backup.routes.router import get_router

        return get_router()

    def _performance_router():
        """Lazy-load Performance Profiler & Query Optimizer router."""
        from app.modules.db_studio.performance.routes.router import get_router

        return get_router()

    def _connector_sdk_router():
        from app.modules.db_studio.connector_sdk.routes import router

        return router

    def _capability_registry_router():
        from app.modules.db_studio.capability_registry.routes.router import get_router

        return get_router()

    def _administration_router():
        from app.modules.db_studio.administration.routes.router import get_router

        return get_router()

    def _etl_platform_router():
        """Lazy-load ETL/ELT/Reverse ETL Platform router."""
        from app.modules.db_studio.etl.routes.router import get_router

        return get_router()

    def _data_quality_router():
        """Lazy-load Data Quality & Profiling router."""
        from app.modules.db_studio.data_quality.routes.router import router

        return router

    def _observability_router():
        """Lazy-load Monitoring & Observability router."""
        from app.modules.db_studio.observability.routes.router import router

        return router

    def _security_router():
        """Lazy-load Security, Auth & Secret Management router."""
        from app.modules.db_studio.security.routes.router import router

        return router

    def _security_audit_router():
        """Lazy-load Security Audit Events, DLP & Compliance router."""
        from app.modules.security.routes.security_routes import router

        return router

    def _db_studio_collaboration_router():
        """Lazy-load db_studio RBAC, Teams & Collaboration router."""
        from app.modules.db_studio.collaboration.routes.router import router

        return router

    def _collaboration_router():
        """Lazy-load standalone collaboration router (agent messaging, blackboard,
        consultation, voting, disagreement resolution).

        Mounted at /api/v1/collaboration; all logic delegates to
        common_lib.modules.collaboration.CollaborationService.
        Feature-flag gated by COLLABORATION_ENABLED (default OFF).
        """
        from app.modules.collaboration.routes import router

        return router

    def _notebook_router():
        """Lazy-load Notebook & Interactive Workspace router."""
        from app.modules.db_studio.notebook.routes.router import router

        return router

    def _knowledge_library_router():
        """Lazy-load Query History, Snippets & Templates router."""
        from app.modules.db_studio.knowledge_library.routes.router import router

        return router

    def _automation_router():
        """Lazy-load Scheduler, Jobs & Automation router."""
        from app.modules.db_studio.automation.routes.router import router

        return router

    def _plugin_marketplace_router():
        """Lazy-load Plugin Marketplace & Extension SDK router."""
        from app.modules.db_studio.plugin_marketplace.routes.router import router

        return router

    def _workspace_environment_router():
        """Lazy-load Workspace, Projects & Environment Management router."""
        from app.modules.db_studio.workspace_environment.routes.router import router

        return router

    def _discovery_router():
        """Lazy-load Search, Catalog & Data Discovery router."""
        from app.modules.db_studio.discovery.routes.router import router

        return router

    def _db_studio_governance_router():
        """Lazy-load Lineage, Governance & Compliance router.

        Distinct from the module-level `_governance_router()` (agent governance).
        This was previously named `_governance_router` and, being nested inside
        register_routers, silently shadowed the module-level one — so the
        /governance mount was serving the db_studio lineage router and the
        19-router app/modules/governance surface was unreachable. Each call
        site now names the router it actually wants.
        """
        from app.modules.db_studio.governance.routes.router import router

        return router

    def _visualization_router():
        """Lazy-load Visualization, Dashboards & Reporting router."""
        from app.modules.db_studio.visualization.routes.router import router

        return router

    def _api_integration_router():
        """Lazy-load API Layer, WebSocket & MCP Integration router."""
        from app.modules.db_studio.api_integration.routes.router import router

        return router

    def _backend_architecture_router():
        """Lazy-load Backend Architecture & Folder Structure router."""
        from app.modules.db_studio.backend_architecture.routes.router import router

        return router

    def _frontend_design_router():
        """Lazy-load Frontend Architecture & Design System router."""
        from app.modules.db_studio.frontend_design.routes.router import router

        return router

    def _unified_triggers_router():
        from app.modules.triggers.routes import router

        return router

    def _cron_schedules_router():
        """Durable cron schedules — thin router over common_lib.modules.triggers.cron.

        A separate router from ``_unified_triggers_router`` so the cron surface
        can evolve without touching that module's existing routes file.
        """
        from app.modules.triggers.cron_routes import router

        return router

    def _unified_hooks_router():
        from app.modules.hooks.routes import router

        return router

    def _unified_rules_router():
        from app.modules.rules.routes import router

        return router

    def _unified_interceptors_router():
        from app.modules.interceptors.routes import router

        return router

    def _chatgpt_mcp_router():
        from app.modules.chatgpt_mcp.routes import router

        return router

    def _iil_router():
        from app.modules.iil.routes import router

        return router

    def _studio_router():
        from app.modules.gpt_builder.routes import router

        return router

    def _scaffolder_router():
        from app.modules.scaffolder.routes import router

        return router

    def _nex_engine_router():
        from app.modules.nex_engine.routes import router

        return router

    def _life_cycle_assessment_router():
        from app.modules.life_cycle_assessment.routes import router

        return router

    def _etrm_router():
        from app.modules.etrm.routes import router

        return router

    def _hospital_management_router():
        from app.modules.hospital_management.routes import router

        return router

    def _stage_workflows_router():
        from app.modules.stage_workflows.routes import router

        return router

    def _claude_mem_router():
        from common_lib.modules.memory.claude_mem_features.api.routes import router

        return router

    def _autoresearch_router():
        from common_lib.modules.knowledge_engine.autoresearch.api import router

        return router

    def _response_templates_router():
        from common_lib.modules.orchestration.response_templates.api import router

        return router

    def _section_library_router():
        from app.modules.orchestration.section_library_routes import router

        return router

    def _background_tasks_router():
        from app.modules.system.routes.background_tasks import router

        return router

    def _task_runner_router():
        from app.modules.orchestration.task_runner.routes.task_runner import router

        return router

    def _behaviour_router():
        from common_lib.modules.orchestration.behaviour.api import router

        return router

    def _entity_studio_router():
        """Lazy-load Entity Studio router (Atoms, Molecules, Organisms, AI-Assisted, Lineage, Evolution)."""
        from app.modules.entity_studio.routes import router

        return router

    def _ai_gateway_router():
        from app.modules.ai_gateway.routes.proxy import router

        return router

    def _platform_controls_router():
        # platform_controls — Phase 0 skeleton
        from app.modules.platform_controls.routes import router

        return router

    def _decision_engine_router():
        # Decision Engine (Nexus Decision Fabric) — thin router layer.
        # All business logic lives in common_lib.modules.decision_engine.
        # The router mounts endpoints at /api/v1/decision-engine/;
        # feature-gated by NEXUS_DECISION_FABRIC_ENABLED flag.
        from app.modules.decision_engine.routes import router

        return router

    def _assumption_register_router():
        # Assumption Register (§13 Uncertainty/Decisions) — thin router layer.
        # All business logic lives in common_lib.modules.assumption_register.
        # The router mounts endpoints at /api/v1/assumption-register/;
        # feature-gated by assumption_register.enabled (OFF by default).
        from app.modules.assumption_register.routes import router

        return router

    def _i2w_router():
        # I2W (Instruction-to-Workflow) — Phase 7 surface.
        # Thin router layer; all business logic lives in
        # common_lib.modules.orchestration.instruction_to_workflow.
        # The router mounts 55 endpoints (REST + WS) at /api/v1/i2w/;
        # see docs/08_api_contract.md for the full surface.
        from app.modules.i2w import router

        return router

    def _project_management_router():
        from app.modules.project_management.routes.index import router

        return router

    def _project_requirements_router():
        """Project Management requirements orchestrator router.

        Mounted at /api/v1/project. All business logic lives in
        common_lib.modules.project_management.requirements. Feature-flag gated
        by PROJECT_PLANNING_AI_ORCHESTRATOR (OFF by default, fail-closed).
        """
        from app.modules.project_management.routes.requirements_routes import router

        return router

    def _project_change_router():
        """Project Management change management router.

        Mounted at /api/v1/project/change. All business logic lives in
        common_lib.modules.project_management.requirements. Feature-flag gated
        by PROJECT_PLANNING_AI_ORCHESTRATOR.
        """
        from app.modules.project_management.routes.change_routes import router

        return router

    def _project_sprint_router():
        """Project Management sprint execution router.

        Mounted at /api/v1/project/sprint. All business logic lives in
        common_lib.modules.project_management.requirements. Feature-flag gated
        by PROJECT_PLANNING_AI_ORCHESTRATOR.
        """
        from app.modules.project_management.routes.sprint_routes import router

        return router

    def _project_risk_router():
        """Project Management risk & issue register router.

        Mounted at /api/v1/project/risk. All business logic lives in
        common_lib.modules.project_management.requirements. Feature-flag gated
        by PROJECT_PLANNING_AI_ORCHESTRATOR.
        """
        from app.modules.project_management.routes.risk_routes import router

        return router

    def _pm_project_routes_router():
        """Canonical project CRUD (field-secured). Alias mount for /api/v1/projects."""
        from app.modules.project_management.routes.project_routes import router

        return router

    def _toolchain_router():
        from app.modules.toolchain import router

        return router

    def _workflow_evolution_router():
        """Lazy-load Workflow Evolution router.

        Thin router layer; all business logic lives in
        common_lib.modules.workflow_evolution.service. Feature-flag gated by
        ``workflow_evolution.enabled`` (master switch, OFF by default).
        """
        from app.modules.workflow_evolution.routes import router

        return router

    def _secrets_manager_routers() -> list:
        """Build router entries for the Secrets Manager multi-router package."""
        from app.modules.secrets_manager.routes import (
            vault_router,
            policy_router as sm_policy_router,
            core_router,
            audit_router,
            dynamic_router,
            rotation_router,
            pki_router,
            ssh_router,
            proxy_router as sm_proxy_router,
            kubernetes_router,
            cloud_router,
            seal_router,
            engine_router,
            event_router,
            scanning_router,
            replication_router,
            plugin_router as sm_plugin_router,
            monitoring_router,
            import_export_router,
        )

        return [
            {
                "router": vault_router,
                "prefix": "/secrets",
                "tags": ["Secrets Manager — Vault"],
                "auth": True,
                "module": "secrets_manager",
            },
            {
                "router": sm_policy_router,
                "prefix": "/secrets",
                "tags": ["Secrets Manager — Policy"],
                "auth": True,
                "module": "secrets_manager",
            },
            {
                "router": core_router,
                "prefix": "/secrets",
                "tags": ["Secrets Manager — Encryption"],
                "auth": True,
                "module": "secrets_manager",
            },
            {
                "router": audit_router,
                "prefix": "/secrets",
                "tags": ["Secrets Manager — Audit"],
                "auth": True,
                "module": "secrets_manager",
            },
            {
                "router": dynamic_router,
                "prefix": "/secrets",
                "tags": ["Secrets Manager — Dynamic Secrets"],
                "auth": True,
                "module": "secrets_manager",
            },
            {
                "router": rotation_router,
                "prefix": "/secrets",
                "tags": ["Secrets Manager — Rotation"],
                "auth": True,
                "module": "secrets_manager",
            },
            {
                "router": pki_router,
                "prefix": "/secrets",
                "tags": ["Secrets Manager — PKI"],
                "auth": True,
                "module": "secrets_manager",
            },
            {
                "router": ssh_router,
                "prefix": "/secrets",
                "tags": ["Secrets Manager — SSH"],
                "auth": True,
                "module": "secrets_manager",
            },
            {
                "router": sm_proxy_router,
                "prefix": "/secrets",
                "tags": ["Secrets Manager — Proxy/SDK"],
                "auth": True,
                "module": "secrets_manager",
            },
            {
                "router": kubernetes_router,
                "prefix": "/secrets",
                "tags": ["Secrets Manager — Kubernetes"],
                "auth": True,
                "module": "secrets_manager",
            },
            {
                "router": cloud_router,
                "prefix": "/secrets",
                "tags": ["Secrets Manager — Cloud"],
                "auth": True,
                "module": "secrets_manager",
            },
            # Self-baked routers — define full /secrets/* paths themselves,
            # so they must be mounted with prefix="" (NOT "/secrets").
            {
                "router": seal_router,
                "prefix": "",
                "tags": ["Secrets Manager — Seal"],
                "auth": True,
                "module": "secrets_manager",
            },
            {
                "router": engine_router,
                "prefix": "",
                "tags": ["Secrets Manager — Engines"],
                "auth": True,
                "module": "secrets_manager",
            },
            {
                "router": event_router,
                "prefix": "",
                "tags": ["Secrets Manager — Events"],
                "auth": True,
                "module": "secrets_manager",
            },
            {
                "router": scanning_router,
                "prefix": "",
                "tags": ["Secrets Manager — Scanning"],
                "auth": True,
                "module": "secrets_manager",
            },
            {
                "router": replication_router,
                "prefix": "",
                "tags": ["Secrets Manager — Replication"],
                "auth": True,
                "module": "secrets_manager",
            },
            {
                "router": sm_plugin_router,
                "prefix": "",
                "tags": ["Secrets Manager — Plugins"],
                "auth": True,
                "module": "secrets_manager",
            },
            {
                "router": monitoring_router,
                "prefix": "",
                "tags": ["Secrets Manager — Monitoring"],
                "auth": True,
                "module": "secrets_manager",
            },
            {
                "router": import_export_router,
                "prefix": "",
                "tags": ["Secrets Manager — Import/Export"],
                "auth": True,
                "module": "secrets_manager",
            },
        ]

    # ----------------------------------------------------------------
    # Lazy factories for module routers that are heavy to import.
    #
    # ROUTER_DEFINITIONS previously embedded eager `__import__` calls
    # (and eager factory-closure calls) for a handful of module routers.
    # That imported the modules — torch, media stacks — at
    # register_routers() time even though every one of these entries is
    # deferred. Each factory below defers the import to mount time; all
    # other entries use the same `def` + `from ... import router;
    # return router` pattern via mount_router_entry's factory support.
    # ----------------------------------------------------------------
    def _image_processing_router():
        from app.modules.image_processing.routes import router

        return router

    def _image_processing_creative_studio_router():
        from app.modules.image_processing.routes import creative_studio_router

        return creative_studio_router

    def _image_processing_dev_mode_router():
        from app.modules.image_processing.routes import dev_mode_router

        return dev_mode_router

    def _image_processing_background_removal_router():
        from app.modules.image_processing.routes import background_removal_router

        return background_removal_router

    def _data_storage_router():
        from app.modules.data_storage.routes.router import router

        return router

    def _education_router():
        from app.modules.education.routes.router import router

        return router

    def _db_provisioning_router():
        from app.modules.db_provisioning.routes.router import router

        return router

    def _file_system_router():
        from app.modules.file_system.routes.router import router

        return router

    def _auto_ontology_router():
        from app.modules.auto_ontology.routes import router

        return router

    def _assignments_router():
        from app.modules.assignments.routes import router

        return router

    def _request_evaluator_router():
        from app.modules.request_evaluator.routes import router

        return router

    def _objective_decomposition_router():
        from app.modules.objective_decomposition.routes import router

        return router

    def _concurrency_management_router():
        """Concurrency Management router — flag ``concurrency_management.enabled`` OFF by default.

        Thin router layer; all business logic lives in
        common_lib.modules.concurrency_management.
        Mounted at /api/v1/concurrency-management.
        """
        from app.modules.concurrency_management.routes import router

        return router

    def _context_engineering_router():
        """Context Engineering router — flag ``context_engineering.enabled`` OFF by default.

        Thin router layer; all business logic lives in
        common_lib.modules.context_engineering.
        Mounted at /api/v1/context-engineering.
        """
        from app.modules.context_engineering.routes import router

        return router

    def _resource_management_router():
        from app.modules.resource_management.routes import router

        return router

    def _resource_forecasting_router():
        """Lazy-load Resource Forecasting API router.

        Mounted at /api/v1/resource-forecasting; all business logic lives in
        common_lib.modules.resource_forecasting. Feature-flag gated by
        resource_forecasting.enabled (OFF by default, fail-closed).
        """
        from app.modules.resource_forecasting.routes import router

        return router

    # ----------------------------------------------------------------
    # Declarative registry
    # Each entry maps to a single app.include_router() call.
    # auth=False means the router manages its own security.
    # ----------------------------------------------------------------
    ROUTER_DEFINITIONS = [
        # ── Core / Authless ────────────────────────────────────────
        {"router": _common_router, "prefix": "", "tags": ["Common"], "auth": True},
        {
            "router": _auth_router,
            "prefix": "/auth",
            "tags": ["Authentication"],
            "auth": False,
        },
        {
            "router": _sessions_router,
            "prefix": "/sessions",
            "tags": ["Sessions"],
            "auth": True,
            "module": "sessions",
        },
        # ── Authorization ─────────────────────────────────────────
        {
            "router": _roles_router,
            "prefix": "/roles",
            "tags": ["Roles"],
            "auth": True,
            "module": "authorization",
        },
        {
            "router": _permissions_router,
            "prefix": "/permissions",
            "tags": ["Permissions"],
            "auth": True,
            "module": "authorization",
        },
        {
            "router": _users_router,
            "prefix": "/users",
            "tags": ["Users"],
            "auth": True,
            "module": "users",
        },
        {
            # Legacy /api/v1/projects alias. Previously mounted
            # app.modules.projects.routes.projects — a 5-endpoint strict subset
            # of project_management's 18-endpoint surface, with no
            # field-security filtering and a different list_projects()
            # signature for the same ProjectService. The frontend had zero
            # callers of /api/v1/projects, but the path is public API, so it
            # now resolves to the richer canonical router instead of dying.
            "router": _pm_project_routes_router,
            "prefix": "/projects",
            "tags": ["Projects"],
            "auth": True,
            "module": "project_management",
        },
        # ── Scaffolder ─────────────────────────────────────────────
        {
            "router": _scaffolder_router,
            "prefix": "/scaffolder",
            "tags": ["Scaffolder"],
            "auth": True,
            "module": "scaffolder",
        },
        # ── NEX Engine (data packs: inventory / restore-preview / restore) ──
        {
            "router": _nex_engine_router,
            "prefix": "/nex-engine",
            "tags": ["NEX Engine"],
            "auth": True,
            "module": "nex_engine",
        },
        # ── Hooks / Webhooks ───────────────────────────────────────
        {
            "router": _hooks_router,
            "prefix": "/hooks",
            "tags": ["Hooks"],
            "auth": True,
            "module": "hooks",
        },
        {
            "router": _webhooks_router,
            "prefix": "/webhooks",
            "tags": ["Webhook Manager"],
            "auth": True,
            "module": "webhooks",
        },
        # ── App Builder ────────────────────────────────────────────
        {
            "router": _forms_router,
            "prefix": "/forms",
            "tags": ["Form Builder"],
            "auth": True,
            "module": "app_builder",
        },
        {
            "router": _features_router,
            "prefix": "/features",
            "tags": ["Feature Picker"],
            "auth": True,
            "module": "app_builder",
        },
        {
            "router": _connection_health_router,
            "prefix": "",
            "tags": ["Connection Health"],
            "auth": True,
            "module": "connection_health",
        },
        {
            "router": _ecosystem_router,
            "prefix": "/ecosystem",
            "tags": ["App Ecosystem"],
            "auth": True,
            "module": "app_builder",
        },
        {
            "router": _builder_router,
            "prefix": "",
            "tags": ["UI Builder"],
            "auth": True,
            "module": "app_builder",
        },
        {
            "router": _schema_router,
            "prefix": "/schema",
            "tags": ["Schema Builder"],
            "auth": True,
            "module": "app_builder",
        },
        {
            "router": _entity_registry_router,
            "prefix": "/entity-registry",
            "tags": ["Entity Registry"],
            "auth": True,
            "module": "app_builder",
        },
        {
            "router": _api_builder_router,
            "prefix": "/api-builder",
            "tags": ["API Builder"],
            "auth": True,
            "module": "app_builder",
        },
        {
            "router": _yaml_app_router,
            "prefix": "/app-builder",
            "tags": ["YAML App Bundles"],
            "auth": True,
            "module": "app_builder",
        },
        # ── Entities & Orchestration ───────────────────────────────
        {
            "router": _entities_router,
            "prefix": "/entities/registry",
            "tags": ["Entities Registry"],
            "auth": True,
            "module": "entities",
        },
        {
            "router": _entity_instances_router,
            "prefix": "/instances",
            "tags": ["Entity Instances"],
            "auth": True,
            "module": "entities",
        },
        {
            "router": _agents_router,
            "prefix": "/agents",
            "tags": ["Agents (Management)"],
            "auth": True,
            "module": "agents",
        },
        # NOTE: pipeline_router, policy_router, task_router, profile_router,
        # skill_router and daemon_router are ALL already included inside
        # agents_router (see app/modules/agents/routes/index.py) under their own
        # sub-prefixes — /pipelines, /tasks, /profiles, /skills, /daemons. The
        # bare `/agents` mounts that used to sit here were duplicate paths.
        #
        # They were not merely redundant: each declared a collection root at
        # "/", so all five landed on `GET /api/v1/agents/` and first-match-wins
        # left exactly one reachable. Worse, index.py's own `@router.get("/{id}")`
        # then swallowed the sub-paths, so `GET /api/v1/agents/policies` and
        # `GET /api/v1/agents/available` returned 404 "Agent not found" because
        # Starlette captured them as an agent id. Only the sub-prefixed twins
        # worked. The pipeline_router case was already fixed and documented
        # here; the other four were simply missed.
        # ── Project Management ─────────────────────────────────────
        # NOTE: the PM router is mounted ONCE at /pm (see below). Do NOT add
        # a second mount here — it duplicates every PM route and shadows the
        # core projects module.
        # ── Site Builder ────────────────────────────────────────
        {
            "router": _site_project_router,
            "prefix": "/site-builder",
            "tags": ["Site Builder"],
            "auth": True,
            "module": "site_builder",
        },
        {
            "router": _site_sitemap_router,
            "prefix": "/site-builder",
            "tags": ["Site Builder Sitemap"],
            "auth": True,
            "module": "site_builder",
        },
        {
            "router": _site_wireframe_router,
            "prefix": "/site-builder",
            "tags": ["Site Builder Wireframe"],
            "auth": True,
            "module": "site_builder",
        },
        {
            "router": _site_registry_router,
            "prefix": "/site-builder",
            "tags": ["Site Builder Registry"],
            "auth": True,
            "module": "site_builder",
        },
        {
            "router": _site_theme_router,
            "prefix": "/site-builder",
            "tags": ["Site Builder Themes"],
            "auth": True,
            "module": "site_builder",
        },
        {
            "router": _site_export_router,
            "prefix": "/site-builder",
            "tags": ["Site Builder Export"],
            "auth": True,
            "module": "site_builder",
        },
        # ── Workflows ─────────────────────────────────────────────
        {
            "router": _workflows_router,
            "prefix": "/workflows",
            "tags": ["Workflows"],
            "auth": True,
            "module": "workflows",
        },
        {
            "router": _custom_workflow_router,
            "prefix": "/workflows",
            "tags": ["Workflows Custom"],
            "auth": True,
            "module": "workflows",
        },
        {
            "router": _static_workflow_router,
            "prefix": "/workflows/static",
            "tags": ["Static Workflows"],
            "auth": True,
            "module": "workflows",
        },
        {
            "router": _workflow_app_mode_router,
            "prefix": "/workflows/app-mode",
            "tags": ["Workflow App Mode"],
            "auth": True,
            "module": "workflows",
        },
        {
            "router": _workflow_stepper_router,
            "prefix": "/workflows/stepper",
            "tags": ["Workflow Stepper"],
            "auth": True,
            "module": "workflows",
        },
        {
            # Wave 10 (XYFlow-gap plan): deterministic i2w-plan /
            # entity-studio-organism → canvas graph conversion.
            # Always mounted; the handler 404s while
            # WORKFLOW_AI_AUTHORING is OFF (ai_authoring_flags).
            "router": _workflow_ai_authoring_router,
            "prefix": "/workflows/ai-authoring",
            "tags": ["Workflow AI Authoring"],
            "auth": True,
            "module": "workflows",
        },
        {
            "router": _collaboration_router,
            "prefix": "/workflows",
            "tags": ["Workflow Collaboration"],
            "auth": True,
            "module": "workflows",
        },
        {
            "router": _observability_router,
            "prefix": "/workflows/observability",
            "tags": ["Workflow Observability"],
            "auth": True,
            "module": "workflows",
        },
        {
            "router": _workflow_configs_router,
            "prefix": "/workflow-configs",
            "tags": ["Workflow Configs"],
            "auth": True,
            "module": "workflows",
        },
        {
            "router": _failure_analysis_router,
            "prefix": "/workflows",
            "tags": ["Workflow Failure Analysis"],
            "auth": True,
            "module": "workflows",
        },
        {
            "router": _combinatorial_router,
            "prefix": "/workflows/combinatorial",
            "tags": ["Workflow Combinatorial"],
            "auth": True,
            "module": "workflows",
        },
        # ── Workflow Compiler (AAR) ────────────────────────────────
        {
            "router": _workflow_compiler_router,
            "prefix": "/workflows",
            "tags": ["Workflow Compiler — AAR"],
            "auth": True,
            "module": "workflows",
        },
        # ── Dynamic Workflow Runner (YAML + data-config) ──────────
        {
            "router": _dynamic_workflow_router,
            "prefix": "/workflows/dynamic",
            "tags": ["Dynamic Workflow Runner"],
            "auth": True,
            "module": "workflows",
        },
        # ── Data Config CRUD (YAML data-config files) ───────────
        {
            "router": _data_configs_router,
            "prefix": "/data-configs",
            "tags": ["Data Configs"],
            "auth": True,
            "module": "workflows",
        },
        # ── Character Studio ────────────────────────────────────────
        {
            "router": _character_studio_router,
            "prefix": "/character-studio",
            "tags": ["Character Studio"],
            "auth": True,
            "module": "workflows",
            "feature_flag": "CHARACTER_IDENTITY_ENABLED",
        },
        # ── Tools & Models ─────────────────────────────────────────
        {
            "router": _capabilities_router,
            "prefix": "/capabilities",
            "tags": ["Capabilities"],
            "auth": True,
            "module": "capabilities",
        },
        {
            # NEX-P5-001 skill manifest lifecycle + eval binding. Additive:
            # new prefix, no existing route touched. Mutations 404 while
            # skills.lifecycle.enabled is OFF (G9).
            "router": _skills_router,
            "prefix": "/skills",
            "tags": ["Skills"],
            "auth": True,
            "module": "skills",
        },
        {
            "router": _tools_router,
            "prefix": "/tools",
            "tags": ["Tools"],
            "auth": True,
            "module": "tools",
        },
        {
            "router": _models_router,
            "prefix": "/models",
            "tags": ["Models Hub"],
            "auth": True,
            "module": "models",
        },
        {
            "router": _external_models_router,
            "prefix": "/models/external",
            "tags": ["External Models Discovery"],
            "auth": True,
            "module": "models",
        },
        {
            # KPE (Knowledge Processing Engine) — the extraction /
            # classification / summarization / embedding pipeline. The
            # _kpe_router factory existed but was never added to
            # ROUTER_DEFINITIONS, so all 19 endpoints were unreachable while
            # the frontend called 5+ of them
            # (AgenticOSStudioPage/hooks/useAgenticOSAPI.ts:328,360,393,500,574).
            # The router self-prefixes "/kpe", so the mount prefix is empty.
            "router": _kpe_router,
            "prefix": "",
            "tags": ["Knowledge Processing Engine"],
            "auth": True,
            "module": "kpe",
        },
        {
            "router": _ai_models_catalog_router,
            "prefix": "/ai_models",
            "tags": ["Model Catalog"],
            "auth": True,
            "module": "ai_models",
        },
        {
            "router": _runtime_router,
            "prefix": "/runtime",
            "tags": ["AI Runtime Layer"],
            "auth": True,
            "module": "runtime",
        },
        {
            "router": _sd_models_router,
            "prefix": "",
            "tags": ["SD Models"],
            "auth": True,
            "module": "sd_models",
        },
        # ── Vision & Media ─────────────────────────────────────────
        {
            "router": _sam3_router,
            "prefix": "/sam3",
            "tags": ["SAM3 Segmentation"],
            "auth": True,
            "module": "sam3",
        },
        {
            "router": _edit_router,
            "prefix": "/edit",
            "tags": ["Image Editing"],
            "auth": True,
            "module": "edit",
        },
        {
            "router": _vision_router,
            "prefix": "/vision",
            "tags": ["Vision"],
            "auth": True,
            "module": "vision",
        },
        {
            "router": _three_d_router,
            "prefix": "/three-d",
            "tags": ["3D Generation"],
            "auth": True,
            "module": "three_d",
            "feature_flag": "THREE_D_ENABLED",
        },
        {
            "router": _game_engine_terraforge_router,
            "prefix": "/game-engine/terraforge",
            "tags": ["GameEngine", "TerraForge"],
            "auth": True,
            "module": "game_engine",
            "feature_flag": "GAME_ENGINE_ENABLED",
        },
        {
            "router": _game_engine_customization_router,
            "prefix": "/game-engine/customization",
            "tags": ["GameEngine", "Customization"],
            "auth": True,
            "module": "game_engine",
            "feature_flag": "GAME_ENGINE_ENABLED",
        },
        {
            "router": _game_engine_mechanics_router,
            "prefix": "/game-engine/mechanics",
            "tags": ["GameEngine", "Mechanics"],
            "auth": True,
            "module": "game_engine",
            "feature_flag": "GAME_ENGINE_ENABLED",
        },
        {
            # TF-NET-01 arena WS; auth=False: POC slice has NO auth
            # (documented limitation in arena_ws_router module docstring).
            "router": _game_engine_arena_router,
            "prefix": "/game-engine/arena",
            "tags": ["GameEngine", "Arena"],
            "auth": False,
            "module": "game_engine",
            "feature_flag": "GAME_ENGINE_ENABLED",
        },
        {
            "router": _game_configurator_router,
            "prefix": "/game-configurator",
            "tags": ["GameConfigurator"],
            "auth": True,
            "module": "game_configurator",
            "feature_flag": "GAME_CONFIGURATOR_ENABLED",
        },
        # ── World Dynamics (WDIDE Wave 4, item R4.1) ───────────────────
        # Thin router layer over common_lib.modules.world_dynamics; all business
        # logic lives there. Mounted at /api/v1/world-dynamics; feature-flag
        # gated by WORLD_DYNAMICS_ENABLED (OFF by default, fail-closed).
        {
            "router": _world_dynamics_router,
            "name": "world_dynamics",
            "prefix": "/api/v1/world-dynamics",
            "tags": ["World Dynamics"],
            "auth": True,
            "module": "app.modules.game_engine.routes",
            "feature_flag": "WORLD_DYNAMICS_ENABLED",
            "flag": "WORLD_DYNAMICS_ENABLED",
        },
        {
            "router": _mechanics_config_router,
            "name": "game_engine_mechanics_config",
            "prefix": "",
            "tags": ["Game Mechanics Config"],
            "auth": True,
            "module": "game_engine",
        },
        {
            "router": _video_processing_router,
            "prefix": "/video-processing",
            "tags": ["Video Generation"],
            "auth": True,
            "module": "image_processing",
            "feature_flag": "VIDEO_PROCESSING_ENABLED",
        },
        {
            "router": _face_router,
            "prefix": "/face",
            "tags": ["Face Operations"],
            "auth": True,
            "module": "face",
        },
        {
            "router": _influencer_router,
            "prefix": "/influencer",
            "tags": ["AI Influencer Studio"],
            "auth": True,
            "module": "influencer",
        },
        {
            "router": _usecases_router,
            "prefix": "/usecases",
            "tags": ["Usecase Builder"],
            "auth": True,
            "module": "usecases",
        },
        {
            "router": _collage_router,
            "prefix": "/collage",
            "tags": ["Collage & Sticker"],
            "auth": True,
            "module": "collage",
        },
        {
            "router": _filters_router,
            "prefix": "/filters",
            "tags": ["Filters"],
            "auth": True,
            "module": "filters",
        },
        {
            "router": _wildcards_router,
            "prefix": "/vision",
            "tags": ["Wildcards"],
            "auth": True,
            "module": "wildcards",
        },
        {
            "router": _prompts_router,
            "prefix": "/prompts",
            "tags": ["Prompts"],
            "auth": True,
            "module": "prompts",
        },
        {
            "router": _prompts_hero_router,
            "prefix": "/prompts-hero",
            "tags": ["PromptHero"],
            "auth": True,
            "module": "prompts_hero",
        },
        {
            "router": _audio_router,
            "prefix": "/audio",
            "tags": ["Audio & TTS"],
            "auth": True,
            "module": "audio",
        },
        {
            "router": _skills_gateway_router,
            "prefix": "/skills",
            "tags": ["Skills Gateway"],
            "auth": True,
            "module": "skills_gateway",
            "feature_flag": "SKILLS_GATEWAY_ENABLED",
        },
        {
            "router": _entity_studio_router,
            "prefix": "/entity-studio",
            "tags": ["Entity Studio"],
            "auth": True,
            "module": "entity_studio",
            "feature_flag": "ENTITY_STUDIO_ENABLED",
        },
        {
            # Runtime Fabric admin surface (profiles/workers/GPU/jobs).
            # common_lib owns the logic; app/modules/runtime_fabric only re-hosts it.
            "router": _runtime_fabric_router,
            "prefix": "/runtime",
            "tags": ["Runtime Fabric"],
            "auth": True,
            "module": "runtime_fabric",
        },
        {
            # AI generation proxy (POST /api/v1/ai/generate, GET /api/v1/ai/health).
            # Thin transport: proxies to the local Runtime Fabric control plane.
            "router": _runtime_fabric_generate_router,
            "prefix": "/ai",
            "tags": ["AI Generation"],
            "auth": True,
            "module": "runtime_fabric",
        },
        {
            "router": _open_code_review_router,
            "prefix": "/code-review",
            "tags": ["Open Code Review"],
            "auth": True,
            "module": "open_code_review",
        },
        {
            "router": _task_reviewer_router,
            "prefix": "/task-reviewer",
            "tags": ["Task Reviewer"],
            "auth": True,
            "module": "task_reviewer",
        },
        # ── Nodes / Sandbox ──────────────────────────────────────────
        {
            "router": _nodes_router,
            "prefix": "",
            "tags": ["Nodes"],
            "auth": True,
            "module": "nodes",
        },
        {
            "router": _sandbox_router,
            "prefix": "/sandbox",
            "tags": ["Sandbox"],
            "auth": True,
            "module": "sandbox",
        },
        # ── Memory ─────────────────────────────────────────────────
        # `module` drives load-time pruning: with `set_module_enabled("memory", False)`
        # these two routers are never mounted (no routes, no OpenAPI paths). `memories`
        # is the operational sibling of the cognitive memory router and shares the flag.
        {
            "router": _cognitive_memory_router,
            "prefix": "/memory",
            "tags": ["Memory"],
            "auth": True,
            "module": "memory",
        },
        {
            "router": _memories_router,
            "prefix": "/memories",
            "tags": ["Memories"],
            "auth": True,
            "module": "memory",
        },
        {
            "router": _causal_routes_router,
            "prefix": "/memory/causal",
            "tags": ["Memory Causal Persistence"],
            "auth": True,
            "module": "memory_causal_persistence",
            "feature_flag": "memory.causal_chains",
        },
        {
            "router": _decision_router,
            "prefix": "/decision",
            "tags": ["Decision Fabric"],
            "auth": True,
            "module": "decision",
        },
        {
            "router": _decision_engine_router,
            "prefix": "/decision-engine",
            "tags": ["Decision Engine"],
            "auth": True,
            "module": "decision_engine",
        },
        {
            "router": _assumption_register_router,
            "prefix": "/assumption-register",
            "tags": ["Assumption Register"],
            "auth": True,
            "module": "assumption_register",
            "feature_flag": "assumption_register.enabled",
        },
        {
            "router": _vectorstores_router,
            "prefix": "",
            "tags": ["Vector Stores"],
            "auth": True,
            "module": "vectorstores",
        },
        # ── Data & Storage ─────────────────────────────────────────
        {
            "router": _data_forge_router,
            "prefix": "/data-forge",
            "tags": ["DataForge Simulation"],
            "auth": True,
            "module": "data_forge",
        },
        {
            "router": _grid_router,
            "prefix": "/grid",
            "tags": ["Grid Customization Persistence"],
            "auth": True,
            "module": "grid",
        },
        {
            "router": _dip_ingestion_router,
            "prefix": "",
            "tags": ["dip/ingestion"],
            "auth": True,
            "module": "dip",
        },
        {
            "router": _dip_pipeline_router,
            "prefix": "",
            "tags": ["dip/pipeline"],
            "auth": True,
            "module": "dip",
        },
        {
            "router": _dip_rag_router,
            "prefix": "",
            "tags": ["dip/rag"],
            "auth": True,
            "module": "dip",
        },
        {
            "router": _dip_kg_router,
            "prefix": "",
            "tags": ["dip/kg"],
            "auth": True,
            "module": "dip",
        },
        {
            "router": _dip_storage_router,
            "prefix": "",
            "tags": ["dip/storage"],
            "auth": True,
            "module": "dip",
        },
        {
            "router": _dip_embeddings_router,
            "prefix": "",
            "tags": ["dip/embeddings"],
            "auth": True,
            "module": "dip",
        },
        {
            "router": _dip_extraction_router,
            "prefix": "",
            "tags": ["dip/extraction"],
            "auth": True,
            "module": "dip",
        },
        # ── Plugins & Connectors ───────────────────────────────────
        {
            "router": _plugins_router,
            "prefix": "/plugins",
            "tags": ["Plugin Management"],
            "auth": True,
            "module": "plugins",
        },
        {
            # app.modules.plugins.routes.plugin_router — plugin *instances* and
            # *links* (/plugins/instances, /plugins/links). Distinct from
            # plugins_router (Plugin Management) and from the secrets_manager
            # plugin router, so it keeps its own mount. Self-prefixed "/plugins".
            "router": _plugin_router,
            "prefix": "",
            "tags": ["Plugins"],
            "auth": True,
            "module": "plugins",
        },
        {
            "router": _connector_router,
            "prefix": "",
            "tags": ["Connectors"],
            "auth": True,
            "module": "connectors",
        },
        {
            "router": _connection_router,
            "prefix": "",
            "tags": ["Connections"],
            "auth": True,
            "module": "connectors",
        },
        {
            "router": _connectors_mcp_router,
            "prefix": "",
            "tags": ["MCP-Connectors"],
            "auth": True,
            "module": "connectors",
        },
        {
            "router": _mcp_router,
            "prefix": "/mcp",
            "tags": ["MCP Ecosystem"],
            "auth": True,
            "module": "mcp",
        },
        # ── Configs & Settings ─────────────────────────────────────
        {
            "router": _configs_router,
            "prefix": "",
            "tags": ["Configs"],
            "auth": True,
            "module": "configs",
        },
        {
            "router": _agentic_os_router,
            "prefix": "",
            "tags": ["Agentic OS"],
            "auth": True,
            "module": "agentic_os",
        },
        {
            "router": _agentic_chat_router,
            "prefix": "/agentic-chat",
            "tags": ["Agentic Chat"],
            "auth": True,
            "module": "agentic_chat",
        },
        {
            "router": _settings_router,
            "prefix": "",
            "tags": ["Settings"],
            "auth": True,
            "module": "settings",
        },
        {
            # NOTE: namespaced mount. `keys_router` declares a collection root
            # at "@router.get('/')" / "@router.post('/')", so mounting it at ""
            # put it at /api/v1/ — where `_unified_hooks_router()` also mounts,
            # and first-match-wins meant `POST /api/v1/` ran `create_key` instead
            # of `create_hook`. /keys matches the sibling `credentials_router`
            # mount (/keys/credentials) immediately below.
            "router": _keys_router,
            "prefix": "/keys",
            "tags": ["Keys Management"],
            "auth": True,
            "module": "keys_management",
        },
        {
            "router": _credentials_router,
            "prefix": "/keys/credentials",
            "tags": ["Credentials Management"],
            "auth": True,
            "module": "keys_management",
        },
        {
            "router": _proxy_router,
            "prefix": "/proxy",
            "tags": ["Proxy Routing"],
            "auth": True,
            "module": "proxy_routing",
        },
        {
            "router": _system_router,
            "prefix": "/system",
            "tags": ["System"],
            "auth": True,
        },
        # Feature-flag write + live router reconcile. Declares no `module`/
        # `feature_flag`, so it is always mounted — including when every prunable
        # module is off. That is deliberate: it is the surface that turns them back
        # on, so gating it would let a bad flag write brick the recovery path.
        {
            "router": _flag_change_listener_router,
            "prefix": "/system",
            "tags": ["Feature Flags"],
            "auth": True,
        },
        {
            "router": _app_ops_router,
            "prefix": "",
            "tags": ["App Ops"],
            "auth": True,
            "module": "app_ops",
        },
        # ── Integration & Events ───────────────────────────────────
        {
            "router": _integration_router,
            "prefix": "",
            "tags": ["integration"],
            "auth": True,
            "module": "integration",
        },
        {
            "router": _notification_router,
            "prefix": "",
            "tags": ["notifications"],
            "auth": True,
            "module": "notification",
        },
        # ── Background & Scheduling ────────────────────────────────
        {
            "router": _scheduler_router,
            "prefix": "",
            "tags": ["scheduler"],
            "auth": True,
            "module": "scheduler",
        },
        {
            "router": _jobs_router,
            "prefix": "/jobs",
            "tags": ["Background Jobs"],
            "auth": True,
            "module": "jobs",
        },
        {
            "router": _sd_news_router,
            "prefix": "",
            "tags": ["sd-news"],
            "auth": True,
            "module": "scheduler",
        },
        # ── Dashboard / Analytics ──────────────────────────────────
        {
            "router": _dashboard_router,
            "prefix": "/dashboard",
            "tags": ["dashboard"],
            "auth": True,
            "module": "dashboard",
        },
        # ── External Apps ──────────────────────────────────────────
        {
            "router": _ext_apps_router,
            "prefix": "",
            "tags": ["Ext-Apps"],
            "auth": True,
            "module": "ext_apps",
        },
        # ── Doc Processing (PDF + Excel) ─────────────────────────────
        {
            "router": _doc_processing_router,
            "prefix": "/doc-processing",
            "tags": ["Doc Processing"],
            "auth": True,
            "module": "doc_processing",
        },
        # ── File Browser ───────────────────────────────────────────
        {
            "router": _file_browser_router,
            "prefix": "",
            "tags": ["file-browser"],
            "auth": True,
            "module": "file_browser",
        },
        *(
            [
                {
                    "router": _macro_router,
                    "prefix": "/file-browser",
                    "tags": ["macros"],
                    "auth": True,
                    # Same module as the main /file-browser entry: this is the
                    # macro sub-surface of app.modules.file_browser, mounted on
                    # its own prefix because macro_service may be absent.
                    "module": "file_browser",
                }
            ]
            if _macro_router() is not None
            else []
        ),
        # ── Marketplace & Graph ────────────────────────────────────
        {
            "router": _marketplace_router,
            "prefix": "/marketplace",
            "tags": ["Marketplace"],
            "auth": True,
            "module": "marketplace",
        },
        {
            "router": _creators_router,
            "prefix": "/creators",
            "tags": ["Creators"],
            "auth": True,
            "module": "creators",
        },
        {
            "router": _entity_audit_router,
            "prefix": "/entities",
            "tags": ["Entity Audit"],
            "auth": True,
            "module": "marketplace",
        },
        {
            "router": _graph_router,
            "prefix": "/graph",
            "tags": ["Graph"],
            "auth": True,
            "module": "graph",
        },
        # ── Prompt Studio ──────────────────────────────────────────
        {
            "router": _prompt_studio_router,
            "prefix": "/prompt-studio",
            "tags": ["Prompt Studio"],
            "auth": True,
            "module": "prompt_studio",
            "feature_flag": "PROMPT_STUDIO_ENABLED",
        },
        # ── Dev & Debug ────────────────────────────────────────────
        {
            "router": _debug_router,
            "prefix": "/debug",
            "tags": ["Debug Simulator"],
            "auth": True,
            "module": "debug",
        },
        {
            "router": _experiments_router,
            "prefix": "/experiments",
            "tags": ["Experiments"],
            "auth": True,
            "module": "experiments",
        },
        # ── Offline Evaluations (NEX-P7-002: flag-gated, 404 while OFF) ──
        {
            "router": _evaluations_router,
            "prefix": "",
            "tags": ["Evaluations"],
            "auth": True,
            "module": "evaluations",
        },
        # ── SOTA Memory Systems ────────────────────────────────
        {
            "router": _sota_router,
            "prefix": "/sota",
            "tags": ["SOTA Memory Systems"],
            "auth": True,
            "module": "sota",
        },
        # ── RIP (Retrieval Intelligence Platform) ────────────────
        {
            "router": _rip_router,
            "prefix": "",
            "tags": ["RIP — Retrieval Intelligence"],
            "auth": True,
            "module": "rip",
        },
        # ── NLP-to-SQL Data Intelligence (feature-flagged, default OFF) ──
        {
            "router": _nlp2sql_router,
            "prefix": "",
            "tags": ["NLP-to-SQL"],
            "auth": True,
            "module": "nlp2sql",
        },
        # ── Orchestrator Hub ──────────────────────────────────────
        {
            "router": _orchestration_router,
            "prefix": "/orchestration",
            "tags": ["Orchestrator Hub"],
            "auth": True,
            "module": "orchestration",
        },
        # ── Pattern Factory ────────────────────────────────────────
        {
            "router": _patterns_router,
            "prefix": "/orchestration",
            "tags": ["Pattern Factory"],
            "auth": True,
            "module": "orchestration",
        },
        # ── Drift Detection ─────────────────────────────────────────
        {
            "router": _drift_router,
            "prefix": "/orchestration",
            "tags": ["Drift Detection"],
            "auth": True,
            "module": "orchestration",
        },
        # ── Plugin System ──────────────────────────────────────────
        {
            "router": _plugins_router,
            "prefix": "/plugins",
            "tags": ["Plugin System"],
            "auth": True,
            "module": "orchestration",
        },
        # ── Search Settings ──────────────────────────────────────
        {
            "router": _search_settings_router,
            "prefix": "/agents/search-settings",
            "tags": ["Search Settings"],
            "auth": True,
            "module": "orchestration",
        },
        # ── Kimchi (Execution Pipeline) ──────────────────────────
        {
            "router": _kimchi_router,
            "prefix": "/kimchi",
            "tags": ["Kimchi Pipeline"],
            "auth": True,
            "module": "kimchi",
        },
        # ── Ferment (Multi-agent improvement engine) ──────────────
        {
            "router": _ferment_router,
            "prefix": "/ferment",
            "tags": ["Ferment"],
            "auth": True,
            "module": "ferment",
        },
        # ── Reasoning Mode (requirements & plan checklist) ─────────
        {
            "router": _reasoning_router,
            "prefix": "/reasoning",
            "tags": ["Reasoning"],
            "auth": True,
            "module": "reasoning",
            "feature_flag": "reasoning.enabled",
        },
        # ── Risk Based Verification (SSOT §12 Verification) ──────────
        # Feature-flag gated: risk_based_verification.enabled (master, OFF by default).
        {
            "router": _risk_based_verification_router,
            "prefix": "/verification",
            "tags": ["Risk Based Verification"],
            "auth": True,
            "module": "risk_based_verification",
            "feature_flag": "risk_based_verification.enabled",
        },
        # ── Hierarchical Planning (SSOT §2.2 Planning) ───────────────
        {
            "router": _hierarchical_planning_router,
            "prefix": "/planning",
            "tags": ["Hierarchical Planning"],
            "auth": True,
            "module": "hierarchical_planning",
            "feature_flag": "hierarchical_planning.enabled",
        },
        # ── Toolchain Builder (routing visualizer) ──────────────────
        {
            "router": _toolchain_router,
            "prefix": "/toolchain",
            "tags": ["Toolchain Builder"],
            "auth": True,
            "module": "toolchain",
        },
        # ── Workflow Evolution (node substitution/fusion/elimination,
        #    safe promotion, Pareto optimization) ──────────────────────
        # Feature-flag gated: workflow_evolution.enabled (master, OFF by default).
        {
            "router": _workflow_evolution_router,
            "prefix": "/workflow-evolution",
            "tags": ["Workflow Evolution"],
            "auth": True,
            "module": "workflow_evolution",
            "feature_flag": "workflow_evolution.enabled",
        },
        # ── Agentic Pipelines (runnable agentic workflows) ──────────
        {
            "router": _agentic_pipelines_router,
            "prefix": "/agentic-pipelines",
            "tags": ["Agentic Pipelines"],
            "auth": True,
            "module": "agentic_pipelines",
        },
        # ── Agent Factory (Multi-agent orchestration) ───────────────
        {
            "router": _agent_factory_missions_router,
            "prefix": "/agent-factory/missions",
            "tags": ["Agent Factory — Missions"],
            "auth": True,
            "module": "agent_factory",
            "feature_flag": "agent_factory.missions",
        },
        {
            "router": _agent_factory_agents_router,
            "prefix": "/agent-factory/agents",
            "tags": ["Agent Factory — Agents"],
            "auth": True,
            "module": "agent_factory",
            "feature_flag": "agent_factory.agents",
        },
        {
            "router": _agent_factory_work_items_router,
            "prefix": "/agent-factory/work-items",
            "tags": ["Agent Factory — Work Items"],
            "auth": True,
            "module": "agent_factory",
            "feature_flag": "agent_factory.work_items",
        },
        {
            "router": _agent_factory_formulas_router,
            "prefix": "/agent-factory/formulas",
            "tags": ["Agent Factory — Formulas"],
            "auth": True,
            "module": "agent_factory",
            "feature_flag": "agent_factory.formulas",
        },
        {
            "router": _agent_factory_convoys_router,
            "prefix": "/agent-factory/convoys",
            "tags": ["Agent Factory — Convoys"],
            "auth": True,
            "module": "agent_factory",
            "feature_flag": "agent_factory.convoys",
        },
        # ── Agent Factory — Dispatch & Scheduling (Phase 3) ─────────
        {
            "router": _agent_factory_dispatch_router,
            "prefix": "/agent-factory/dispatch",
            "tags": ["Agent Factory"],
            "auth": True,
            "module": "agent_factory",
            "feature_flag": "agent_factory.dispatch",
        },
        # ── Agent Factory — Communication (Phase 5) ────────────────
        {
            "router": _agent_factory_communication_router,
            "prefix": "/agent-factory/communication",
            "tags": ["Agent Factory — Communication"],
            "auth": True,
            "module": "agent_factory",
            "feature_flag": "agent_factory.communication",
        },
        # ── Agent Factory — Supervision (Phase 6) ──────────────────
        {
            "router": _agent_factory_supervision_router,
            "prefix": "/agent-factory/supervision",
            "tags": ["Agent Factory — Supervision"],
            "auth": True,
            "module": "agent_factory",
            "feature_flag": "agent_factory.supervision",
        },
        # ── Agent Factory — Refinery (Phase 7) ─────────────────────
        {
            "router": _agent_factory_refinery_router,
            "prefix": "/agent-factory/refinery",
            "tags": ["Agent Factory — Refinery"],
            "auth": True,
            "module": "agent_factory",
            "feature_flag": "agent_factory.refinery",
        },
        # ── Agent Factory — Packs & Orders (Phase 8) ───────────────
        {
            "router": _agent_factory_packs_router,
            "prefix": "/agent-factory/packs",
            "tags": ["Agent Factory — Packs & Orders"],
            "auth": True,
            "module": "agent_factory",
            "feature_flag": "agent_factory.packs",
        },
        # ── Agent Factory — Reconciliation ─────────────────────────
        {
            "router": _agent_factory_reconciliation_router,
            "prefix": "/agent-factory/reconciliation",
            "tags": ["Agent Factory — Reconciliation"],
            "auth": True,
            "module": "agent_factory",
            "feature_flag": "agent_factory.reconciliation",
        },
        # ── Agent Factory — Health & Status ────────────────────────
        {
            "router": _agent_factory_health_router,
            "prefix": "/agent-factory",
            "tags": ["Agent Factory — Health"],
            "auth": True,
            "module": "agent_factory",
            "feature_flag": "agent_factory",
        },
        # ── Agent Factory — Events ─────────────────────────────────
        {
            "router": _agent_factory_events_router,
            "prefix": "/agent-factory/events",
            "tags": ["Agent Factory — Events"],
            "auth": True,
            "module": "agent_factory",
            "feature_flag": "agent_factory.events",
        },
        # ── Agent Factory — Observability ──────────────────────────
        {
            "router": _agent_factory_observability_router,
            "prefix": "/agent-factory/observability",
            "tags": ["Agent Factory — Observability"],
            "auth": True,
            "module": "agent_factory",
            "feature_flag": "agent_factory.observability",
        },
        # ── Agent Factory — Resources ──────────────────────────────
        {
            "router": _agent_factory_commands_router,
            "prefix": "/agent-factory/commands",
            "tags": ["Agent Factory — Commands"],
            "auth": True,
            "module": "agent_factory",
            "feature_flag": "agent_factory.commands",
        },
        {
            "router": _agent_factory_resources_router,
            "prefix": "/agent-factory/resources",
            "tags": ["Agent Factory — Resources"],
            "auth": True,
            "module": "agent_factory",
            "feature_flag": "agent_factory.resources",
        },
        {
            "router": _agent_factory_swarm_router,
            "prefix": "/agent-factory/swarm",
            "tags": ["Agent Factory — Swarm"],
            "auth": True,
            "module": "agent_factory",
            "feature_flag": "agent_factory.swarm",
        },
        {
            "router": _agent_factory_context_router,
            "prefix": "/agent-factory/context/packets",
            "tags": ["Agent Factory — Context"],
            "auth": True,
            "module": "agent_factory",
        },
        {
            "router": _agent_factory_trust_router,
            "prefix": "/agent-factory/trust",
            "tags": ["Agent Factory — Trust Boundary"],
            "auth": True,
            "module": "agent_factory",
            "feature_flag": "agent_factory.trust",
        },
        {
            "router": _agent_factory_memory_router,
            "prefix": "/agent-factory/memory",
            "tags": ["Agent Factory — Memory"],
            "auth": True,
            "module": "agent_factory",
        },
        {
            "router": _agent_factory_timeline_router,
            "prefix": "/agent-factory/timeline",
            "tags": ["Agent Factory — Timeline"],
            "auth": True,
            "module": "agent_factory",
        },
        {
            "router": _agent_factory_artifacts_router,
            "prefix": "/agent-factory/artifacts",
            "tags": ["Agent Factory — Artifacts"],
            "auth": True,
            "module": "agent_factory",
        },
        {
            "router": _agent_factory_workspaces_router,
            "prefix": "/agent-factory/workspaces",
            "tags": ["Agent Factory — Workspaces"],
            "auth": True,
            "module": "agent_factory",
        },
        {
            "router": _agent_factory_verification_router,
            "prefix": "/agent-factory/verification",
            "tags": ["Agent Factory — Verification"],
            "auth": True,
            "module": "agent_factory",
        },
        {
            "router": _agent_factory_permission_grants_router,
            "prefix": "/agent-factory/permission-grants",
            "tags": ["Agent Factory — Permission Grants"],
            "auth": True,
            "module": "agent_factory",
        },
        {
            "router": _agent_factory_rigs_router,
            "prefix": "/agent-factory/rigs",
            "tags": ["Agent Factory — Rigs"],
            "auth": True,
            "module": "agent_factory",
            "feature_flag": "agent_factory.rigs",
        },
        {
            "router": _agent_factory_teams_router,
            "prefix": "/agent-factory/teams",
            "tags": ["Agent Factory — Teams"],
            "auth": True,
            "module": "agent_factory",
            "feature_flag": "agent_factory.teams",
        },
        {
            "router": _agent_factory_orchestration_router,
            "prefix": "/agent-factory/orchestration",
            "tags": ["Agent Factory — Orchestration"],
            "auth": True,
            "module": "agent_factory",
            "feature_flag": "agent_factory.orchestration",
        },
        # ── DAW ────────────────────────────────────────────────────
        {
            "router": _daw_router,
            "prefix": "/daw",
            "tags": ["DAW"],
            "auth": True,
            "module": "daw",
        },
        # ── Sync ───────────────────────────────────────────────────
        {
            "router": _sync_router,
            "prefix": "/sync",
            "tags": ["Sync"],
            "auth": True,
            "module": "sync",
        },
        # ── Knowledge Engine (heavyweight — registered after observability) ──
        {
            "router": _knowledge_router,
            "prefix": "",
            "tags": ["Knowledge Engine"],
            "auth": True,
            "module": "knowledge",
        },
        # ── Knowledge Engine Core (entities, claims, commits, branches, snapshots) ──
        {
            "router": _knowledge_engine_router,
            "prefix": "/knowledge-engine",
            "tags": ["Knowledge Engine Core"],
            "auth": True,
            "module": "knowledge_engine",
        },
        # ── Knowledge World Model (F1 entity/fact ledger) ──
        {
            "router": _world_model_router,
            "prefix": "",
            "tags": ["Knowledge World Model"],
            "auth": True,
            "module": "knowledge",
        },
        # ── Knowledge Alerts ──
        {
            "router": _alerts_router,
            "prefix": "",
            "tags": ["Knowledge Alerts"],
            "auth": True,
            "module": "knowledge_engine",
        },
        # ── Nexus Context Acquisition (Cluster 4) ──
        {
            "router": _context_acquisition_router,
            "prefix": "",
            "tags": ["Nexus Context Acquisition"],
            "auth": True,
            "module": "knowledge_engine",
        },
        # ── Nexus Knowledge Compiler (Cluster 1) ──
        {
            "router": _compiler_router,
            "prefix": "",
            "tags": ["Nexus Knowledge Compiler"],
            "auth": True,
            "module": "knowledge_engine",
        },
        # ── Nexus Communities / Global Understanding (Cluster 3) ──
        {
            "router": _communities_router,
            "prefix": "",
            "tags": ["Nexus Communities"],
            "auth": True,
            "module": "knowledge_engine",
        },
        # ── Knowledge Ontology (F2 type trust boundary) ──
        {
            "router": _ontology_router,
            "prefix": "",
            "tags": ["Knowledge Ontology"],
            "auth": True,
            "module": "knowledge",
        },
        {
            "router": _governance_router,
            "prefix": "/governance",
            "tags": ["Agent Governance"],
            "auth": True,
            "module": "governance",
        },
        {
            "router": _obs_admin_router,
            "prefix": "",
            "tags": ["Observability Admin"],
            "auth": True,
            "module": "observability",
        },
        # ── RAG Contracts v1 (RAG-P0-002; schema publish visible, validate/* 404 while OFF) ──
        {
            "router": _rag_contracts_router,
            "prefix": "",
            "tags": ["RAG Contracts"],
            "auth": True,
            "module": "rag",
        },
        # ── Model Loader Capabilities (RAG-P1-005; status visible, instance routes 404 while OFF) ──
        {
            "router": _model_loader_capabilities_router,
            "prefix": "",
            "tags": ["Model Loader Capabilities"],
            "auth": True,
            "module": "model_loader",
        },
        # ── Model Loader lifecycle (RAG-P1-004; status/GETs visible, mutations 404 while OFF) ──
        {
            "router": _model_loader_router,
            "prefix": "",
            "tags": ["Model Loader"],
            "auth": True,
            "module": "model_loader",
        },
        {
            "router": _docs_router,
            "prefix": "",
            "tags": ["Documentation"],
            "auth": True,
            "module": "docs",
        },
        # ── Knowledge Hub ──────────────────────────────────────────
        *_knowledge_hub_entries(api_prefix),
        # ── Agentic RBAC ───────────────────────────────────────────
        {
            "router": _authz_router,
            "prefix": "/authz",
            "tags": ["Authorization — Agentic RBAC"],
            "auth": True,
            "module": "authorization",
        },
        # ── RBAC ───────────────────────────────────────────────────
        {
            "router": _rbac_router,
            "prefix": "/rbac",
            "tags": ["RBAC"],
            "auth": True,
            "module": "rbac",
        },
        # ── Team ───────────────────────────────────────────────────
        {
            "router": _team_router,
            "prefix": "",
            "tags": ["Team"],
            "auth": True,
            "module": "team",
        },
        # ── Reporting (Universal Reporting Platform) ───────────────
        {
            "router": _reporting_router,
            "prefix": "/reporting",
            "tags": ["Reporting"],
            "auth": True,
            "module": "reporting",
        },
        # ── HITL Policy Builder ────────────────────────────────────
        {
            "router": _hitl_router,
            "prefix": "/hitl",
            "tags": ["HITL - Policy Builder"],
            "auth": True,
            "module": "hitl",
        },
        # ── Verification (COGR staged model-output verification) ──
        {
            "router": _verification_router,
            "prefix": "",
            "tags": ["Verification"],
            "auth": True,
            "module": "verification",
        },
        # ── Writing Studio ───────────────────────────────────────────
        {
            "router": _writing_router,
            "prefix": "/writing",
            "tags": ["Writing Studio"],
            "auth": True,
            "module": "writing",
        },
        # ── Messaging Gateway ──────────────────────────────────────────
        {
            "router": _messaging_router,
            "prefix": "/messaging",
            "tags": ["Messaging Gateway"],
            "auth": True,
            "module": "messaging",
        },
        # ── Evolver ─────────────────────────────────────────────────
        {
            "router": _evolver_router,
            "prefix": "/evolver",
            "tags": ["Evolver — GEP/ATP"],
            "auth": True,
            "module": "evolver",
        },
        # ── Document Vault ──────────────────────────────────────────
        {
            "router": _document_vault_router,
            "prefix": "",
            "tags": ["Document Vault"],
            "auth": True,
            "module": "document_vault",
        },
        # ── Document Creator ──────────────────────────────────────────
        {
            "router": _document_creator_router,
            "prefix": "",
            "tags": ["Document Creator"],
            "auth": True,
            "module": "document_creator",
        },
        # ── Control Center ─────────────────────────────────────────
        {
            "router": _control_center_router,
            "prefix": "",
            "tags": ["Control Center"],
            "auth": True,
            "module": "control_center",
        },
        # ── Admin Database ─────────────────────────────────────────
        {
            "router": _admin_db_router,
            "prefix": "",
            "tags": ["Admin Database"],
            "auth": True,
            "module": "admin_db",
        },
        # ── Multi-Source ETL ────────────────────────────────────────
        {
            "router": _etl_router,
            "prefix": "/etl",
            "tags": ["Multi-Source ETL"],
            "auth": True,
            "module": "multi_source_etl",
        },
        # ── Database Connections ─────────────────────────────────────
        {
            "router": _database_connections_router,
            "prefix": "/databases",
            "tags": ["Database Connections"],
            "auth": True,
            "module": "db_studio",
        },
        # ── Query Workbench ───────────────────────────────────────────
        {
            "router": _query_workbench_router,
            "prefix": "/query-workbench",
            "tags": ["Query Workbench"],
            "auth": True,
            "module": "db_studio",
        },
        # ── Schema Browser ──────────────────────────────────────────────
        {
            "router": _schema_browser_router,
            "prefix": "/schema-browser",
            "tags": ["Schema Browser"],
            "auth": True,
            "module": "db_studio",
        },
        # ── Data Browser ─────────────────────────────────────────────────
        {
            "router": _data_browser_router,
            "prefix": "/data-browser",
            "tags": ["Data Browser"],
            "auth": True,
            "module": "db_studio",
        },
        # ── Visual Database Designers ────────────────────────────────────
        {
            "router": _visual_designers_router,
            "prefix": "/designers",
            "tags": ["Visual Database Designers"],
            "auth": True,
            "module": "db_studio",
        },
        # ── AI Database Copilot ───────────────────────────────────────────
        {
            "router": _ai_copilot_router,
            "prefix": "/ai",
            "tags": ["AI Database Copilot"],
            "auth": True,
            "module": "db_studio",
        },
        # ── Universal Query Execution Engine ───────────────────────────────
        {
            "router": _query_execution_router,
            "prefix": "/execution",
            "tags": ["Universal Query Execution Engine"],
            "auth": True,
            "module": "db_studio",
        },
        # ── Connector SDK & Driver Framework ────────────────────────────────
        {
            "router": _connector_sdk_router,
            "prefix": "/connector-sdk",
            "tags": ["Connector SDK & Driver Framework"],
            "auth": True,
            "module": "db_studio",
        },
        # ── Capability Registry & Database Abstraction Layer ─────────────────
        {
            "router": _capability_registry_router,
            "prefix": "/capabilities",
            "tags": ["Capability Registry & DAL"],
            "auth": True,
            "module": "db_studio",
        },
        # ── Database Administration Center ─────────────────────────────────
        {
            "router": _administration_router,
            "prefix": "/admin",
            "tags": ["Database Administration Center"],
            "auth": True,
            "module": "db_studio",
        },
        # ── Performance Profiler & Query Optimizer ──────────────────────────
        {
            "router": _performance_router,
            "prefix": "/performance",
            "tags": ["Performance Profiler & Query Optimizer"],
            "auth": True,
            "module": "db_studio",
        },
        # ── Backup, Restore & Snapshot Manager ───────────────────────────────
        {
            "router": _backup_router,
            "prefix": "/backup",
            "tags": ["Backup, Restore & Snapshot Manager"],
            "auth": True,
            "module": "db_studio",
        },
        # ── Migration & Schema Versioning ─────────────────────────────────────
        {
            "router": _migration_router,
            "prefix": "/migrations",
            "tags": ["Migration & Schema Versioning"],
            "auth": True,
            "module": "db_studio",
        },
        # ── Import, Export & Data Exchange ─────────────────────────────────────
        {
            "router": _data_exchange_router,
            "prefix": "/data-exchange",
            "tags": ["Import, Export & Data Exchange"],
            "auth": True,
            "module": "db_studio",
        },
        # ── ETL/ELT/Reverse ETL Platform ────────────────────────────────────────
        {
            "router": _etl_platform_router,
            "prefix": "/etl",
            "tags": ["ETL/ELT/Reverse ETL Platform"],
            "auth": True,
            "module": "db_studio",
        },
        # ── Data Quality & Profiling ────────────────────────────────────────────────
        {
            "router": _data_quality_router,
            "prefix": "/data-quality",
            "tags": ["Data Quality & Profiling"],
            "auth": True,
            "module": "db_studio",
        },
        # ── Monitoring & Observability ─────────────────────────────────────────────────
        {
            "router": _observability_router,
            "prefix": "/observability",
            "tags": ["Monitoring & Observability"],
            "auth": True,
            "module": "db_studio",
        },
        {
            "router": _logs_router,
            "prefix": "/logs",
            "tags": ["Logs"],
            "auth": True,
            "module": "observability",
            "feature_flag": "observability.logs_enabled",
        },
        {
            "router": _monitoring_router,
            "prefix": "/monitoring",
            "tags": ["Monitoring"],
            "auth": True,
            "module": "monitoring",
            "feature_flag": "observability.api_enabled",
        },
        # ── Security, Auth & Secret Management ──────────────────────────────────────────
        {
            "router": _security_router,
            "prefix": "/security",
            "tags": ["Security, Auth & Secret Management"],
            "auth": True,
            "module": "security",
        },
        # ── Security Audit Events, DLP & Compliance ──────────────────────────────────────
        {
            "router": _security_audit_router,
            "prefix": "/security",
            "tags": ["Security Audit"],
            "auth": True,
            "module": "db_studio",
        },
        # ── Collaboration (standalone module) ──────────────────────────────────────────
        # Agent-to-agent messaging, shared blackboard, peer consultation, consensus
        # voting and disagreement resolution. All logic in common_lib.modules.collaboration;
        # this router is thin transport only. Fail-closed by COLLABORATION_ENABLED.
        {
            "router": _collaboration_router,
            "prefix": "/collaboration",
            "tags": ["Collaboration"],
            "auth": True,
            "module": "collaboration",
            "feature_flag": "collaboration.enabled",
        },
        # ── RBAC, Teams & Collaboration (db_studio) ─────────────────────────────────────
        {
            "router": _db_studio_collaboration_router,
            "prefix": "/collaboration",
            "tags": ["RBAC, Teams & Collaboration"],
            "auth": True,
            "module": "db_studio",
        },
        # ── Notebook & Interactive Workspace ─────────────────────────────────────────────
        {
            "router": _notebook_router,
            "prefix": "/notebooks",
            "tags": ["Notebook & Interactive Workspace"],
            "auth": True,
            "module": "db_studio",
        },
        # ── Query History, Snippets & Templates ───────────────────────────────────────────
        {
            "router": _knowledge_library_router,
            "prefix": "/knowledge-library",
            "tags": ["Query History, Snippets & Templates"],
            "auth": True,
            "module": "db_studio",
        },
        # ── Scheduler, Jobs & Automation ───────────────────────────────────────────────────
        {
            "router": _automation_router,
            "prefix": "/automation",
            "tags": ["Scheduler, Jobs & Automation"],
            "auth": True,
            "module": "db_studio",
        },
        # ── Plugin Marketplace & Extension SDK ────────────────────────────────────────────────
        # Namespaced to /plugins/marketplace: the marketplace router claims
        # "/{plugin_id}", which collided head-on with the Plugin System and
        # Plugin Management routers on /plugins. Same shape as the /etl and
        # /security separations — distinct capability, distinct prefix.
        {
            "router": _plugin_marketplace_router,
            "prefix": "/plugins/marketplace",
            "tags": ["Plugin Marketplace & Extension SDK"],
            "auth": True,
            "module": "db_studio",
        },
        # ── Workspace, Projects & Environment Management ────────────────────────────────────────
        {
            "router": _workspace_environment_router,
            "prefix": "/workspaces",
            "tags": ["Workspace, Projects & Environment Management"],
            "auth": True,
            "module": "db_studio",
        },
        # ── Search, Catalog & Data Discovery ────────────────────────────────────────────────────
        {
            "router": _discovery_router,
            "prefix": "",
            "tags": ["Search, Catalog & Data Discovery"],
            "auth": True,
            "module": "db_studio",
        },
        # ── Lineage, Governance & Compliance ────────────────────────────────────────────────────
        {
            "router": _db_studio_governance_router,
            "prefix": "",
            "tags": ["Lineage, Governance & Compliance"],
            "auth": True,
            "module": "db_studio",
        },
        # ── Visualization, Dashboards & Reporting ────────────────────────────────────────────────
        # NOTE: namespaced mount — root-level paths (/dashboards, /usage,
        # /dashboard/stats) collide with the core dashboard module at "".
        # Matches DatabaseStudio DashboardsSection (/api/v1/visualization).
        {
            "router": _visualization_router,
            "prefix": "/visualization",
            "tags": ["Visualization, Dashboards & Reporting"],
            "auth": True,
            "module": "db_studio",
        },
        # ── API Layer, WebSocket & MCP Integration ────────────────────────────────────────────────
        # NOTE: namespaced mount — root-level paths (/mcp-tools, /mcp-resources,
        # /usage, /dashboard) collide with core modules at "". Matches
        # DatabaseStudio APIIntegrationSection (/api/v1/api-integration).
        {
            "router": _api_integration_router,
            "prefix": "/api-integration",
            "tags": ["API Layer, WebSocket & MCP Integration"],
            "auth": True,
            "module": "db_studio",
        },
        # ── Backend Architecture & Folder Structure ────────────────────────────────────────────
        # NOTE: namespaced mount (matches ArchitectureSection:
        # /api/v1/backend-architecture); "" mount shadowed core routes.
        {
            "router": _backend_architecture_router,
            "prefix": "/backend-architecture",
            "tags": ["Backend Architecture & Folder Structure"],
            "auth": True,
            "module": "db_studio",
        },
        # ── Frontend Architecture & Design System ────────────────────────────────────────────
        # NOTE: namespaced mount (matches DesignSystemSection:
        # /api/v1/frontend-design); "" mount shadowed core routes.
        {
            "router": _frontend_design_router,
            "prefix": "/frontend-design",
            "tags": ["Frontend Architecture & Design System"],
            "auth": True,
            "module": "db_studio",
        },
        # ── Unified Entity System (Triggers / Hooks / Rules) ──────────
        {
            "router": _unified_triggers_router,
            "prefix": "",
            "tags": ["Unified Triggers"],
            "auth": True,
            "module": "triggers",
        },
        # Durable cron schedules. Gated at runtime by
        # 'triggers.cron_durable_schedules' (default OFF) — the routes answer 503
        # while the flag is off, so a 200 always means a schedule really persisted.
        {
            "router": _cron_schedules_router,
            "prefix": "",
            "tags": ["Cron Schedules"],
            "auth": True,
            "module": "triggers",
        },
        {
            # NOTE: namespaced mount. This router is ALREADY mounted correctly at
            # "/hooks" above (see the `hooks_router` entry). Mounting the same
            # router again at "" duplicated its collection root at /api/v1/,
            # where it collided with `keys_router` and shadowed
            # `create_hook` behind `create_key`. The "" mount also served no
            # purpose beyond the duplicate: every path it added is already
            # reachable under /hooks.
            "router": _unified_hooks_router,
            "prefix": "/unified-hooks",
            "tags": ["Unified Hooks"],
            "auth": True,
            "module": "hooks",
        },
        {
            "router": _unified_rules_router,
            "prefix": "",
            "tags": ["Unified Rules"],
            "auth": True,
            "module": "rules",
        },
        {
            "router": _unified_interceptors_router,
            "prefix": "",
            "tags": ["Unified Interceptors"],
            "auth": True,
            "module": "interceptors",
        },
        # ── ChatGPT MCP Integration ────────────────────────────────
        {
            "router": _chatgpt_mcp_router,
            "prefix": "",
            "tags": ["ChatGPT MCP Integration"],
            "auth": True,
            "module": "chatgpt_mcp",
        },
        # ── Internet Intelligence Layer (IIL) ──────────────────────────
        {
            "router": _iil_router,
            "prefix": "/iil",
            "tags": ["Internet Intelligence Layer"],
            "auth": True,
            "module": "iil",
        },
        # ── Life Cycle Assessment ────────────────────────────────────
        {
            "router": _life_cycle_assessment_router,
            "prefix": "/life-cycle-assessment",
            "tags": ["Life Cycle Assessment"],
            "auth": True,
            "module": "life_cycle_assessment",
        },
        # ── ETRM (Energy Trading and Risk Management) ──────────────────
        {
            "router": _etrm_router,
            "prefix": "/etrm",
            "tags": ["ETRM"],
            "auth": True,
            "module": "etrm",
        },
        # ── Hospital Management ────────────────────────────────────────
        {
            "router": _hospital_management_router,
            "prefix": "/hospital",
            "tags": ["Hospital Management"],
            "auth": True,
            "module": "hospital_management",
        },
        # ── Stage Workflows (generic, stage = subflow) ──────────────────
        {
            "router": _stage_workflows_router,
            "prefix": "/stage-workflows",
            "tags": ["Stage Workflows"],
            "auth": True,
            "module": "workflows",
        },
        # ── Nexus Studio (Custom GPT Builder) ───────────────────────────
        {
            "router": _studio_router,
            "prefix": "",
            "tags": ["Nexus Studio"],
            "auth": True,
            "module": "gpt_builder",
        },
        # ── Project Management ───────────────────────────
        {
            "router": _project_management_router,
            "prefix": "/pm",
            "tags": ["Project Management"],
            "auth": True,
            "module": "project_management",
        },
        # ── Project Management Requirements Orchestrator ───────────────────────────
        {
            "router": _project_requirements_router,
            "prefix": "/project",
            "tags": ["Project Management — Requirements"],
            "auth": True,
            "module": "project_management",
            "feature_flag": "PROJECT_PLANNING_AI_ORCHESTRATOR",
        },
        # ── Project Management Change Management ───────────────────────────
        {
            "router": _project_change_router,
            "prefix": "/project/change",
            "tags": ["Project Management — Change"],
            "auth": True,
            "module": "project_management",
            "feature_flag": "PROJECT_PLANNING_AI_ORCHESTRATOR",
        },
        # ── Project Management Sprint Execution ───────────────────────────
        {
            "router": _project_sprint_router,
            "prefix": "/project/sprint",
            "tags": ["Project Management — Sprint"],
            "auth": True,
            "module": "project_management",
            "feature_flag": "PROJECT_PLANNING_AI_ORCHESTRATOR",
        },
        # ── Project Management Risk & Issue Register ───────────────────────────
        {
            "router": _project_risk_router,
            "prefix": "/project/risk",
            "tags": ["Project Management — Risk"],
            "auth": True,
            "module": "project_management",
            "feature_flag": "PROJECT_PLANNING_AI_ORCHESTRATOR",
        },
        # ── Secrets Manager ───────────────────────────
        *_secrets_manager_routers(),
        # ── Image Intelligence Platform ───────────────────────────
        {
            "router": _image_processing_router,
            "prefix": "/image-processing",
            "tags": ["Image Intelligence Platform"],
            "auth": True,
            "module": "image_processing",
        },
        # ── Creative Studio (YAML Recipe Workflows) ───────────────────
        {
            "router": _image_processing_creative_studio_router,
            "prefix": "/image-processing/creative-studio",
            "tags": ["Creative Studio"],
            "auth": True,
            "module": "image_processing",
        },
        # ── Dev Mode Image Generation (Direct Host CLI) ──────────────
        {
            "router": _image_processing_dev_mode_router,
            "prefix": "/image-processing/dev-mode",
            "tags": ["Dev Mode Image Generation"],
            "auth": True,
            "module": "image_processing",
        },
        # ── Background Removal (Local ONNX Models) ───────────────────
        {
            "router": _image_processing_background_removal_router,
            "prefix": "/image-processing/background-removal",
            "tags": ["Background Removal"],
            "auth": True,
            "module": "image_processing",
            "feature_flag": "image_processing.background_removal",
        },
        # ── Data Storage ──────────────────────────────────────────
        {
            "router": _data_storage_router,
            "prefix": "/data-storage",
            "tags": ["Data Storage"],
            "auth": True,
            "module": "data_storage",
        },
        # ── Education ────────────────────────────────────────────
        {
            "router": _education_router,
            "prefix": "/education",
            "tags": ["Education"],
            "auth": True,
            "module": "education",
        },
        # ── DB Provisioning ──────────────────────────────────────
        {
            "router": _db_provisioning_router,
            "prefix": "/db-provisioning",
            "tags": ["DB Provisioning"],
            "auth": True,
            "module": "db_provisioning",
        },
        # ── File System ──────────────────────────────────────────
        {
            "router": _file_system_router,
            "prefix": "/file-system",
            "tags": ["File System"],
            "auth": True,
            "module": "file_system",
        },
        # ── Claude-Mem Memory Features (Phases 1-10) ─────────────
        {
            "router": _claude_mem_router,
            "prefix": "",
            "tags": ["Claude-Mem Memory"],
            "auth": True,
            "module": "claude_mem",
        },
        # ── AutoResearch (Autonomous Research Loop) ──────────────
        {
            "router": _autoresearch_router,
            "prefix": "",
            "tags": ["AutoResearch"],
            "auth": True,
            "module": "knowledge_engine",
        },
        # ── Response Templates (CRUD for MD templates) ──────────
        {
            "router": _response_templates_router,
            "prefix": "",
            "tags": ["Response Templates"],
            "auth": True,
            "module": "orchestration",
        },
        # ── Section Library (reusable sections for template composition) ──
        {
            "router": _section_library_router,
            "prefix": "",
            "tags": ["Section Library"],
            "auth": True,
            "module": "orchestration",
        },
        # ── Background Tasks (long-running process management) ──
        {
            "router": _background_tasks_router,
            "prefix": "",
            "tags": ["Background Tasks"],
            "auth": True,
            "module": "system",
        },
        # ── Universal Task Runner (platform execution substrate) ──
        {
            "router": _task_runner_router,
            "prefix": "",
            "tags": ["Universal Task Runner"],
            "auth": True,
            "module": "system",
        },
        # ── Agent Behaviour (traits, strategies, policies, budgets, etc.) ──
        {
            "router": _behaviour_router,
            "prefix": "/orchestration",
            "tags": ["Agent Behaviour"],
            "auth": True,
            "module": "behaviour",
        },
        # ── AI Gateway (universal LLM proxy with 300+ providers) ──
        {
            "router": _ai_gateway_router,
            "prefix": "",
            "tags": ["AI Gateway"],
            "auth": True,
            "module": "ai_gateway",
        },
        # ── Platform Controls (Universal control plane) ──
        # platform_controls — Phase 0 skeleton. Unauthenticated /health
        # only; every later-phase endpoint added here requires a JWT
        # bearer (and admin / audit endpoints also need the matching
        # RBAC scope). See common_lib/modules/platform_controls/docs/14_observability_security.md §3.
        {
            "router": _platform_controls_router,
            "prefix": "/platform-controls",
            "tags": ["Platform Controls"],
            "auth": False,  # the /health endpoint manages its own auth (none)
            "module": "platform_controls",
        },
        # ── I2W (Instruction-to-Workflow) — Phase 7 ──
        # 55 endpoints (REST + WS) at /api/v1/i2w/. The /health and
        # /metrics endpoints manage their own auth (none / scrape-job
        # only); every other endpoint requires a JWT bearer plus the
        # appropriate RBAC scope (i2w.read | i2w.write | i2w.execute
        # | i2w.training.admin). Per-endpoint auth is enforced by the
        # i2w_deps(...) dependency stack inside each sub-router; the
        # registry auth=False skips the global auth so the unauth'd
        # /health and /metrics endpoints can be served without a JWT.
        # The router is feature-flag gated inside the dependency
        # stack; when the master flag is off every endpoint returns
        # 404. See
        # common_lib/modules/orchestration/instruction_to_workflow/docs/08_api_contract.md
        # for the full contract.
        {
            "router": _i2w_router,
            "prefix": "/i2w",
            "tags": ["Instruction-to-Workflow (I2W)"],
            "auth": False,  # per-endpoint auth via i2w_deps()
            "module": "i2w",
        },
        {
            "router": _layouts_router,
            "prefix": "/layouts",
            "tags": ["Layouts"],
            "auth": True,
        },
        # ── Cognitive Runtime (COGR execution runtime) ──
        {
            "router": _cognitive_runtime_router,
            "prefix": "/cognitive",
            "tags": ["Cognitive Runtime"],
            "auth": True,
            "module": "cognitive_runtime",
        },
        # ── Auto-Ontology (Semantic Layer over SQL Sources) ───────────────
        # Feature-flag gated: AUTO_ONTOLOGY_ENABLED (master) + sub-flags
        # AUTO_ONTOLOGY_INGESTION / AUTO_ONTOLOGY_QA / AUTO_ONTOLOGY_MCP / AUTO_ONTOLOGY_UI
        {
            "router": _auto_ontology_router,
            "prefix": "/auto-ontology",
            "tags": ["Auto-Ontology"],
            "auth": True,
            "module": "auto_ontology",
            "feature_flag": "AUTO_ONTOLOGY_ENABLED",
        },
        # ── Superagent Adaptation Modules (Phases 0-3) ────────────────────
        # Durable side-effect queue (dsh-superagent Effects pattern)
        {
            "router": _effects_router,
            "prefix": "/effects",
            "tags": ["Effects"],
            "auth": True,
            "module": "effects",
            "feature_flag": "EFFECTS_ENABLED",
        },
        # CLI HTTP bridge: POST /api/v1/cli/invoke {node|module+method, args}
        # delegates to common_lib CLIDispatcher/run_cli_invoke. Execution is
        # gated by cli.http.invoke (default OFF) inside the handler, so the
        # router mounts always but refuses work until enabled (G9).
        # Tagged "module": "cli" (bulk-tagging pass): "cli" is deliberately NOT
        # a registered flag namespace, so flag pruning stays inert exactly as
        # before, while load profiles can now prune this surface (it is in no
        # profile). The five ALWAYS_ON_MODULES entries stay untagged on purpose.
        {
            "router": _cli_router,
            "prefix": "/cli",
            "tags": ["CLI"],
            "auth": True,
            "module": "cli",
        },
        # Unified event ingestion: GitHub, Slack, Webhook, CI (dsh-superagent Source/Trigger)
        {
            "router": _event_ingestion_router,
            "prefix": "/event-ingestion",
            "tags": ["Event Ingestion"],
            "auth": True,
            "module": "event_ingestion",
            "feature_flag": "EVENT_INGESTION_ENABLED",
        },
        # Cross-workflow context subscriptions + fan-out (dsh-superagent Subscription)
        {
            "router": _subscriptions_router,
            "prefix": "/subscriptions",
            "tags": ["Subscriptions"],
            "auth": True,
            "module": "subscriptions",
            "feature_flag": "SUBSCRIPTIONS_ENABLED",
        },
        # Gate + Assessment → Mandate issuance (dsh-superagent Eval pattern)
        {
            "router": _request_evaluator_router,
            "prefix": "/request-evaluator",
            "tags": ["Request Evaluator"],
            "auth": True,
            "module": "request_evaluator",
            "feature_flag": "REQUEST_EVALUATOR_ENABLED",
        },
        # Worker slots, DshExecutor, background jobs (dsh-superagent Assignments)
        {
            "router": _assignments_router,
            "prefix": "/assignments",
            "tags": ["Assignments"],
            "auth": True,
            "module": "assignments",
            "feature_flag": "ASSIGNMENTS_ENABLED",
        },
        # ── Failure Intelligence (§16) ──────────────────────────────
        # Thin delegate over common_lib.modules.failure_intelligence.
        # Mounted at /api/v1/failure-intelligence/…; master flag
        # failure_intelligence.enabled is OFF by default (fail-closed).
        {
            "router": _failure_intelligence_router,
            "prefix": "/failure-intelligence",
            "tags": ["Failure Intelligence"],
            "auth": True,
            "module": "failure_intelligence",
            "feature_flag": "failure_intelligence.enabled",
        },
        # Thin `agent_evals`; -> /api/v1/agent-evals; flag OFF; no schema; no dup eval/hitl
        {
            "router": _agent_evals_router,
            "prefix": "/agent-evals",
            "tags": ["Agent Evals"],
            "auth": True,
            "module": "agent_evals",
            "feature_flag": "agent_evals.enabled",
        },
        # Concurrency Management — SSOT §17; -> /api/v1/concurrency-management;
        # flag ``concurrency_management.enabled`` OFF by default; fail-closed.
        {
            "router": _concurrency_management_router,
            "prefix": "/concurrency-management",
            "tags": ["Concurrency Management"],
            "auth": True,
            "module": "concurrency_management",
            "feature_flag": "concurrency_management.enabled",
        },
        # Context Engineering — SSOT §7; -> /api/v1/context-engineering;
        # flag ``context_engineering.enabled`` OFF by default; fail-closed.
        {
            "router": _context_engineering_router,
            "prefix": "/context-engineering",
            "tags": ["Context Engineering"],
            "auth": True,
            "module": "context_engineering",
            "feature_flag": "context_engineering.enabled",
        },
        # Skill Engine — governed skill lifecycle, discovery, extraction, composition.
        # Mounted at /api/v1/skill-engine; flag skill_engine.enabled OFF by default.
        {
            "router": _skill_engine_router,
            "prefix": "/skill-engine",
            "tags": ["Skill Engine"],
            "auth": True,
            "module": "skill_engine",
            "feature_flag": "skill_engine.enabled",
        },
        # Agent Lifecycle — SSOT §5; agent state machine, transitions, reputation.
        # Mounted at /api/v1/agent-lifecycle; flag agent_lifecycle.enabled OFF by default.
        {
            "router": _agent_lifecycle_router,
            "prefix": "/agent-lifecycle",
            "tags": ["Agent Lifecycle"],
            "auth": True,
            "module": "agent_lifecycle",
            "feature_flag": "agent_lifecycle.enabled",
        },
        # ── Resource Forecasting (SSOT §8 Resource Mgmt) ──────────────
        # Thin delegate over common_lib.modules.resource_forecasting.
        # Mounted at /api/v1/resource-forecasting; master flag
        # resource_forecasting.enabled is OFF by default (fail-closed).
        {
            "router": _resource_forecasting_router,
            "prefix": "/resource-forecasting",
            "tags": ["Resource Forecasting"],
            "auth": True,
            "module": "resource_forecasting",
            "feature_flag": "resource_forecasting.enabled",
        },
    ]

    orig_lifespan = getattr(app.router, "lifespan_context", None)

    # Load-time feature-flag pruning: a router whose module is explicitly disabled
    # is never mounted (no routes, no OpenAPI paths). Fail-open — on any error the
    # full list is mounted, because an unpruned surface is recoverable and a
    # missing one is not.
    try:
        active_definitions = prune_router_definitions(ROUTER_DEFINITIONS)
    except Exception:  # pragma: no cover - defensive
        logger.warning(
            "Router pruning failed — mounting all %d routers (fail-open)",
            len(ROUTER_DEFINITIONS),
            exc_info=True,
        )
        active_definitions = ROUTER_DEFINITIONS

    # Remember the unpruned list on the app so a runtime feature-flag change can
    # re-evaluate it and hot-mount what became enabled (see app/core/router_hot_mount.py).
    remember_definitions(app, ROUTER_DEFINITIONS)
    remember_mount_context(app, api_prefix, global_deps)

    # Identify always-on entries (no module/feature_flag = never pruned)
    # These must be mounted synchronously for basic platform functionality.
    #
    # Pruned entries (disabled flag OR disallowed by the active load profile)
    # are excluded from BOTH lists: they must not mount now and must not be
    # handed to LazyMountMiddleware, which mounts on first matching request.
    # They stay reachable for a later flag toggle via the remembered unpruned
    # registry (remember_definitions above) — reconcile_router_mounts still
    # re-checks is_router_enabled, so a profile-pruned entry stays unmounted
    # until the profile itself changes via restart.
    pruned_ids = {id(e) for e in ROUTER_DEFINITIONS} - {
        id(e) for e in active_definitions
    }
    always_on_entries = []
    deferred_entries = []
    for entry in ROUTER_DEFINITIONS:
        if id(entry) in pruned_ids:
            continue
        has_module = bool(entry.get("module"))
        has_feature_flag = bool(entry.get("feature_flag"))
        if has_module or has_feature_flag:
            deferred_entries.append(entry)
        else:
            always_on_entries.append(entry)
    if pruned_ids:
        logger.info(
            "Router pruning: %d entr%s excluded from mount/deferred lists "
            "(disabled flag or load profile); %d always-on, %d deferred",
            len(pruned_ids),
            "y" if len(pruned_ids) == 1 else "ies",
            len(always_on_entries),
            len(deferred_entries),
        )

    # If sync_only, only mount always-on entries and return deferred for background mounting
    if sync_only:
        entries_to_mount = always_on_entries
        deferred_for_background = deferred_entries
    else:
        # Mount by position in the *unpruned* list so the idempotency key matches the one
        # `reconcile_router_mounts` derives later. Identity (not equality) marks membership:
        # `in` on a dict list is an O(n^2) deep compare and two distinct entries could compare
        # equal.
        active_ids = {id(e) for e in active_definitions}
        entries_to_mount = [e for e in ROUTER_DEFINITIONS if id(e) in active_ids]
        deferred_for_background = []

    # Mount selected entries
    for position, entry in enumerate(ROUTER_DEFINITIONS):
        if entry not in entries_to_mount:
            continue
        mount_router_entry(
            app, entry, api_prefix, global_deps, live=False, position=position
        )

    # FastAPI wraps `app.router.lifespan_context` on every `include_router`, creating a 225-level
    # deep nested `_merge_lifespan_context` generator chain even though sub-routers only have a
    # default no-op `_DefaultLifespan`. When any startup exception occurs, Python unwinds all 225 frames,
    # spamming ~500 lines of `merged_lifespan` in the traceback and hiding the real error.
    # Sub-routers in this platform do not define custom lifespans, so preserve top-level app lifespan directly.
    if orig_lifespan is not None:
        app.router.lifespan_context = orig_lifespan

    logger.info(
        "Startup: Registered %d routers via declarative registry (P2-1) [sync_only=%s]",
        len(entries_to_mount),
        sync_only,
    )

    return deferred_for_background


def register_routers_background(
    app: FastAPI,
    api_prefix: str,
    global_deps: List[Any],
    deferred_entries: list,
) -> None:
    """Register deferred routers for on-demand mounting.

    This runs from the post-bind orchestrator. It no longer mounts
    everything: ``LazyMountMiddleware`` (app/core/lazy_mount.py) hot-mounts
    an entry the first time a request matches its prefix. Deferred routers
    therefore stay unloaded unless something actually calls their routes —
    main APIs load at startup, modules load when demanded (ram + startup
    time optimization).
    """
    if not deferred_entries:
        logger.info("Background router registration: no deferred entries")
        return

    logger.info(
        "Background: %d deferred routers registered for on-demand mount "
        "(LazyMountMiddleware) — nothing mounts at startup",
        len(deferred_entries),
    )


__all__ = ["register_routers", "ROUTER_DEFINITIONS", "prune_router_definitions"]
