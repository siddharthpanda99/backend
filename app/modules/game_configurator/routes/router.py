"""Game Configurator Routes — thin HTTP transport (rule 07).

Mounted at prefix ``/game-configurator`` by ``ROUTER_DEFINITIONS``
(effective path ``/api/v1/game-configurator``), feature flag
``GAME_CONFIGURATOR_ENABLED``, profile module ``game_configurator``.
Every handler parses input, calls ONE ``ConfiguratorService``
method, and shapes output — no business logic, no DB access here.
Typed service exceptions are translated at this boundary (rule 10):
NotFound -> 404, SchemaValidation -> 422 (field-named errors list for
mechanic config params), Validation -> 400, FeatureDisabled -> 503,
ConfiguratorError -> 500, with body ``detail={message, details}``.

Mechanic defs are synced @node machinery (node_type="game_mechanic"):
GET /mechanics serves their full documentation surface (description +
input_schema config contract + examples); there are no per-mechanic
config files. The pre-amendment bindings list moved from
GET /mechanics to GET /mechanic-attachments (POST /mechanics kept).
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, HTTPException, Query

from common_lib.modules.game_configurator.config import get_settings
from common_lib.modules.game_configurator.exceptions import (
    ConfiguratorError,
    ConfiguratorFeatureDisabledError,
    ConfiguratorNotFoundError,
    ConfiguratorSchemaValidationError,
    ConfiguratorValidationError,
)
from common_lib.modules.game_configurator.schemas import (
    GcAgentDefUpsert,
    GcAgentMemoryRecord,
    GcArtifactUpsert,
    GcAttachmentUpsert,
    GcDialogueTreeUpsert,
    GcEntityUpsert,
    GcHistoryRecord,
    GcLoreUpsert,
    GcMechanicAssistRequest,
    GcMechanicAttachUpsert,
    GcMechanicConfigPut,
    GcMechanicPreviewRequest,
    GcProfileUpsert,
    GcPromptCreate,
    GcPromptDuplicateRequest,
    GcPromptRenderRequest,
    GcPromptSeedRequest,
    GcQuestTriggerUpsert,
    GcQuestUpsert,
    GcRelationshipUpsert,
    GcSaveEnvelopeUpsert,
    GcSkillTreeUpsert,
)
from common_lib.modules.game_configurator.service import ConfiguratorService

logger = logging.getLogger(__name__)

router = APIRouter()

_SERVICE: ConfiguratorService | None = None


def _service() -> ConfiguratorService:
    global _SERVICE
    if _SERVICE is None:
        _SERVICE = ConfiguratorService(get_settings().db_url)
    return _SERVICE


def _raise(exc: ConfiguratorError) -> Any:
    detail = {"message": exc.message, "details": exc.details}
    if isinstance(exc, ConfiguratorNotFoundError):
        raise HTTPException(status_code=404, detail=detail) from exc
    if isinstance(exc, ConfiguratorSchemaValidationError):
        # Subclass of ValidationError — must be checked first (422)
        raise HTTPException(status_code=422, detail=detail) from exc
    if isinstance(exc, ConfiguratorValidationError):
        raise HTTPException(status_code=400, detail=detail) from exc
    if isinstance(exc, ConfiguratorFeatureDisabledError):
        raise HTTPException(status_code=503, detail=detail) from exc
    raise HTTPException(status_code=500, detail=detail) from exc


def _call(fn: Any, *args: Any, **kwargs: Any) -> Any:
    try:
        return fn(*args, **kwargs)
    except ConfiguratorError as exc:
        return _raise(exc)


@router.get("/health")
async def health() -> Any:
    """Health snapshot (always available, never flag-gated)."""
    return _call(_service().health)


# ----------------------------------------------------------------------
# Entities
# ----------------------------------------------------------------------


@router.post("/entities")
async def upsert_entity(body: GcEntityUpsert) -> Any:
    """Create-or-replace one entity."""
    return _call(_service().upsert_entity, body.model_dump())


@router.get("/entities")
async def list_entities(
    kind: str | None = Query(default=None),
    region_id: str | None = Query(default=None),
) -> Any:
    """List entities, optionally filtered by kind/region."""
    return _call(_service().list_entities, kind=kind, region_id=region_id)


@router.get("/entities/{entity_id}")
async def get_entity(entity_id: str) -> Any:
    """Fetch one entity (404 typed when missing)."""
    return _call(_service().get_entity, entity_id)


@router.delete("/entities/{entity_id}")
async def delete_entity(entity_id: str) -> Any:
    """Delete one entity."""
    return _call(_service().delete_entity, entity_id)


# ----------------------------------------------------------------------
# Profiles
# ----------------------------------------------------------------------


@router.post("/profiles")
async def save_profile(body: GcProfileUpsert) -> Any:
    """Save an entity profile (auto-incremented version by default)."""
    return _call(
        _service().save_profile, body.entity_key, body.profile, version=body.version
    )


@router.get("/profiles/{entity_key}")
async def get_profile(entity_key: str) -> Any:
    """Fetch one entity profile (404 typed when missing)."""
    return _call(_service().get_profile, entity_key)


@router.delete("/profiles/{entity_key}")
async def delete_profile(entity_key: str) -> Any:
    """Delete one entity profile."""
    return _call(_service().delete_profile, entity_key)


# ----------------------------------------------------------------------
# Attachments
# ----------------------------------------------------------------------


@router.post("/attachments")
async def attach(body: GcAttachmentUpsert) -> Any:
    """Attach (or replace) one metadata blob on an entity."""
    return _call(_service().attach, body.entity_key, body.attach_kind, body.payload)


@router.get("/attachments")
async def list_attachments(
    entity_key: str | None = Query(default=None),
    attach_kind: str | None = Query(default=None),
) -> Any:
    """List attachments, optionally filtered."""
    return _call(
        _service().list_attachments, entity_key=entity_key, attach_kind=attach_kind
    )


@router.delete("/attachments/{entity_key}/{attach_kind}")
async def detach(entity_key: str, attach_kind: str) -> Any:
    """Remove one attachment."""
    return _call(_service().detach, entity_key, attach_kind)


# ----------------------------------------------------------------------
# Skill trees
# ----------------------------------------------------------------------


@router.post("/skills")
async def save_skill_tree(body: GcSkillTreeUpsert) -> Any:
    """Save (or replace) one skill tree."""
    return _call(_service().save_skill_tree, body.owner_key, body.skill_id, body.tree)


@router.get("/skills")
async def list_skill_trees(
    owner_key: str | None = Query(default=None),
) -> Any:
    """List skill trees, optionally filtered by owner."""
    return _call(_service().list_skill_trees, owner_key=owner_key)


@router.get("/skills/{owner_key}/{skill_id}")
async def get_skill_tree(owner_key: str, skill_id: str) -> Any:
    """Fetch one skill tree (404 typed when missing)."""
    return _call(_service().get_skill_tree, owner_key, skill_id)


@router.delete("/skills/{owner_key}/{skill_id}")
async def delete_skill_tree(owner_key: str, skill_id: str) -> Any:
    """Delete one skill tree."""
    return _call(_service().delete_skill_tree, owner_key, skill_id)


# ----------------------------------------------------------------------
# Lore
# ----------------------------------------------------------------------


@router.post("/lore")
async def upsert_lore(body: GcLoreUpsert) -> Any:
    """Create-or-replace one lore entry (id minted when omitted)."""
    return _call(_service().upsert_lore, body.model_dump())


@router.get("/lore")
async def list_lore(tag: str | None = Query(default=None)) -> Any:
    """List lore entries, optionally filtered by tag."""
    return _call(_service().list_lore, tag=tag)


@router.get("/lore/{lore_id}")
async def get_lore(lore_id: str) -> Any:
    """Fetch one lore entry (404 typed when missing)."""
    return _call(_service().get_lore, lore_id)


@router.delete("/lore/{lore_id}")
async def delete_lore(lore_id: str) -> Any:
    """Delete one lore entry."""
    return _call(_service().delete_lore, lore_id)


# ----------------------------------------------------------------------
# Dialogue trees
# ----------------------------------------------------------------------


@router.post("/dialogues")
async def upsert_dialogue_tree(body: GcDialogueTreeUpsert) -> Any:
    """Create-or-replace one dialogue tree (id minted when omitted)."""
    return _call(_service().upsert_dialogue_tree, body.model_dump())


@router.get("/dialogues")
async def list_dialogue_trees(
    npc_role: str | None = Query(default=None),
) -> Any:
    """List dialogue trees, optionally filtered by NPC role."""
    return _call(_service().list_dialogue_trees, npc_role=npc_role)


@router.get("/dialogues/{tree_id}")
async def get_dialogue_tree(tree_id: str) -> Any:
    """Fetch one dialogue tree (404 typed when missing)."""
    return _call(_service().get_dialogue_tree, tree_id)


@router.delete("/dialogues/{tree_id}")
async def delete_dialogue_tree(tree_id: str) -> Any:
    """Delete one dialogue tree."""
    return _call(_service().delete_dialogue_tree, tree_id)


# ----------------------------------------------------------------------
# Quests & triggers
# ----------------------------------------------------------------------


@router.post("/quests")
async def upsert_quest(body: GcQuestUpsert) -> Any:
    """Create-or-replace one quest (id minted when omitted)."""
    return _call(_service().upsert_quest, body.model_dump())


@router.get("/quests")
async def list_quests() -> Any:
    """List all quests."""
    return _call(_service().list_quests)


@router.get("/quests/{quest_id}")
async def get_quest(quest_id: str) -> Any:
    """Fetch one quest (404 typed when missing)."""
    return _call(_service().get_quest, quest_id)


@router.delete("/quests/{quest_id}")
async def delete_quest(quest_id: str) -> Any:
    """Delete one quest."""
    return _call(_service().delete_quest, quest_id)


@router.post("/triggers")
async def upsert_trigger(body: GcQuestTriggerUpsert) -> Any:
    """Create-or-replace one quest trigger (id minted when omitted)."""
    return _call(_service().upsert_trigger, body.model_dump())


@router.get("/triggers")
async def list_triggers(
    entity_key: str | None = Query(default=None),
) -> Any:
    """List triggers, optionally filtered by bound entity."""
    return _call(_service().list_triggers, entity_key=entity_key)


@router.get("/triggers/{trigger_id}")
async def get_trigger(trigger_id: str) -> Any:
    """Fetch one trigger (404 typed when missing)."""
    return _call(_service().get_trigger, trigger_id)


@router.delete("/triggers/{trigger_id}")
async def delete_trigger(trigger_id: str) -> Any:
    """Delete one quest trigger."""
    return _call(_service().delete_trigger, trigger_id)


# ----------------------------------------------------------------------
# Artifacts
# ----------------------------------------------------------------------


@router.post("/artifacts")
async def upsert_artifact(body: GcArtifactUpsert) -> Any:
    """Create-or-replace one artifact (id minted when omitted)."""
    return _call(_service().upsert_artifact, body.model_dump())


@router.get("/artifacts")
async def list_artifacts(
    kind: str | None = Query(default=None),
    rarity: str | None = Query(default=None),
) -> Any:
    """List artifacts, optionally filtered by kind/rarity."""
    return _call(_service().list_artifacts, kind=kind, rarity=rarity)


@router.get("/artifacts/{artifact_id}")
async def get_artifact(artifact_id: str) -> Any:
    """Fetch one artifact (404 typed when missing)."""
    return _call(_service().get_artifact, artifact_id)


@router.delete("/artifacts/{artifact_id}")
async def delete_artifact(artifact_id: str) -> Any:
    """Delete one artifact."""
    return _call(_service().delete_artifact, artifact_id)


# ----------------------------------------------------------------------
# Relationships & mechanics
# ----------------------------------------------------------------------


@router.post("/relationships")
async def upsert_relationship(body: GcRelationshipUpsert) -> Any:
    """Create-or-replace one relationship edge."""
    return _call(_service().upsert_relationship, body.model_dump())


@router.get("/relationships")
async def list_relationships(
    entity_key: str | None = Query(default=None),
    kind: str | None = Query(default=None),
) -> Any:
    """List relationships (entity_key matches either endpoint)."""
    return _call(_service().list_relationships, entity_key=entity_key, kind=kind)


@router.delete("/relationships")
async def delete_relationship(
    from_key: str = Query(...),
    to_key: str = Query(...),
    kind: str = Query(...),
) -> Any:
    """Delete one relationship edge.

    Query-param keying (``?from_key=&to_key=&kind=``): the edge PK is
    the composite ``(from_key, to_key, kind)`` — same keying as
    ``upsert_relationship``, but a three-segment path would be awkward
    and ambiguous with values containing ``/``.
    """
    return _call(_service().delete_relationship, from_key, to_key, kind)


@router.post("/mechanics")
@router.post("/mechanic-attachments")
async def attach_mechanic(body: GcMechanicAttachUpsert) -> Any:
    """Attach (or replace) one mechanic binding on an entity."""
    return _call(
        _service().attach_mechanic,
        body.entity_key,
        body.mechanic_id,
        body.params,
        enabled=body.enabled,
    )


@router.get("/mechanic-attachments")
async def list_mechanics(
    entity_key: str | None = Query(default=None),
    mechanic_id: str | None = Query(default=None),
) -> Any:
    """List mechanic bindings, optionally filtered.

    (Moved from GET /mechanics by the game_mechanic amendment —
    GET /mechanics now serves synced mechanic DEFS with docs.)
    """
    return _call(
        _service().list_mechanic_attachments,
        entity_key=entity_key,
        mechanic_id=mechanic_id,
    )


@router.post("/mechanics/sync")
async def sync_mechanics() -> Any:
    """Global re-sync of game_mechanic @node defs from discovery.

    Admin-ish (same router auth as siblings); runs the registry's
    full (profile/flag-pruned) discovery and prunes stale defs.
    """
    return _call(_service().sync_mechanic_defs, prune=True)


@router.get("/mechanics")
async def list_mechanic_defs(
    q: str | None = Query(default=None),
    category: str | None = Query(default=None),
    limit: int = Query(default=50),
    offset: int = Query(default=0),
) -> Any:
    """List synced mechanic defs WITH full docs (description + schemas + examples)."""
    return _call(
        _service().list_mechanic_defs,
        q=q,
        category=category,
        limit=limit,
        offset=offset,
    )


@router.get("/mechanics/{mechanic_id}")
async def get_mechanic_def(mechanic_id: str) -> Any:
    """Fetch one mechanic def with full docs (404 typed when missing)."""
    return _call(_service().get_mechanic_def, mechanic_id)


@router.get("/configs")
async def list_mechanic_configs(
    entity_key: str | None = Query(default=None),
    mechanic_id: str | None = Query(default=None),
    limit: int = Query(default=100),
    offset: int = Query(default=0),
) -> Any:
    """List saved mechanic configs (full CRUD read list)."""
    return _call(
        _service().list_mechanic_configs,
        entity_key=entity_key,
        mechanic_id=mechanic_id,
        limit=limit,
        offset=offset,
    )


@router.put("/configs/{entity_key}/{mechanic_id}")
async def put_mechanic_config(
    entity_key: str, mechanic_id: str, body: GcMechanicConfigPut
) -> Any:
    """Set per-entity mechanic overrides, validated against the def schema.

    Unknown/out-of-range params -> 422 with field-named errors. Optional
    variables and logic rules are validated and stored with the config.
    """
    return _call(
        _service().put_mechanic_config,
        entity_key,
        mechanic_id,
        body.params,
        variables=[v.model_dump() for v in body.variables] if body.variables is not None else None,
        logic=[r.model_dump() for r in body.logic] if body.logic is not None else None,
    )


@router.get("/configs/{entity_key}/{mechanic_id}")
async def get_mechanic_config(entity_key: str, mechanic_id: str) -> Any:
    """Read one saved mechanic config with variables and logic."""
    return _call(_service().get_mechanic_config_detail, entity_key, mechanic_id)


@router.get("/configs/{entity_key}")
async def get_mechanic_configs(entity_key: str) -> Any:
    """Merged defaults+overrides for one entity's configured mechanics."""
    return _call(_service().get_mechanic_configs, entity_key)


