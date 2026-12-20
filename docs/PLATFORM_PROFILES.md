# Platform profiles — `PLATFORM_PROFILE` (30 profiles)

Generated from the SSOT `Backend/app/core/profiles.json` — regenerate this table
from that file whenever it changes; do not hand-edit counts here.

## Choosing a profile

**Edit the `PLATFORM_PROFILE` variable in `Backend/clean-start.sh`** (CONFIGURATION
section, one clearly-marked line, default `"none"`). That is THE way to choose a
profile: it controls which backend modules load (routers mounted + `@node`s
advertised) for that server process. Example lines:

```bash
PLATFORM_PROFILE="none"          # all modules (default)
PLATFORM_PROFILE="game"          # game_engine + game_configurator + always-core only
PLATFORM_PROFILE="game,creative" # comma-union of two profiles
```

Secondary override: an exported `PLATFORM_PROFILE` environment variable wins over
the in-script value (automation without editing the file). There is deliberately
no profile CLI flag — the positional `CONFIG_PATH` argument keeps its historical
meaning. Valid values are the 30 names in the table below (`none` = all modules).

`clean-start.sh` validates the value against `profiles.json` before starting any
container or uvicorn: unknown names print the valid list and exit 2 (fail fast),
and the startup banner prints the active profile + resolved module count, read
from the same JSON the Python pruning uses. On the Python side an unknown name is
ignored with a warning (fail-open); all-unknown resolves to `none` (load all).

## How profiles map to modules

- `profiles.json` shape: `{"comment", "alwaysCore": [...], "profiles": {name: null | [specialty...]}}`.
- `"none": null` = **all modules load**. Every other profile lists SPECIALTY modules
  only; its effective set is `alwaysCore ∪ specialty` (comma-unions sum specialties,
  alwaysCore once).
- Module names are real: `ROUTER_DEFINITIONS` `"module"` tags in
  `Backend/app/core/routers.py` and/or top-level dirs under `Backend/app/modules` /
  `common_lib/modules` (167 enumerated). Python: `common_lib.modules.common.profiles`
  loads the JSON (path relative to the module file); `module_pruning` enforces the
  active profile in `resolve_flag_path`/`is_path_enabled`, and `app/core/routers.py`
  prunes entries by their `module` key *before* any router factory (loader import)
  runs — pruned entries are excluded from deferred/lazy mounting too.
- `ai_models`/`models` are intentionally NOT alwaysCore (the `game` profile excludes
  them; genai/vision/audio/agents list them explicitly).
- Wished-for areas with no dedicated backend module (`mobile`, `commerce`, `iot`,
  `simulation`, `testing`, and `cosmos`) are honest compositions of real modules —
  see the Notes column. Invented names are never used.

alwaysCore (24): common, auth, users, sessions, authorization, rbac, projects, project_management, system, settings, configs, integration, plugins, tools, nodes, entities, observability, notification, scheduler, hooks, triggers, rules, interceptors, mcp