@router.delete("/configs/{entity_key}/{mechanic_id}")
async def delete_mechanic_config(entity_key: str, mechanic_id: str) -> Any:
    """Delete one per-entity mechanic override (and its variables/logic)."""
    return _call(_service().delete_mechanic_config, entity_key, mechanic_id)


@router.post("/mechanics/{mechanic_id}/preview")
async def preview_mechanic(mechanic_id: str, body: GcMechanicPreviewRequest) -> Any:
    """Apply config variables/logic and execute the real mechanic @node."""
    return _call(
        _service().preview_mechanic,
        mechanic_id,
        body.params,
        variables=[v.model_dump() for v in body.variables],
        logic=[r.model_dump() for r in body.logic],
    )


@router.post("/mechanics/{mechanic_id}/assist")
async def assist_mechanic(mechanic_id: str, body: GcMechanicAssistRequest) -> Any:
    """AI tuning chat turn; returns a validated proposal, never auto-applied."""
    try:
        return await _service().assist_mechanic_tuning(
            mechanic_id,
            body.message,
            entity_key=body.entity_key,
            params=body.params,
            variables=[v.model_dump() for v in body.variables],
            logic=[r.model_dump() for r in body.logic],
        )
    except ConfiguratorError as exc:
        return _raise(exc)


# ----------------------------------------------------------------------
# Save envelopes
# ----------------------------------------------------------------------


@router.post("/saves")
async def save_envelope(body: GcSaveEnvelopeUpsert) -> Any:
    """Write (or replace) one save slot envelope."""
    return _call(
        _service().save_envelope,
        body.slot_id,
        body.envelope,
        playtime_sec=body.playtime_sec,
    )


@router.get("/saves")
async def list_save_slots() -> Any:
    """List save slots (metadata only)."""
    return _call(_service().list_save_slots)


@router.get("/saves/{slot_id}")
async def load_envelope(slot_id: str) -> Any:
    """Load one save slot envelope (404 typed when missing)."""
    return _call(_service().load_envelope, slot_id)


@router.delete("/saves/{slot_id}")
async def delete_save_envelope(slot_id: str) -> Any:
    """Delete one save slot envelope."""
    return _call(_service().delete_save_envelope, slot_id)


# ----------------------------------------------------------------------
# History
# ----------------------------------------------------------------------


@router.post("/history")
async def record_history(body: GcHistoryRecord) -> Any:
    """Append one interaction to history."""
    return _call(
        _service().record_history,
        body.sec,
        body.kind,
        entity_key=body.entity_key,
        label=body.label,
        detail=body.detail,
    )