| Profile | Effective modules | Specialty modules | Notes |
|---|---|---|---|
| none | ALL | — (null = load everything) | Load everything (null in JSON). Default; byte-identical to pre-profile behaviour. |
| minimal | 24 | (core only) | Boot/auth/control-plane only (alwaysCore, no specialty). |
| game | 26 | game_engine, game_configurator | TerraForge/game_engine + game_configurator routers (+core). No cosmos module exists; terraforge is a game_engine subpackage. game_configurator is the domain-agnostic configurator core (game + writer reuse). |
| creative | 47 | image_processing, vision, collage, filters, effects, wildcards, face, influencer, creators, character_studio, three_d, gpt_builder, prompt_studio, prompts_hero, site_builder, writing, daw, edit, audio, audio_processing, dip, workflows, models | Visual creation authoring (image/vision/3D/audio/DIP pipelines). Character-studio routers are tagged module=workflows, which creative includes. |
| genai | 48 | ai_gateway, ai_models, models, model_loader, chatgpt_mcp, iil, prompt_studio, prompts, prompts_hero, gpt_builder, agents, orchestration, agentic_os, agentic_pipelines, agentic_loop, agent_factory, reasoning, toolchain, workflows, memory, knowledge_engine, knowledge_hub, connectors, game_configurator | LLM platform surface: gateways/models + agents/orchestration/memory/knowledge glue. game_configurator included because writers/generation workflows (entity_studio) reuse its generic entities/profiles/lore core. |
| audio | 29 | audio, audio_processing, daw, ai_models, models | audio router + audio_processing + DAW + model registry. |
| vision | 34 | vision, image_processing, sam3, sd_models, face, wildcards, filters, effects, ai_models, models | vision/image_processing/sam3/sd_models generation stack. |
| video | 28 | video_processing, image_processing, edit, collage | video_processing routers (tagged image_processing) + edit/collage. |
| agents | 47 | agents, orchestration, agentic_os, agentic_pipelines, agentic_loop, agent_factory, agent_evals, reasoning, toolchain, decision_engine, decision, cognitive_runtime, scaffolder, nex_engine, kimchi, ferment, behaviour, platform_controls, hitl, i2w, entity_studio, ai_models, models | Agent runtime: agents/orchestration/factory/pipelines/reasoning/toolchain. |
| memory | 28 | memory, claude_mem, sota, memory_hierarchy | Cognitive memory stack (memory/sota/claude_mem). |
| knowledge | 34 | knowledge, knowledge_engine, knowledge_hub, vectorstores, rag, kpe, rip, graph, auto_ontology, nlp2sql | Knowledge engine/hub, vectorstores, RAG, KPE/RIP, graph. |
| data | 36 | data_forge, data_storage, db_studio, multi_source_etl, dip, data_pipeline, grid, file_browser, file_system, doc_processing, db_provisioning, admin_db | Data platform: db_studio, ETL, DIP, data_forge/storage, file systems. |
| automation | 31 | jobs, sync, webhooks, event_ingestion, subscriptions, stage_workflows, evolver | Jobs/sync/webhooks/event ingestion beyond core scheduler/hooks. |
| security | 30 | security, secrets_manager, keys_management, governance, verification, proxy_routing | Security/secrets/keys/governance/verification surface. |
| admin | 30 | admin_db, dashboard, control_center, app_ops, monitoring, debug | Instance administration: admin_db, dashboard, control center, monitoring. |
| marketplace | 27 | marketplace, creators, ext_apps | Marketplace/creators/ext-apps. |
| docs | 29 | docs, doc_processing, document_vault, document_creator, writing | Documents: docs vault/creator, doc processing, writing. |
| mobile | 28 | messaging, sync, connectors, platform_controls | No mobile backend module exists — composed of messaging/sync/connectors/platform_controls (mobile bridge). |
| economy | 29 | etrm, life_cycle_assessment, hospital_management, app_builder, usecases | Showcase business apps: etrm, life_cycle_assessment, hospital_management + app_builder/usecases. |
| workflows | 28 | workflows, stage_workflows, i2w, toolchain | Workflow engine surface (+ i2w/toolchain authoring). |
| media3d | 26 | three_d, effects | three_d generation + effects. |
| research | 29 | experiments, evaluations, agent_evals, request_evaluator, open_code_review | Experiments/evaluations/review tooling. |
| commerce | 27 | marketplace, subscriptions, messaging | No commerce module exists — composed of marketplace/subscriptions/messaging. |
| social | 29 | messaging, team, creators, influencer, subscriptions | Messaging/team/creators/influencer surface. |
| iot | 30 | connectors, event_ingestion, webhooks, sync, messaging, ext_apps | No iot module exists — composed of connectors/event ingestion/webhooks/sync/messaging. |
| education | 26 | education, assignments | education + assignments routers. |
| simulation | 27 | sandbox, experiments, evaluations | No simulation module exists — composed of sandbox/experiments/evaluations. |
| testing | 32 | verification, evaluations, agent_evals, task_reviewer, open_code_review, debug, request_evaluator, entity_persistence_tests | No testing module exists — composed of verification/evals/review/debug surfaces. |
| devtools | 33 | cli, debug, scaffolder, site_builder, nex_engine, open_code_review, task_reviewer, external_platforms, plugin_sdk | Operator tooling: cli/debug/scaffolder/site_builder/SDKs. |
| full-lite | 158 | 134 names: every enumerated module except alwaysCore + heavy stacks (image_processing, sd_models, sam3, three_d, video_processing, audio, audio_processing, vision, face) — full list in profiles.json | Everything enumerated except alwaysCore and the heavy generation stacks (torch media). |

## Examples

```bash
# in Backend/clean-start.sh CONFIGURATION section:
PLATFORM_PROFILE="game"        # dev shell for TerraForge work
PLATFORM_PROFILE="audio"       # audio-only instance
PLATFORM_PROFILE="none"        # everything (default)

# or override per-invocation without editing the file:
PLATFORM_PROFILE=vision ./clean-start.sh
PLATFORM_PROFILE=game,creative ./clean-start.sh   # union: 49 modules

# positional config is unchanged:
./clean-start.sh path/to/feature-config.json
```