@router.get("/history")
async def list_history(
    limit: int = Query(default=100),
    kind: str | None = Query(default=None),
    entity_key: str | None = Query(default=None),
    since_sec: float | None = Query(default=None),
) -> Any:
    """List history rows with optional filters."""
    return _call(
        _service().list_history,
        limit=limit,
        kind=kind,
        entity_key=entity_key,
        since_sec=since_sec,
    )


# ----------------------------------------------------------------------
# Agents
# ----------------------------------------------------------------------


@router.post("/agents/defs")
async def upsert_agent_def(body: GcAgentDefUpsert) -> Any:
    """Create-or-replace one static agent definition."""
    return _call(_service().upsert_agent_def, body.model_dump())


@router.get("/agents/defs/{entity_key}")
async def get_agent_def(entity_key: str) -> Any:
    """Fetch one agent definition (404 typed when missing)."""
    return _call(_service().get_agent_def, entity_key)


@router.delete("/agents/defs/{entity_key}")
async def delete_agent_def(entity_key: str) -> Any:
    """Delete one static agent definition."""
    return _call(_service().delete_agent_def, entity_key)


@router.get("/agents/memories/{entity_key}")
async def get_agent_memory(entity_key: str) -> Any:
    """Fetch agent memory (defaults when nothing recorded yet)."""
    return _call(_service().get_agent_memory, entity_key)


@router.post("/agents/memories")
async def record_agent_memory(body: GcAgentMemoryRecord) -> Any:
    """Merge one agent-memory update (kindness/familiarity add, secrets union)."""
    return _call(_service().record_agent_memory, body.entity_key, body.memory)


# ----------------------------------------------------------------------
# Centralized prompt mapping / prompt library (wave 10)
# ----------------------------------------------------------------------


@router.post("/prompts")
async def upsert_prompt_route(body: GcPromptCreate) -> Any:
    """Create-or-replace one prompt entry (template-strict; master demotes rivals)."""
    return _call(_service().upsert_prompt, body.model_dump())


@router.get("/prompts")
async def list_prompts_route(
    system_key: str | None = Query(default=None),
    tool_key: str | None = Query(default=None),
    category: str | None = Query(default=None),
    kind: str | None = Query(default=None),
    q: str | None = Query(default=None),
    enabled: bool | None = Query(default=None),
    include_all_categories: bool = Query(default=False),
) -> Any:
    """List prompts; category omitted (or include_all_categories) = whole library."""
    return _call(
        _service().list_prompts,
        system_key=system_key,
        tool_key=tool_key,
        category=category,
        kind=kind,
        q=q,
        enabled=enabled,
        include_all_categories=include_all_categories,
    )


@router.get("/prompts/master")
async def get_master_prompt_route(
    system: str = Query(...),
    tool: str = Query(...),
) -> Any:
    """Fetch the enabled master prompt for ?system=&tool= (null when unset)."""
    return _call(_service().get_master_prompt, system, tool)


@router.get("/prompts/{prompt_id}")
async def get_prompt_route(prompt_id: str) -> Any:
    """Fetch one prompt entry (404 typed when missing)."""
    return _call(_service().get_prompt, prompt_id)


@router.delete("/prompts/{prompt_id}")
async def delete_prompt_route(prompt_id: str) -> Any:
    """Delete one prompt entry."""
    return _call(_service().delete_prompt, prompt_id)


@router.post("/prompts/{prompt_id}/master")
async def set_master_prompt_route(prompt_id: str) -> Any:
    """Promote one prompt to master for its (system, tool) pair (rivals demoted)."""
    return _call(_service().set_master_prompt, prompt_id)


@router.post("/prompts/{prompt_id}/duplicate")
async def duplicate_prompt_route(prompt_id: str, body: GcPromptDuplicateRequest) -> Any:
    """Copy one prompt entry (new id; kind defaults to library)."""
    return _call(_service().duplicate_prompt, prompt_id, body.model_dump())


@router.post("/prompts/render")
async def render_prompt_route(body: GcPromptRenderRequest) -> Any:
    """Render the master prompt for a pair (404 when no master); missing vars listed."""
    return _call(
        _service().render_prompt,
        body.system_key,
        body.tool_key,
        entity_key=body.entity_key,
        variables=body.variables,
        prompt_ids=body.prompt_ids,
        include_library=body.include_library,
        record=body.record,
    )


@router.post("/prompts/seed-masters")
async def seed_master_prompts_route(body: GcPromptSeedRequest | None = None) -> Any:
    """Idempotently seed the 12 directed master prompts (force replaces)."""
    return _call(
        _service().seed_master_prompts, force=bool(body.force) if body else False
    )


@router.get("/prompt-injections")
async def list_prompt_injections_route(
    system_key: str | None = Query(default=None),
    tool_key: str | None = Query(default=None),
    entity_key: str | None = Query(default=None),
    prompt_id: str | None = Query(default=None),
    limit: int = Query(default=100),
) -> Any:
    """List prompt-injection audit rows, newest first."""
    return _call(
        _service().list_prompt_injections,
        system_key=system_key,
        tool_key=tool_key,
        entity_key=entity_key,
        prompt_id=prompt_id,
        limit=limit,
    )
