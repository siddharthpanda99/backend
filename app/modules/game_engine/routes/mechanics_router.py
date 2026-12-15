"""Game Engine Mechanics Routes — thin HTTP transport (rule 07).

INT-3c: one ``POST`` endpoint per public ``service_api`` method of the
mechanics modules (plus the terraforge ``networks`` service), mounted
at prefix ``/game-engine/mechanics`` by ``ROUTER_DEFINITIONS``
(effective path ``/api/v1/game-engine/mechanics``), feature flag
``GAME_ENGINE_ENABLED``. INT-3g adds the INT-3f facade segments
(``character`` / ``collaboration`` / ``minigames`` / ``multiplayer``,
4 methods each, 133 -> 149 routes). INT-3h closes the last L2 hole
(``vehicles``, 149 -> 152 routes): the drivable-vehicle foundation
(``FixedStepVehicle`` step + ``DamageModel``) gets its mechanics
facade (``mechanics/vehicles/service_api.py``, 3 methods);
vehicle *customization* stays solely on ``customization_router``.
TF-ECON-03b adds the ``economy`` ledger-persistence rows
(``ledger-append`` / ``ledger-replay`` / ``ledger-snapshot`` /
``ledger-verify``, 152 -> 156 routes) exposing the foundation
``expansions2.LedgerStore`` (EXP-ECON-03). Physical ``compact()``
stays foundation-level (no route/node in this slice); the snapshot
row is the compaction anchor write. TF-CRAFT-01c adds the
``crafting`` queued-production + settlement-consumer rows
(``queue-enqueue`` / ``queue-tick`` / ``queue-cancel`` /
``queue-rush`` / ``consume-production`` / ``staffing-demand`` /
``input-starvation``, 156 -> 163 routes) exposing the TF-CRAFT-01b
stateless facade methods over ``expansions2`` plain job-list dicts
(queue dicts in/out per request; no registry state held server-side).
L2-ROUTES-01 adds the stealth-3 rows (``disguise-check`` /
``disguised-stimuli`` / ``interrogate`` / ``notoriety-report-witness`` /
``notoriety-tick`` / ``notoriety-tier`` / ``knock-out`` / ``drag-body`` /
``hide-body``, 163 -> 172 routes) and the nemesis rows
(``resolve-interrogation`` / ``order-outcome`` /
``vendetta-ambush-schedule`` / ``record-tactic-interaction`` /
``suggest-trait-mutations`` / ``adaptation-summary`` /
``resolve-fortress-assault`` / ``select-bark``, 172 -> 180 routes)
exposing the L2-EXPOSE-01 stealth-3 and L2-EXPOSE-02 nemesis service
surfaces. L2-ROUTES-02 adds the 24 ``social`` expansion rows
(``make-memory-event`` / ``record-memory`` / ``sync-faction-to-edge`` /
``sync-diplomacy-pair`` / ``pair-effective-dims`` /
``evaluate-diplomacy-state`` / ``apply-diplomacy-transition`` /
``evaluate-bond`` / ``register-bond`` / ``dissolve-bond`` /
``jealousy-flags`` / ``breakup-report`` / ``record-breakup`` /
``bond-is-grieving`` / ``issue-loan`` / ``accrue-interest`` /
``repay-loan`` / ``forgive-loan`` / ``debt-forgiveness-event`` /
``apply-debt-forgiveness`` / ``gossip-tick`` / ``eligible-greetings`` /
``pick-greeting`` / ``pick-greeting-for-edge``, 180 -> 204 routes)
exposing the L2-EXPOSE-03 social expansions surface. L2-ROUTES-03
adds the 15 fighting rows on the existing ``combat`` segment
(``evaluate-brutality`` / ``evaluate-brutalities`` / ``brutality-gate`` /
``finisher-gore-gate`` / ``finisher-cosmetic-pack`` /
``gated-finish-check`` / ``fatal-blow-spend-result`` /
``fatal-blow-gain`` / ``fatal-blow-try-spend`` / ``tag-call-assist`` /
``tag-resolve-tag`` / ``tag-assist-cooldown-remaining`` /
``input-buffer-push`` / ``input-buffer-drain`` /
``input-buffer-flush``, 204 -> 219 routes) exposing the
L2-EXPOSE-04 fighting surface (brutality predicate + finisher gore
gates, Fatal Blow meter, extended tag tracker, decoder input buffer).
L2-ROUTES-04 adds 7 rows (219 -> 226 routes): ``vendor-price-breakdown``
on the existing ``economy`` segment over ``EconomyMechanicsService``
(EXP-SOC-04 / EXP-P2-11; no ``service_api`` request model exists for
this method, so a route-local model mirrors its signature verbatim —
see Signature deviations), ``pack-versions`` on the existing
``cosmetics`` segment over ``CosmeticsMechanicsService`` (EXP-COSM-06 /
EXP-P2-13), the 4 lore rows on the existing ``quests`` segment
(``seed-lore-codex`` / ``apply-lore-discovery`` / ``lore-codex-view`` /
``surface-rumour``, EXP-QUEST-05 / EXP-P2-12) and ``scale-build`` on
the existing ``equipment`` segment over ``WeaponCustomizationService``
(EXP-EQUIP-08 / EXP-P2-17) — 7 methods, no other service_api methods
for these slices lack routes. L2-ROUTES-05 adds 7 rows (226 -> 233
routes): ``martial-economy-hud`` on the existing ``combat`` segment
over ``CombatMechanicsService`` (EXP-MART-04 / EXP-P2-18), the 4
loadout rows on the existing ``character`` segment over
``CharacterMechanicsService`` (``set-saved-outfit-favourite`` /
``assign-loadout-slot`` / ``clear-loadout-slot`` / ``loadout-view``,
EXP-CHAR-07 / EXP-P2-19) and the 2 rows on the new ``llm-dialogue``
segment over ``LlmDialogueMechanicsService`` (``assemble-context`` /
``generate-template-line``, EXP-P2-25) — 7 methods, no other
service_api methods for these slices lack routes. L2-ROUTES-06 adds
4 rows (233 -> 237 routes) on the new ``detective`` segment over
``DetectiveMechanicsService`` (``collect-clue`` / ``deduction-report``
/ ``accusation-score`` / ``case-report``, L2-EXPOSE-05 / EXP-P2-23) —
4 methods, no other service_api methods for this slice lack routes.
L2-ROUTES-07 adds 5 rows (237 -> 242 routes): ``apply-shaming`` on the
existing ``nemesis`` segment over ``NemesisMechanicsService``
(EXP-P2-32) and the 4 ratings/tickets rows on the existing
``multiplayer`` segment over ``MultiplayerMechanicsService``
(``new-rating-record`` / ``apply-rating-result`` / ``make-ticket`` /
``form-matches``, EXP-P2-30) — 5 methods, no other service_api methods
for these slices lack routes. L2-ROUTES-11 adds 6 rows (242 -> 248
routes): the traversal wrap-point rows on the existing ``traversal``
segment over ``TraversalMechanicsService`` (``wrap-rope`` /
``step-wrapped-swing`` / ``unwrap-rope`` / ``effective-rope`` /
``rope-path`` / ``validate-wrap``, L2-EXPOSE-06 / EXP-TRAV-04) —
6 methods, no other service_api methods for this slice lack routes.
L2-ROUTES-12 adds 2 rows (248 -> 250 routes): the farming work-order
rows on the existing ``farming`` segment over
``FarmingMechanicsService`` (``advance-work-order`` /
``tick-work-orders``, EXP-P2-51) — the loop convention
``/<segment>/<method-kebab>`` as-read, so the resource words appear
in the method half (``advance-work-order``, not a
``farming/work-orders/advance`` sub-segment; no segment in the table
carries a ``/``).
L2-ROUTES-13 adds 1 row (250 -> 251 routes): the melee input-stream
simulation on the existing ``combat`` segment over
``CombatMechanicsService`` (``melee-sequence-simulation``,
EXP-P2-52) — the same ``/<segment>/<method-kebab>`` loop convention
as-read.
L2-ROUTES-14 adds 4 rows (251 -> 255 routes): the assets acceptance
rows on the new ``assets`` segment over ``AssetsMechanicsService``
(``evaluate-acceptance`` / ``evaluate-fixture-harness`` /
``validate-manifest`` / ``preset-catalogue``, EXP-P2-56) — 4 methods,
no other service_api methods for this slice lack routes.

Service-instance lifetime (INT-3g, extended INT-3h): the INT-3c
handlers below instantiate ``service_class`` per request — correct
only for stateless facades. ``collaboration`` and ``minigames`` are
instance-stateful by their ``service_api`` state contracts (one
instance owns a ``PresenceRegistry`` + ``LockManager`` +
``OpLogRegistry`` triple / one ``SessionManager``; the ``@node``
layers hold process singletons for exactly this reason), so a
per-request instance would silently drop presence/locks/sessions
between HTTP calls. ``vehicles`` (INT-3h) is stateful the same way:
``FixedStepVehicle`` carries pose/velocity/gear between ``step``
calls, so its facade owns a ``{vehicle_id: (vehicle, damage)}``
registry. ``economy`` (TF-ECON-03b) joins them for a narrower reason:
``LedgerStore`` itself is stateless file-backed (every call re-reads
and re-validates the JSONL file; no cached index, no open handle), so
per-request instances would still be sequentially correct — but the
facade instance owns the ``LedgerStore``-per-root cache and the lock
serialising appends, and that ownership must outlive one request for
the lock to mean anything under concurrency. Sharing the instance is
harmless for the pre-existing economy rows (pure dict-in/dict-out, no
instance mutation). ``_STATEFUL_SEGMENTS`` therefore resolves those
segments through lazily-created module-level singletons
(``_SERVICE_SINGLETONS``, one instance per service class, created on
first request and reused thereafter — mirroring the ``@node``
singletons' lifetime within this router).
The remaining INT-3g segments stay per-request: ``character`` wraps
``CharacterCustomizationService``, whose ``__init__`` stores only
optional def config (methods take wardrobe dicts in and work on
copies out; no mutable registry state) and ``multiplayer`` is pure
dict-in/dict-out. ``crafting`` likewise stays per-request after
TF-CRAFT-01c: ``CraftingMechanicsService`` has no ``__init__`` and no
instance state (verified as-read in ``crafting/service_api.py`` —
every queue method deep-copies the caller's queue list, runs a pure
``expansions2`` function, and returns a fresh plain list; the queue
is threaded between HTTP calls by the caller, never held here), so
``crafting`` is deliberately *not* in ``_STATEFUL_SEGMENTS``.
``stealth`` and ``nemesis`` likewise stay per-request after
L2-ROUTES-01 (verified as-read in both ``service_api.py`` files:
neither class defines ``__init__`` and no method assigns instance
state — the only ``self`` use is the static ``_run`` logging helper;
the notoriety ledger is reconstructed from the caller's plain dict
and returned fresh from every op (L2-EXPOSE-01), PIS tactic counters
are plain dicts threaded by the caller, and ``NemesisDef`` dicts are
deep-copied/rebuilt per call), so neither segment is in
``_STATEFUL_SEGMENTS``. ``social`` likewise stays per-request after
L2-ROUTES-02 (verified as-read in ``social/service_api.py``:
``SocialMechanicsService`` defines no ``__init__`` and no method assigns
instance state — the only ``self`` use is the static ``_run`` logging
helper; the store state plus the ``loans`` / ``bonds`` / ``gossip`` /
``lifecycle`` ledgers are plain dicts/lists threaded by the caller and
rebuilt fresh per call, L2-EXPOSE-03), so ``social`` is deliberately
*not* in ``_STATEFUL_SEGMENTS``. ``combat`` likewise stays per-request
after L2-ROUTES-03 (verified as-read in ``combat/service_api.py``:
``CombatMechanicsService`` defines no ``__init__`` and no method assigns
instance state — the only ``self`` use is the static ``_run`` logging
helper; the Fatal Blow ``meter_state``, extended tag ``tag_state`` and
input ``buffer`` threaded dicts are rebuilt fresh per call from the
caller's dict and returned fresh from every op, L2-EXPOSE-04), so
``combat`` is deliberately *not* in ``_STATEFUL_SEGMENTS``.
``cosmetics`` / ``quests`` / ``equipment`` likewise stay per-request
after L2-ROUTES-04 (verified as-read in their ``service_api.py``
files: ``CosmeticsMechanicsService`` and ``QuestsMechanicsService``
define no ``__init__`` and no method assigns instance state — the
only ``self`` use is the static ``_run`` logging helper; the lore
codex ``entries`` lists (and ``rumours`` lists) are plain dicts
threaded by the caller between POSTs, EXP-P2-12; and
``WeaponCustomizationService`` likewise defines no ``__init__`` and
no method assigns instance state — ``scale_build`` resolves purely
from its args over module-level catalogue data, EXP-P2-17), so none
of those three segments is in ``_STATEFUL_SEGMENTS``. ``combat`` /
``character`` / ``llm-dialogue`` likewise stay per-request after
L2-ROUTES-05 (verified as-read in their ``service_api.py`` files:
``CombatMechanicsService`` defines no ``__init__`` and no method
assigns instance state — only the static ``_run`` logging helper
uses ``self`` — and ``martial_economy_hud`` parses the caller's
``state`` / ``defense`` dicts fresh per call, EXP-P2-18;
``CharacterMechanicsService.__init__`` stores only the optional
delegate (itself holding only optional def config), and the 4
loadout methods never touch the delegate — they run the pure
``expansions2`` functions over a copy of the caller's wardrobe dict
and return ``resulting_state`` for the caller to thread, EXP-P2-19;
``LlmDialogueMechanicsService`` defines no ``__init__`` and no method
assigns instance state — only the static ``_run`` logging helper
uses ``self`` — with the assembled packet dict threaded by the
caller into ``generate_template_line``, EXP-P2-25), so none of those
segments is in ``_STATEFUL_SEGMENTS``. ``detective`` likewise stays
per-request after L2-ROUTES-06 (verified as-read in
``mechanics/detective/service_api.py``: ``DetectiveMechanicsService``
defines no ``__init__`` and no method assigns instance state — the
only ``self`` use is the static ``_run`` logging helper; case /
clue / link / solution dicts are deep-copied and rebuilt per call and
the resulting case dict is threaded by the caller between POSTs,
L2-EXPOSE-05), so ``detective`` is deliberately *not* in
``_STATEFUL_SEGMENTS``. ``nemesis`` likewise stays per-request for its
``apply-shaming`` row after L2-ROUTES-07 (verified as-read in
``nemesis/service_api.py``: ``apply_shaming`` parses the caller's
nemesis dict fresh (deep copy) and returns the updated nemesis dict to
thread — the L2-ROUTES-01 pattern, no new instance state), and
``multiplayer`` likewise stays per-request for its 4 ratings/tickets
rows (verified as-read in ``multiplayer/service_api.py``:
``MultiplayerMechanicsService`` defines no ``__init__`` and no method
assigns instance state — the only ``self`` use is the static ``_run``
logging helper; rating records and tickets are plain dicts threaded
by the caller between POSTs, EXP-P2-30), so neither segment joins
``_STATEFUL_SEGMENTS`` for these rows. ``economy``
needs no new decision for its ``vendor-price-breakdown`` row: the
segment is already stateful for the ledger rows (see above) and
sharing that singleton is harmless for this row — the breakdown
method is pure dict-in/dict-out and assigns no instance state.
``traversal`` likewise stays per-request for its 6 wrap rows after
L2-ROUTES-11 (verified as-read in
``mechanics/traversal/service_api.py``:
``TraversalMechanicsService`` defines no ``__init__`` and no method
assigns instance state — the only ``self`` use is the static ``_run``
logging helper; rope state is a plain dict threaded by the caller
between POSTs: ``wrap_rope`` / ``step_wrapped_swing`` return the new
state dict to feed back next tick and ``unwrap_rope`` restores the
retained anchor/total length, L2-EXPOSE-06), so ``traversal`` is
deliberately *not* in ``_STATEFUL_SEGMENTS`` (unchanged from its
pre-existing swing/climb rows). ``farming`` likewise stays
per-request for its 2 work-order rows after L2-ROUTES-12 (verified
as-read in ``mechanics/farming/service_api.py``:
``FarmingMechanicsService`` defines no ``__init__`` and no method
assigns instance state — the only ``self`` use is the static ``_run``
logging helper; ``tick_day``/``harvest`` build a fresh ``FarmSim``
per call and the work-order path deep-copies the caller's
order/plot/crops dicts, builds its ``FarmSim`` inside the
once-at-completion effect, and returns fresh order/plot dicts for
the caller to thread, EXP-P2-51), so ``farming`` is deliberately
*not* in ``_STATEFUL_SEGMENTS`` (unchanged from its pre-existing
tick-day/harvest/growth-factor rows).
``combat`` likewise stays per-request for its melee-sequence row
after L2-ROUTES-13 (verified as-read in
``combat/service_api.py``: ``CombatMechanicsService`` defines no
``__init__`` and no method assigns instance state — the only
``self`` use is the static ``_run`` logging helper;
``melee_sequence_simulation`` resolves the combo fresh per call
(catalogue id or caller ``melee_def`` dict) and plays the caller's
timestamped press rows through the pure simulation, returning the
executed-step timeline/dropped presses fresh, EXP-P2-52), so
``combat`` is deliberately *not* in ``_STATEFUL_SEGMENTS``
(unchanged from its L2-ROUTES-03/05 verdicts).
``assets`` likewise stays per-request after L2-ROUTES-14 (verified
as-read in ``mechanics/assets/service_api.py``:
``AssetsMechanicsService`` defines no ``__init__`` and no method
assigns instance state — the only ``self`` use is the static ``_run``
logging helper; acceptance evaluation is pure over the caller's
manifest dict(s), deep-copied per call and never mutated, with gate
failures returned as quarantine data, EXP-P2-56), so ``assets`` is
deliberately *not* in ``_STATEFUL_SEGMENTS``.
The data-driven table supports both lifetimes via
``_service_for`` — no hand-written handlers needed.

Registration is data-driven: ``_ROUTE_TABLE`` rows are
``(segment, method_name, service_class, request_model)`` and the loop
at the bottom builds one thin generated handler per row
(``POST /<segment>/<method-kebab>``: parse the service-layer request
model -> one service call with ``request.model_dump()`` -> return the
service dict directly). Request models are imported verbatim from each
``service_api`` module (rule 15 contract SSOT); responses are the
services' plain serialisable dicts. The router adds no business logic
and no new caps — service-level caps raise the typed errors below.

Error mapping at this boundary (rule 10, local copy of the
``terraforge_router`` ``_http_error`` pattern):
``FeatureDisabledError`` -> 503; ``InvalidArgumentError`` -> 400 with
``{"error", "details"}``; any other ``GameEngineError`` -> 500. All
mechanics ``service_api`` failures are one of those typed errors
(verified: every module raises only ``FeatureDisabledError`` /
``InvalidArgumentError`` via its ``_translate`` helper), so anything
else propagates to the framework's default 500. The
``GAME_ENGINE_ENABLED`` gate itself lives in every service method
(rule 13, checked at the service entry point).

Signature deviations found while binding (documented, no service
edits — out of scope for this router):

- ``time``: ``EphemerisRequest`` binds the canonical
  ``ephemeris_at`` method; the ``ephemeris`` alias method is not given
  a second route (same signature, same behaviour).
- ``economy``: one ``VendorTradeRequest`` model serves both
  ``vendor_buy`` and ``vendor_sell`` (identical field sets), exposed
  as ``vendor-buy`` / ``vendor-sell``.
- ``loot``: ``list_builtin_tables`` has no service request model
  (tenant-only), so a route-local empty-body model
  (``_ListBuiltinTablesRequest``) binds it.
- ``quests.EvaluateDialogueRequest`` -> ``evaluate_dialogue_conditions``
  and ``clothwear.GarmentDamageRequest`` -> ``apply_garment_damage``
  (request-name/method-name mismatch only; fields match exactly).
- ``clothwear`` / ``softbody`` / ``sandbox`` services live under
  ``mechanics/physics/<name>/service_api.py`` but keep the bare module
  name as their route segment.
- ``economy.vendor_price_breakdown`` (L2-ROUTES-04): the
  ``service_api`` layer defines no request model for this method
  (``VendorQuoteRequest`` cannot be reused — its ``unit_price`` field
  is not accepted by ``vendor_price_breakdown`` and the generated
  handler passes ``request.model_dump()`` wholesale), so a
  route-local model (``_VendorPriceBreakdownRequest``) mirrors the
  method signature verbatim.
- ``equipment`` (INT-3e): ``list_catalogue`` is tenant-only with no
  service request model, so a route-local empty-body model
  (``_ListEquipmentCatalogueRequest``) binds it — the loot pattern.
  The same ``WeaponCustomizationService`` is also served by
  ``customization_router`` at ``/weapons/*``; these rows close the
  mechanics-segment gap only (vehicles customization is likewise
  already live on ``customization_router`` and is deliberately not
  duplicated here).
- A few service kwargs are not in their request models and therefore
  always take the service default over HTTP (e.g. traversal
  ``slip_per_s``/``grace_s``/``drain_per_s``/``speed_mps``/
  ``walkable_slope_deg``/``tau_s``, combat ``start_ms``, stealth
  ``strategy_id``/``route_observer_ids``, magic ``range_m``,
  creatures ``safety_delta``, softbody ``plane``). Every request-model
  field, conversely, is accepted by its service method (audited).
- ``assets.ValidateManifestRequest`` (L2-ROUTES-14) shares its class
  name with ``mods.ValidateManifestRequest``, already imported for the
  ``mods`` segment; the assets model is imported aliased as
  ``AssetsValidateManifestRequest`` so the existing mods row keeps its
  binding. The field sets coincide (``manifest`` / ``tenant_id``) but
  the services differ.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict

from common_lib.modules.game_engine.exceptions import (
    FeatureDisabledError,
    GameEngineError,
    InvalidArgumentError,
)
from common_lib.modules.game_engine.mechanics.ai_agents.service_api import (
    AiAgentsMechanicsService,
    ChooseTargetRequest,
    CompanionDecideRequest,
    SteeringStepRequest,
)
from common_lib.modules.game_engine.mechanics.animation.service_api import (
    AnimationMechanicsService,
    EmoteDecodeRequest,
    EmoteEncodeRequest,
    EvaluateGraphRequest,
    IkSolveRequest,
    StridePhaseRequest,
)
from common_lib.modules.game_engine.mechanics.assets.service_api import (
    AssetsMechanicsService,
    EvaluateAcceptanceRequest,
    FixtureHarnessRequest,
    PresetCatalogueRequest,
    ValidateManifestRequest as AssetsValidateManifestRequest,
)
from common_lib.modules.game_engine.mechanics.camera.service_api import (
    BoomCollideRequest,
    CameraMechanicsService,
    ComputeRigPoseRequest,
    SmoothStepRequest,
)
from common_lib.modules.game_engine.mechanics.character.service_api import (
    ApplyEquipRequest,
    AssignLoadoutRequest,
    CharacterMechanicsService,
    ClearLoadoutRequest,
    DyeResolveRequest,
    ListOutfitCatalogueRequest,
    LoadoutViewRequest,
    SetSavedOutfitFavouriteRequest,
    ValidateWardrobeRequest,
)
from common_lib.modules.game_engine.mechanics.collaboration.service_api import (
    AcquireLockRequest,
    AppendOpRequest,
    CollaborationMechanicsService,
    HeartbeatPresenceRequest,
    JoinPresenceRequest,
)
from common_lib.modules.game_engine.mechanics.combat.service_api import (
    ApplyGoreDamageRequest,
    BrutalityGateRequest,
    CombatMechanicsService,
    DecodeSequenceRequest,
    EvaluateBrutalitiesRequest,
    EvaluateBrutalityRequest,
    FatalBlowGainRequest,
    FatalBlowSpendResultRequest,
    FatalBlowTrySpendRequest,
    FinishTransitionRequest,
    FinisherCosmeticPackRequest,
    FinisherGoreGateRequest,
    GatedFinishCheckRequest,
    InputBufferDrainRequest,
    InputBufferFlushRequest,
    InputBufferPushRequest,
    MartialEconomyHudRequest,
    MeleeSequenceRequest,
    ResolveMartialHitRequest,
    ResolveWeaponHitRequest,
    TagAssistCooldownRemainingRequest,
    TagCallAssistRequest,
    TagResolveTagRequest,
)
from common_lib.modules.game_engine.mechanics.cosmetics.service_api import (
    CatalogueListRequest,
    CollectionStatusRequest,
    CosmeticsMechanicsService,
    PackPriceRequest,
    PackVersionsRequest,
    ResolveSkinRequest,
    ValidateDecorationRequest,
)
from common_lib.modules.game_engine.mechanics.crafting.service_api import (
    ConsumeProductionRequest,
    CookItemRequest,
    CraftRecipeRequest,
    CraftingMechanicsService,
    DiscoverMixRequest,
    InputStarvationRequest,
    QueueCancelRequest,
    QueueEnqueueRequest,
    QueueRushRequest,
    QueueTickRequest,
    StaffingDemandRequest,
    TemperItemRequest,
)
from common_lib.modules.game_engine.mechanics.creatures.service_api import (
    CreaturesMechanicsService,
    NpcScheduleAtRequest,
    NpcTickNeedsRequest,
    SwarmStepRequest,
    TamingEvaluateRequest,
    TamingStepRequest,
)
from common_lib.modules.game_engine.mechanics.destruction.service_api import (
    ApplyDeltaRequest,
    CollapseOrderRequest,
    DestructionMechanicsService,
    ValidateDeltaLogRequest,
)
from common_lib.modules.game_engine.mechanics.detective.service_api import (
    AccusationScoreRequest,
    CaseReportRequest,
    CollectClueRequest,
    DeductionReportRequest,
    DetectiveMechanicsService,
)
from common_lib.modules.game_engine.mechanics.dishonored.service_api import (
    ApplyAttributionRequest,
    BlinkResolveRequest,
    BonecharmEquipRequest,
    ChaosComputeRequest,
    ClassifyKillRequest,
    DetectRampageRequest,
    DishonoredMechanicsService,
    GadgetResolveRequest,
)
from common_lib.modules.game_engine.mechanics.economy.service_api import (
    BoardMatchTickRequest,
    BoardPlaceOrderRequest,
    CaravanPlanRequest,
    EconomyMechanicsService,
    LedgerAppendRequest,
    LedgerIdentityRequest,
    LedgerReplayRequest,
    LedgerSnapshotRequest,
    LedgerVerifyRequest,
    VendorQuoteRequest,
    VendorTradeRequest,
)
from common_lib.modules.game_engine.mechanics.epidemic.service_api import (
    EpidemicMechanicsService,
    EstimateReffRequest,
    SeedAndCureRequest,
    SimulateRunRequest,
)
from common_lib.modules.game_engine.mechanics.equipment.service_api import (
    ResolveWeaponBuildRequest,
    ScaleWeaponBuildRequest,
    ValidateWeaponBuildRequest,
    WeaponCustomizationService,
)
from common_lib.modules.game_engine.mechanics.farming.service_api import (
    AdvanceWorkOrderRequest,
    FarmingMechanicsService,
    GrowthFactorRequest,
    HarvestRequest,
    TickDayRequest,
    TickWorkOrdersRequest,
)
from common_lib.modules.game_engine.mechanics.food_web.service_api import (
    CoupledTickRequest,
    EcosystemStepRequest,
    FoodWebMechanicsService,
    KeystoneRemovalRequest,
)
from common_lib.modules.game_engine.mechanics.llm_dialogue.service_api import (
    AssembleContextRequest,
    GenerateTemplateLineRequest,
    LlmDialogueMechanicsService,
)
from common_lib.modules.game_engine.mechanics.loot.service_api import (
    ExpectedValueRequest,
    LootMechanicsService,
    RegisterTableRequest,
    ResolveDropsRequest,
)
from common_lib.modules.game_engine.mechanics.magic.service_api import (
    CanCastRequest,
    ComposeSpellRequest,
    MagicMechanicsService,
    PayCastRequest,
    PortalVelocityTransformRequest,
    ShieldApplyDamageRequest,
    ValidateTeleportRequest,
)
from common_lib.modules.game_engine.mechanics.minigames.service_api import (
    ApplyMoveRequest,
    CreateSessionRequest,
    EscrowStakesRequest,
    MinigamesMechanicsService,
    SettleSessionRequest,
)
from common_lib.modules.game_engine.mechanics.mods.service_api import (
    ModsMechanicsService,
    ProfileRoundtripRequest,
    ResolveLoadOrderRequest,
    SandboxDispatchRequest,
    ValidateManifestRequest,
)
from common_lib.modules.game_engine.mechanics.multiplayer.service_api import (
    ApplyRatingResultRequest,
    ArbitrateRequest,
    FormMatchesRequest,
    MakeEnvelopeRequest,
    MakeTicketRequest,
    MultiplayerMechanicsService,
    NewRatingRecordRequest,
    TransferClaimRequest,
    ValidateEnvelopeRequest,
)
from common_lib.modules.game_engine.mechanics.nemesis.service_api import (
    AdaptationSummaryRequest,
    ApplyMemoryEventRequest,
    ApplyShamingRequest,
    BrandDominanceRequest,
    GenerateNemesisRequest,
    NemesisMechanicsService,
    OrderOutcomeRequest,
    RecordTacticInteractionRequest,
    ResolveFortressAssaultRequest,
    ResolveInterrogationRequest,
    SelectBarkRequest,
    SuggestTraitMutationsRequest,
    TickOffscreenRequest,
    VendettaAmbushScheduleRequest,
)
from common_lib.modules.game_engine.mechanics.physics.clothwear.service_api import (
    ClothwearMechanicsService,
    GarmentDamageRequest,
    GarmentStepRequest,
    RepairQuoteRequest,
)
from common_lib.modules.game_engine.mechanics.physics.sandbox.service_api import (
    DeviceOutputRequest,
    JointImpulseRequest,
    SandboxMechanicsService,
    ValidateBuildRequest,
)
from common_lib.modules.game_engine.mechanics.physics.softbody.service_api import (
    ClothStepRequest,
    HairStepRequest,
    JiggleStepRequest,
    SoftbodyMechanicsService,
)
from common_lib.modules.game_engine.mechanics.quests.service_api import (
    ApplyLoreDiscoveryRequest,
    EvaluateDialogueRequest,
    GenerateQuestRequest,
    LoreCodexViewRequest,
    PickEncounterRequest,
    QuestsMechanicsService,
    RumourTickRequest,
    SeedLoreCodexRequest,
    SurfaceRumourRequest,
)
from common_lib.modules.game_engine.mechanics.rpg.service_api import (
    ApplyXpRequest,
    ComputeStatsRequest,
    RollLootRequest,
    RpgMechanicsService,
    SpendSkillPointsRequest,
    TickStatusesRequest,
)
from common_lib.modules.game_engine.mechanics.sailing.service_api import (
    BoatSpeedRequest,
    CanBoardRequest,
    SailingMechanicsService,
    StepShipRequest,
)
from common_lib.modules.game_engine.mechanics.settlement.service_api import (
    SettlementMechanicsService,
    SolveUtilitiesRequest,
    SupplySharingRequest,
    TickSimulationRequest,
    ValidatePlacementRequest,
)
from common_lib.modules.game_engine.mechanics.social.service_api import (
    AccrueInterestRequest,
    AggregateFactionRequest,
    ApplyActionTagRequest,
    ApplyDebtForgivenessRequest,
    ApplyDiplomacyTransitionRequest,
    BondIsGrievingRequest,
    BreakupReportRequest,
    DebtForgivenessEventRequest,
    DeriveStateRequest,
    DissolveBondRequest,
    EligibleGreetingsRequest,
    EvaluateBondRequest,
    EvaluateDiplomacyStateRequest,
    ForgiveLoanRequest,
    GossipTickRequest,
    IssueLoanRequest,
    JealousyFlagsRequest,
    MakeMemoryEventRequest,
    PairEffectiveDimsRequest,
    PickGreetingForEdgeRequest,
    PickGreetingRequest,
    PriceModifierRequest,
    RecordBreakupRequest,
    RecordMemoryRequest,
    RegisterBondRequest,
    RepayLoanRequest,
    SyncDiplomacyPairRequest,
    SyncFactionToEdgeRequest,
    SocialMechanicsService,
)
from common_lib.modules.game_engine.mechanics.stealth.service_api import (
    DisguiseCheckRequest,
    DisguisedStimuliRequest,
    DragBodyRequest,
    HideBodyRequest,
    InterrogateRequest,
    KnockOutRequest,
    NotorietyReportWitnessRequest,
    NotorietyTickRequest,
    NotorietyTierRequest,
    SamplePerceptionRequest,
    StealthMechanicsService,
    TickAwarenessRequest,
)
from common_lib.modules.game_engine.mechanics.time.service_api import (
    BoundariesBetweenRequest,
    ClockAdvanceRequest,
    EphemerisRequest,
    SubscriberActiveRequest,
    SubscribersDueForEpochsRequest,
    SubscribersDueRequest,
    TimeMechanicsService,
)
from common_lib.modules.game_engine.mechanics.traversal.service_api import (
    ClimbStepRequest,
    EffectiveRopeRequest,
    GlideStepRequest,
    RopePathRequest,
    StaminaOpRequest,
    StepSwingRequest,
    StepWrappedSwingRequest,
    TraversalMechanicsService,
    UnwrapRopeRequest,
    ValidateWrapRequest,
    WrapRopeRequest,
)
from common_lib.modules.game_engine.mechanics.ui.service_api import (
    HackingGuessRequest,
    HudEmitRequest,
    LockpickAttemptRequest,
    StackOpsRequest,
    UiMechanicsService,
)
from common_lib.modules.game_engine.mechanics.vehicles.service_api import (
    ApplyDamageRequest,
    CreateVehicleRequest,
    StepVehicleRequest,
    VehiclesMechanicsService,
)
from common_lib.modules.game_engine.mechanics.vfx.service_api import (
    BlastCalcRequest,
    EmitterStepRequest,
    FireStepRequest,
    VfxMechanicsService,
    WaterDepthColorRequest,
)
from common_lib.modules.game_engine.terraforge.networks.service_api import (
    BuildRoadGraphRequest,
    DelineateBasinsRequest,
    NetworksMechanicsService,
    UnifiedPathRequest,
    ValidateTravelGraphRequest,
)
from common_lib.modules.game_engine.terraforge.weather.service_api import (
    FrontInfluenceRequest,
    SpawnFrontsRequest,
    StepWeatherRequest,
    WeatherMechanicsService,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["GameEngine", "Mechanics"])


def _http_error(exc: GameEngineError) -> HTTPException:
    """Translate typed mechanics errors (rule 10); see module docstring."""
    detail = {"error": exc.message, "details": exc.details}
    if isinstance(exc, FeatureDisabledError):
        return HTTPException(status_code=503, detail=detail)
    if isinstance(exc, InvalidArgumentError):
        return HTTPException(status_code=400, detail=detail)
    return HTTPException(status_code=500, detail=detail)


class _ListBuiltinTablesRequest(BaseModel):
    """Route-local empty-body model for ``loot.list_builtin_tables``.

    The service method takes only ``tenant_id`` and the service_api
    layer defines no request model for it (see module docstring).
    """

    model_config = ConfigDict(extra="allow")

    tenant_id: str | None = None


class _ListEquipmentCatalogueRequest(BaseModel):
    """Route-local empty-body model for ``equipment.list_catalogue``.

    The service method takes only ``tenant_id`` and the service_api
    layer defines no request model for it (see module docstring).
    """

    model_config = ConfigDict(extra="allow")

    tenant_id: str | None = None


class _VendorPriceBreakdownRequest(BaseModel):
    """Route-local model for ``economy.vendor_price_breakdown``.

    The ``service_api`` layer defines no request model for this method
    (see module docstring, Signature deviations), so this mirrors the
    method signature verbatim — ``VendorQuoteRequest`` minus its
    ``unit_price`` field, which the breakdown method does not accept.
    """

    model_config = ConfigDict(extra="allow")

    side: str = "buy_from_vendor"
    good: str = ""
    qty: float = 1.0
    price_table: dict[str, Any] | None = None
    stock: Any = None
    target_cover: Any = None
    relation_state: str = "neutral"
    haggle_mult: float = 1.0
    condition: float = 1.0
    tenant_id: str | None = None


# (segment, method_name, service_class, request_model) — one POST
# endpoint per row at /<segment>/<method_name with "-" for "_">.
_ROUTE_TABLE: tuple[tuple[str, str, type, type[BaseModel]], ...] = (
    # rpg
    ("rpg", "compute_stats", RpgMechanicsService, ComputeStatsRequest),
    ("rpg", "apply_xp", RpgMechanicsService, ApplyXpRequest),
    ("rpg", "spend_skill_points", RpgMechanicsService, SpendSkillPointsRequest),
    ("rpg", "tick_statuses", RpgMechanicsService, TickStatusesRequest),
    ("rpg", "roll_loot", RpgMechanicsService, RollLootRequest),
    # traversal
    ("traversal", "step_swing", TraversalMechanicsService, StepSwingRequest),
    ("traversal", "stamina_op", TraversalMechanicsService, StaminaOpRequest),
    ("traversal", "climb_step", TraversalMechanicsService, ClimbStepRequest),
    ("traversal", "glide_step", TraversalMechanicsService, GlideStepRequest),
    # traversal wrap-point rope shortening (L2-ROUTES-11 / L2-EXPOSE-06;
    # stateless — TraversalMechanicsService has no __init__ / instance
    # state, the rope state dict is threaded by the caller between
    # POSTs, traversal NOT in _STATEFUL_SEGMENTS)
    ("traversal", "wrap_rope", TraversalMechanicsService, WrapRopeRequest),
    (
        "traversal",
        "step_wrapped_swing",
        TraversalMechanicsService,
        StepWrappedSwingRequest,
    ),
    ("traversal", "unwrap_rope", TraversalMechanicsService, UnwrapRopeRequest),
    ("traversal", "effective_rope", TraversalMechanicsService, EffectiveRopeRequest),
    ("traversal", "rope_path", TraversalMechanicsService, RopePathRequest),
    ("traversal", "validate_wrap", TraversalMechanicsService, ValidateWrapRequest),
    # combat
    ("combat", "resolve_weapon_hit", CombatMechanicsService, ResolveWeaponHitRequest),
    ("combat", "resolve_martial_hit", CombatMechanicsService, ResolveMartialHitRequest),
    ("combat", "decode_sequence", CombatMechanicsService, DecodeSequenceRequest),
    ("combat", "finish_transition", CombatMechanicsService, FinishTransitionRequest),
    ("combat", "apply_gore_damage", CombatMechanicsService, ApplyGoreDamageRequest),
    # fighting expansions (L2-ROUTES-03 / L2-EXPOSE-04; stateless —
    # meter_state / tag_state / buffer dicts threaded by the caller and
    # rebuilt per call, combat NOT in _STATEFUL_SEGMENTS)
    ("combat", "evaluate_brutality", CombatMechanicsService, EvaluateBrutalityRequest),
    (
        "combat",
        "evaluate_brutalities",
        CombatMechanicsService,
        EvaluateBrutalitiesRequest,
    ),
    ("combat", "brutality_gate", CombatMechanicsService, BrutalityGateRequest),
    ("combat", "finisher_gore_gate", CombatMechanicsService, FinisherGoreGateRequest),
    (
        "combat",
        "finisher_cosmetic_pack",
        CombatMechanicsService,
        FinisherCosmeticPackRequest,
    ),
    ("combat", "gated_finish_check", CombatMechanicsService, GatedFinishCheckRequest),
    (
        "combat",
        "fatal_blow_spend_result",
        CombatMechanicsService,
        FatalBlowSpendResultRequest,
    ),
    ("combat", "fatal_blow_gain", CombatMechanicsService, FatalBlowGainRequest),
    (
        "combat",
        "fatal_blow_try_spend",
        CombatMechanicsService,
        FatalBlowTrySpendRequest,
    ),
    ("combat", "tag_call_assist", CombatMechanicsService, TagCallAssistRequest),
    ("combat", "tag_resolve_tag", CombatMechanicsService, TagResolveTagRequest),
    (
        "combat",
        "tag_assist_cooldown_remaining",
        CombatMechanicsService,
        TagAssistCooldownRemainingRequest,
    ),
    ("combat", "input_buffer_push", CombatMechanicsService, InputBufferPushRequest),
    ("combat", "input_buffer_drain", CombatMechanicsService, InputBufferDrainRequest),
    ("combat", "input_buffer_flush", CombatMechanicsService, InputBufferFlushRequest),
    # martial economy HUD (L2-ROUTES-05 / EXP-P2-18; stateless —
    # CombatMechanicsService has no __init__ / instance state, combat
    # NOT in _STATEFUL_SEGMENTS; state/defense dicts parsed per call)
    (
        "combat",
        "martial_economy_hud",
        CombatMechanicsService,
        MartialEconomyHudRequest,
    ),
    # melee input-stream simulation (L2-ROUTES-13 / EXP-P2-52;
    # stateless — CombatMechanicsService has no __init__ / instance
    # state, the combo is resolved fresh per call and the caller's
    # press rows are played through the pure simulation, combat
    # NOT in _STATEFUL_SEGMENTS — L2-ROUTES-03/05 verdict reused,
    # melee_sequence_simulation differs in no state respect)
    (
        "combat",
        "melee_sequence_simulation",
        CombatMechanicsService,
        MeleeSequenceRequest,
    ),
    # stealth
    ("stealth", "sample_perception", StealthMechanicsService, SamplePerceptionRequest),
    ("stealth", "tick_awareness", StealthMechanicsService, TickAwarenessRequest),
    # stealth-3 (L2-ROUTES-01 / L2-EXPOSE-01; stateless — notoriety ledger
    # dict threaded by the caller, stealth NOT in _STATEFUL_SEGMENTS)
    ("stealth", "disguise_check", StealthMechanicsService, DisguiseCheckRequest),
    ("stealth", "disguised_stimuli", StealthMechanicsService, DisguisedStimuliRequest),
    ("stealth", "interrogate", StealthMechanicsService, InterrogateRequest),
    (
        "stealth",
        "notoriety_report_witness",
        StealthMechanicsService,
        NotorietyReportWitnessRequest,
    ),
    ("stealth", "notoriety_tick", StealthMechanicsService, NotorietyTickRequest),
    ("stealth", "notoriety_tier", StealthMechanicsService, NotorietyTierRequest),
    ("stealth", "knock_out", StealthMechanicsService, KnockOutRequest),
    ("stealth", "drag_body", StealthMechanicsService, DragBodyRequest),
    ("stealth", "hide_body", StealthMechanicsService, HideBodyRequest),
    # ai_agents
    ("ai_agents", "choose_target", AiAgentsMechanicsService, ChooseTargetRequest),
    ("ai_agents", "companion_decide", AiAgentsMechanicsService, CompanionDecideRequest),
    ("ai_agents", "steering_step", AiAgentsMechanicsService, SteeringStepRequest),
    # social
    ("social", "apply_action_tag", SocialMechanicsService, ApplyActionTagRequest),
    ("social", "derive_state", SocialMechanicsService, DeriveStateRequest),
    ("social", "aggregate_faction", SocialMechanicsService, AggregateFactionRequest),
    ("social", "price_modifier", SocialMechanicsService, PriceModifierRequest),
    # social expansions (L2-ROUTES-02 / L2-EXPOSE-03; stateless — store
    # state + loans/bonds/gossip/lifecycle ledgers dict-threaded by the
    # caller, social NOT in _STATEFUL_SEGMENTS)
    ("social", "make_memory_event", SocialMechanicsService, MakeMemoryEventRequest),
    ("social", "record_memory", SocialMechanicsService, RecordMemoryRequest),
    (
        "social",
        "sync_faction_to_edge",
        SocialMechanicsService,
        SyncFactionToEdgeRequest,
    ),
    ("social", "sync_diplomacy_pair", SocialMechanicsService, SyncDiplomacyPairRequest),
    ("social", "pair_effective_dims", SocialMechanicsService, PairEffectiveDimsRequest),
    (
        "social",
        "evaluate_diplomacy_state",
        SocialMechanicsService,
        EvaluateDiplomacyStateRequest,
    ),
    (
        "social",
        "apply_diplomacy_transition",
        SocialMechanicsService,
        ApplyDiplomacyTransitionRequest,
    ),
    ("social", "evaluate_bond", SocialMechanicsService, EvaluateBondRequest),
    ("social", "register_bond", SocialMechanicsService, RegisterBondRequest),
    ("social", "dissolve_bond", SocialMechanicsService, DissolveBondRequest),
    ("social", "jealousy_flags", SocialMechanicsService, JealousyFlagsRequest),
    ("social", "breakup_report", SocialMechanicsService, BreakupReportRequest),
    ("social", "record_breakup", SocialMechanicsService, RecordBreakupRequest),
    ("social", "bond_is_grieving", SocialMechanicsService, BondIsGrievingRequest),
    ("social", "issue_loan", SocialMechanicsService, IssueLoanRequest),
    ("social", "accrue_interest", SocialMechanicsService, AccrueInterestRequest),
    ("social", "repay_loan", SocialMechanicsService, RepayLoanRequest),
    ("social", "forgive_loan", SocialMechanicsService, ForgiveLoanRequest),
    (
        "social",
        "debt_forgiveness_event",
        SocialMechanicsService,
        DebtForgivenessEventRequest,
    ),
    (
        "social",
        "apply_debt_forgiveness",
        SocialMechanicsService,
        ApplyDebtForgivenessRequest,
    ),
    ("social", "gossip_tick", SocialMechanicsService, GossipTickRequest),
    ("social", "eligible_greetings", SocialMechanicsService, EligibleGreetingsRequest),
    ("social", "pick_greeting", SocialMechanicsService, PickGreetingRequest),
    (
        "social",
        "pick_greeting_for_edge",
        SocialMechanicsService,
        PickGreetingForEdgeRequest,
    ),
    # settlement
    (
        "settlement",
        "validate_placement",
        SettlementMechanicsService,
        ValidatePlacementRequest,
    ),
    (
        "settlement",
        "solve_utilities",
        SettlementMechanicsService,
        SolveUtilitiesRequest,
    ),
    (
        "settlement",
        "tick_simulation",
        SettlementMechanicsService,
        TickSimulationRequest,
    ),
    ("settlement", "supply_sharing", SettlementMechanicsService, SupplySharingRequest),
    # magic
    ("magic", "can_cast", MagicMechanicsService, CanCastRequest),
    ("magic", "pay_cast", MagicMechanicsService, PayCastRequest),
    ("magic", "compose_spell", MagicMechanicsService, ComposeSpellRequest),
    ("magic", "validate_teleport", MagicMechanicsService, ValidateTeleportRequest),
    (
        "magic",
        "portal_velocity_transform",
        MagicMechanicsService,
        PortalVelocityTransformRequest,
    ),
    ("magic", "shield_apply_damage", MagicMechanicsService, ShieldApplyDamageRequest),
    # camera
    ("camera", "compute_rig_pose", CameraMechanicsService, ComputeRigPoseRequest),
    ("camera", "smooth_step", CameraMechanicsService, SmoothStepRequest),
    ("camera", "boom_collide", CameraMechanicsService, BoomCollideRequest),
    # animation
    ("animation", "evaluate_graph", AnimationMechanicsService, EvaluateGraphRequest),
    ("animation", "stride_phase", AnimationMechanicsService, StridePhaseRequest),
    ("animation", "ik_solve", AnimationMechanicsService, IkSolveRequest),
    ("animation", "emote_encode", AnimationMechanicsService, EmoteEncodeRequest),
    ("animation", "emote_decode", AnimationMechanicsService, EmoteDecodeRequest),
    # creatures
    ("creatures", "taming_evaluate", CreaturesMechanicsService, TamingEvaluateRequest),
    ("creatures", "taming_step", CreaturesMechanicsService, TamingStepRequest),
    ("creatures", "npc_schedule_at", CreaturesMechanicsService, NpcScheduleAtRequest),
    ("creatures", "npc_tick_needs", CreaturesMechanicsService, NpcTickNeedsRequest),
    ("creatures", "swarm_step", CreaturesMechanicsService, SwarmStepRequest),
    # time (ephemeris alias omitted — see module docstring)
    ("time", "clock_advance", TimeMechanicsService, ClockAdvanceRequest),
    ("time", "ephemeris_at", TimeMechanicsService, EphemerisRequest),
    ("time", "boundaries_between", TimeMechanicsService, BoundariesBetweenRequest),
    # mods
    ("mods", "validate_manifest", ModsMechanicsService, ValidateManifestRequest),
    ("mods", "resolve_load_order", ModsMechanicsService, ResolveLoadOrderRequest),
    ("mods", "profile_roundtrip", ModsMechanicsService, ProfileRoundtripRequest),
    ("mods", "sandbox_dispatch", ModsMechanicsService, SandboxDispatchRequest),
    # nemesis
    ("nemesis", "generate_nemesis", NemesisMechanicsService, GenerateNemesisRequest),
    ("nemesis", "apply_memory_event", NemesisMechanicsService, ApplyMemoryEventRequest),
    ("nemesis", "brand_dominance", NemesisMechanicsService, BrandDominanceRequest),
    ("nemesis", "tick_offscreen", NemesisMechanicsService, TickOffscreenRequest),
    # nemesis expansions (L2-ROUTES-01 / L2-EXPOSE-02; stateless — nemesis
    # / army / PIS-counter dicts threaded by the caller, nemesis NOT in
    # _STATEFUL_SEGMENTS)
    (
        "nemesis",
        "resolve_interrogation",
        NemesisMechanicsService,
        ResolveInterrogationRequest,
    ),
    ("nemesis", "order_outcome", NemesisMechanicsService, OrderOutcomeRequest),
    (
        "nemesis",
        "vendetta_ambush_schedule",
        NemesisMechanicsService,
        VendettaAmbushScheduleRequest,
    ),
    (
        "nemesis",
        "record_tactic_interaction",
        NemesisMechanicsService,
        RecordTacticInteractionRequest,
    ),
    (
        "nemesis",
        "suggest_trait_mutations",
        NemesisMechanicsService,
        SuggestTraitMutationsRequest,
    ),
    (
        "nemesis",
        "adaptation_summary",
        NemesisMechanicsService,
        AdaptationSummaryRequest,
    ),
    (
        "nemesis",
        "resolve_fortress_assault",
        NemesisMechanicsService,
        ResolveFortressAssaultRequest,
    ),
    ("nemesis", "select_bark", NemesisMechanicsService, SelectBarkRequest),
    # shaming (L2-ROUTES-07 / EXP-P2-32; stateless — nemesis dict parsed
    # fresh per call and the updated dict threaded by the caller,
    # nemesis NOT in _STATEFUL_SEGMENTS)
    ("nemesis", "apply_shaming", NemesisMechanicsService, ApplyShamingRequest),
    # quests
    ("quests", "pick_encounter", QuestsMechanicsService, PickEncounterRequest),
    ("quests", "generate_quest", QuestsMechanicsService, GenerateQuestRequest),
    (
        "quests",
        "evaluate_dialogue_conditions",
        QuestsMechanicsService,
        EvaluateDialogueRequest,
    ),
    ("quests", "rumour_tick", QuestsMechanicsService, RumourTickRequest),
    # quests lore codex + rumour surfacing (L2-ROUTES-04 / EXP-P2-12;
    # stateless — codex entries / rumours lists dict-threaded by the
    # caller, quests NOT in _STATEFUL_SEGMENTS)
    ("quests", "seed_lore_codex", QuestsMechanicsService, SeedLoreCodexRequest),
    (
        "quests",
        "apply_lore_discovery",
        QuestsMechanicsService,
        ApplyLoreDiscoveryRequest,
    ),
    ("quests", "lore_codex_view", QuestsMechanicsService, LoreCodexViewRequest),
    ("quests", "surface_rumour", QuestsMechanicsService, SurfaceRumourRequest),
    # loot
    ("loot", "resolve_drops", LootMechanicsService, ResolveDropsRequest),
    ("loot", "expected_value", LootMechanicsService, ExpectedValueRequest),
    ("loot", "register_table", LootMechanicsService, RegisterTableRequest),
    ("loot", "list_builtin_tables", LootMechanicsService, _ListBuiltinTablesRequest),
    # economy (VendorTradeRequest shared by vendor_buy/vendor_sell)
    ("economy", "vendor_quote", EconomyMechanicsService, VendorQuoteRequest),
    ("economy", "vendor_buy", EconomyMechanicsService, VendorTradeRequest),
    ("economy", "vendor_sell", EconomyMechanicsService, VendorTradeRequest),
    ("economy", "board_place_order", EconomyMechanicsService, BoardPlaceOrderRequest),
    ("economy", "board_match_tick", EconomyMechanicsService, BoardMatchTickRequest),
    ("economy", "caravan_plan", EconomyMechanicsService, CaravanPlanRequest),
    ("economy", "ledger_identity", EconomyMechanicsService, LedgerIdentityRequest),
    # ledger persistence (TF-ECON-03b, expansions2.LedgerStore; economy is
    # STATEFUL for these rows — see _STATEFUL_SEGMENTS docstring note)
    ("economy", "ledger_append", EconomyMechanicsService, LedgerAppendRequest),
    ("economy", "ledger_replay", EconomyMechanicsService, LedgerReplayRequest),
    ("economy", "ledger_snapshot", EconomyMechanicsService, LedgerSnapshotRequest),
    ("economy", "ledger_verify", EconomyMechanicsService, LedgerVerifyRequest),
    # vendor price breakdown (L2-ROUTES-04 / EXP-P2-11; route-local
    # request model — see _VendorPriceBreakdownRequest; economy is
    # already STATEFUL via _STATEFUL_SEGMENTS, harmless here — the
    # breakdown method is pure dict-in/dict-out)
    (
        "economy",
        "vendor_price_breakdown",
        EconomyMechanicsService,
        _VendorPriceBreakdownRequest,
    ),
    # cosmetics
    ("cosmetics", "catalogue_list", CosmeticsMechanicsService, CatalogueListRequest),
    ("cosmetics", "resolve_skin", CosmeticsMechanicsService, ResolveSkinRequest),
    (
        "cosmetics",
        "validate_decoration",
        CosmeticsMechanicsService,
        ValidateDecorationRequest,
    ),
    ("cosmetics", "pack_price", CosmeticsMechanicsService, PackPriceRequest),
    (
        "cosmetics",
        "collection_status",
        CosmeticsMechanicsService,
        CollectionStatusRequest,
    ),
    # pack versions (L2-ROUTES-04 / EXP-P2-13; stateless — packs list
    # threaded by the caller, cosmetics NOT in _STATEFUL_SEGMENTS)
    ("cosmetics", "pack_versions", CosmeticsMechanicsService, PackVersionsRequest),
    # vfx
    ("vfx", "emitter_step", VfxMechanicsService, EmitterStepRequest),
    ("vfx", "blast_calc", VfxMechanicsService, BlastCalcRequest),
    ("vfx", "fire_step", VfxMechanicsService, FireStepRequest),
    ("vfx", "water_depth_color", VfxMechanicsService, WaterDepthColorRequest),
    # destruction
    ("destruction", "apply_delta", DestructionMechanicsService, ApplyDeltaRequest),
    (
        "destruction",
        "validate_delta_log",
        DestructionMechanicsService,
        ValidateDeltaLogRequest,
    ),
    (
        "destruction",
        "collapse_order",
        DestructionMechanicsService,
        CollapseOrderRequest,
    ),
    # clothwear (mechanics/physics/clothwear — bare segment, see docstring)
    ("clothwear", "garment_step", ClothwearMechanicsService, GarmentStepRequest),
    (
        "clothwear",
        "apply_garment_damage",
        ClothwearMechanicsService,
        GarmentDamageRequest,
    ),
    ("clothwear", "repair_quote", ClothwearMechanicsService, RepairQuoteRequest),
    # softbody (mechanics/physics/softbody)
    ("softbody", "hair_step", SoftbodyMechanicsService, HairStepRequest),
    ("softbody", "cloth_step", SoftbodyMechanicsService, ClothStepRequest),
    ("softbody", "jiggle_step", SoftbodyMechanicsService, JiggleStepRequest),
    # sandbox (mechanics/physics/sandbox)
    ("sandbox", "validate_build", SandboxMechanicsService, ValidateBuildRequest),
    ("sandbox", "joint_impulse", SandboxMechanicsService, JointImpulseRequest),
    ("sandbox", "device_output", SandboxMechanicsService, DeviceOutputRequest),
    # ui
    ("ui", "stack_ops", UiMechanicsService, StackOpsRequest),
    ("ui", "lockpick_attempt", UiMechanicsService, LockpickAttemptRequest),
    ("ui", "hacking_guess", UiMechanicsService, HackingGuessRequest),
    ("ui", "hud_emit", UiMechanicsService, HudEmitRequest),
    # crafting
    ("crafting", "craft_recipe", CraftingMechanicsService, CraftRecipeRequest),
    ("crafting", "discover_mix", CraftingMechanicsService, DiscoverMixRequest),
    ("crafting", "cook_item", CraftingMechanicsService, CookItemRequest),
    ("crafting", "temper_item", CraftingMechanicsService, TemperItemRequest),
    # crafting queued production + settlement consumers (TF-CRAFT-01c,
    # TF-CRAFT-01b stateless facade; queue dicts in/out per request —
    # crafting stays OUT of _STATEFUL_SEGMENTS, see module docstring)
    ("crafting", "queue_enqueue", CraftingMechanicsService, QueueEnqueueRequest),
    ("crafting", "queue_tick", CraftingMechanicsService, QueueTickRequest),
    ("crafting", "queue_cancel", CraftingMechanicsService, QueueCancelRequest),
    ("crafting", "queue_rush", CraftingMechanicsService, QueueRushRequest),
    (
        "crafting",
        "consume_production",
        CraftingMechanicsService,
        ConsumeProductionRequest,
    ),
    ("crafting", "staffing_demand", CraftingMechanicsService, StaffingDemandRequest),
    (
        "crafting",
        "input_starvation",
        CraftingMechanicsService,
        InputStarvationRequest,
    ),
    # dishonored
    ("dishonored", "blink_resolve", DishonoredMechanicsService, BlinkResolveRequest),
    ("dishonored", "chaos_compute", DishonoredMechanicsService, ChaosComputeRequest),
    ("dishonored", "gadget_resolve", DishonoredMechanicsService, GadgetResolveRequest),
    (
        "dishonored",
        "bonecharm_equip",
        DishonoredMechanicsService,
        BonecharmEquipRequest,
    ),
    # terraforge networks service
    ("networks", "delineate_basins", NetworksMechanicsService, DelineateBasinsRequest),
    ("networks", "build_road_graph", NetworksMechanicsService, BuildRoadGraphRequest),
    (
        "networks",
        "validate_travel_graph",
        NetworksMechanicsService,
        ValidateTravelGraphRequest,
    ),
    ("networks", "unified_path", NetworksMechanicsService, UnifiedPathRequest),
    # farming (INT-3d)
    ("farming", "tick_day", FarmingMechanicsService, TickDayRequest),
    ("farming", "harvest", FarmingMechanicsService, HarvestRequest),
    ("farming", "growth_factor", FarmingMechanicsService, GrowthFactorRequest),
    # farming work orders (L2-ROUTES-12 / EXP-P2-51; stateless —
    # FarmingMechanicsService has no __init__ / instance state, a fresh
    # FarmSim is built per call inside the service/foundation, and the
    # order/plot dicts are deep-copied in and threaded by the caller
    # between POSTs, farming NOT in _STATEFUL_SEGMENTS)
    (
        "farming",
        "advance_work_order",
        FarmingMechanicsService,
        AdvanceWorkOrderRequest,
    ),
    (
        "farming",
        "tick_work_orders",
        FarmingMechanicsService,
        TickWorkOrdersRequest,
    ),
    # sailing (INT-3d)
    ("sailing", "boat_speed", SailingMechanicsService, BoatSpeedRequest),
    ("sailing", "step_ship", SailingMechanicsService, StepShipRequest),
    ("sailing", "can_board", SailingMechanicsService, CanBoardRequest),
    # epidemic (INT-3d)
    ("epidemic", "simulate_run", EpidemicMechanicsService, SimulateRunRequest),
    ("epidemic", "estimate_r_eff", EpidemicMechanicsService, EstimateReffRequest),
    ("epidemic", "seed_and_cure", EpidemicMechanicsService, SeedAndCureRequest),
    # food_web (INT-3d)
    ("food_web", "coupled_tick", FoodWebMechanicsService, CoupledTickRequest),
    ("food_web", "ecosystem_step", FoodWebMechanicsService, EcosystemStepRequest),
    ("food_web", "keystone_removal", FoodWebMechanicsService, KeystoneRemovalRequest),
    # terraforge weather (INT-3d)
    ("weather", "step_weather", WeatherMechanicsService, StepWeatherRequest),
    ("weather", "spawn_fronts", WeatherMechanicsService, SpawnFrontsRequest),
    ("weather", "front_influence", WeatherMechanicsService, FrontInfluenceRequest),
    # time expansions2 (INT-3d)
    ("time", "subscribers_due", TimeMechanicsService, SubscribersDueRequest),
    ("time", "subscriber_active", TimeMechanicsService, SubscriberActiveRequest),
    (
        "time",
        "subscribers_due_for_epochs",
        TimeMechanicsService,
        SubscribersDueForEpochsRequest,
    ),
    # dishonored expansions2 (INT-3d)
    ("dishonored", "classify_kill", DishonoredMechanicsService, ClassifyKillRequest),
    (
        "dishonored",
        "apply_attribution",
        DishonoredMechanicsService,
        ApplyAttributionRequest,
    ),
    ("dishonored", "detect_rampage", DishonoredMechanicsService, DetectRampageRequest),
    # equipment (INT-3e; list_catalogue binds the route-local model)
    (
        "equipment",
        "list_catalogue",
        WeaponCustomizationService,
        _ListEquipmentCatalogueRequest,
    ),
    (
        "equipment",
        "validate_only",
        WeaponCustomizationService,
        ValidateWeaponBuildRequest,
    ),
    (
        "equipment",
        "resolve_build",
        WeaponCustomizationService,
        ResolveWeaponBuildRequest,
    ),
    # attribute scaling (L2-ROUTES-04 / EXP-P2-17; stateless —
    # WeaponCustomizationService has no __init__ / instance state,
    # equipment NOT in _STATEFUL_SEGMENTS)
    ("equipment", "scale_build", WeaponCustomizationService, ScaleWeaponBuildRequest),
    # character (INT-3g, stateless facade over CharacterCustomizationService)
    (
        "character",
        "list_outfit_catalogue",
        CharacterMechanicsService,
        ListOutfitCatalogueRequest,
    ),
    (
        "character",
        "validate_wardrobe",
        CharacterMechanicsService,
        ValidateWardrobeRequest,
    ),
    ("character", "apply_equip", CharacterMechanicsService, ApplyEquipRequest),
    ("character", "dye_resolve", CharacterMechanicsService, DyeResolveRequest),
    # wardrobe favourite / loadout slots (L2-ROUTES-05 / EXP-P2-19;
    # stateless — __init__ stores only the delegate, the loadout
    # methods run pure expansions2 fns over a copy of the caller's
    # wardrobe dict and return resulting_state to thread; character
    # NOT in _STATEFUL_SEGMENTS)
    (
        "character",
        "set_saved_outfit_favourite",
        CharacterMechanicsService,
        SetSavedOutfitFavouriteRequest,
    ),
    (
        "character",
        "assign_loadout_slot",
        CharacterMechanicsService,
        AssignLoadoutRequest,
    ),
    (
        "character",
        "clear_loadout_slot",
        CharacterMechanicsService,
        ClearLoadoutRequest,
    ),
    ("character", "loadout_view", CharacterMechanicsService, LoadoutViewRequest),
    # collaboration (INT-3g, STATEFUL — module-level singleton, see docstring)
    (
        "collaboration",
        "join_presence",
        CollaborationMechanicsService,
        JoinPresenceRequest,
    ),
    (
        "collaboration",
        "heartbeat",
        CollaborationMechanicsService,
        HeartbeatPresenceRequest,
    ),
    (
        "collaboration",
        "acquire_lock",
        CollaborationMechanicsService,
        AcquireLockRequest,
    ),
    ("collaboration", "append_op", CollaborationMechanicsService, AppendOpRequest),
    # minigames (INT-3g, STATEFUL — module-level singleton, see docstring)
    ("minigames", "escrow_stakes", MinigamesMechanicsService, EscrowStakesRequest),
    ("minigames", "create_session", MinigamesMechanicsService, CreateSessionRequest),
    ("minigames", "apply_move", MinigamesMechanicsService, ApplyMoveRequest),
    ("minigames", "settle_session", MinigamesMechanicsService, SettleSessionRequest),
    # multiplayer (INT-3g, stateless pure dicts)
    ("multiplayer", "make_envelope", MultiplayerMechanicsService, MakeEnvelopeRequest),
    (
        "multiplayer",
        "validate_envelope",
        MultiplayerMechanicsService,
        ValidateEnvelopeRequest,
    ),
    ("multiplayer", "arbitrate", MultiplayerMechanicsService, ArbitrateRequest),
    (
        "multiplayer",
        "transfer_claim",
        MultiplayerMechanicsService,
        TransferClaimRequest,
    ),
    # ratings/tickets (L2-ROUTES-07 / EXP-P2-30; stateless — rating
    # records / tickets are plain dicts threaded by the caller,
    # multiplayer NOT in _STATEFUL_SEGMENTS)
    (
        "multiplayer",
        "new_rating_record",
        MultiplayerMechanicsService,
        NewRatingRecordRequest,
    ),
    (
        "multiplayer",
        "apply_rating_result",
        MultiplayerMechanicsService,
        ApplyRatingResultRequest,
    ),
    ("multiplayer", "make_ticket", MultiplayerMechanicsService, MakeTicketRequest),
    ("multiplayer", "form_matches", MultiplayerMechanicsService, FormMatchesRequest),
    # vehicles (INT-3h, STATEFUL — module-level singleton, see docstring;
    # customization stays on customization_router, not duplicated here)
    ("vehicles", "create_vehicle", VehiclesMechanicsService, CreateVehicleRequest),
    ("vehicles", "step_vehicle", VehiclesMechanicsService, StepVehicleRequest),
    ("vehicles", "apply_damage", VehiclesMechanicsService, ApplyDamageRequest),
    # llm-dialogue (L2-ROUTES-05 / EXP-P2-25; new kebab segment —
    # legacy underscore segments ai_agents/food_web keep their URLs;
    # stateless — LlmDialogueMechanicsService has no __init__ /
    # instance state, the assembled packet dict is threaded by the
    # caller; NOT in _STATEFUL_SEGMENTS)
    (
        "llm-dialogue",
        "assemble_context",
        LlmDialogueMechanicsService,
        AssembleContextRequest,
    ),
    (
        "llm-dialogue",
        "generate_template_line",
        LlmDialogueMechanicsService,
        GenerateTemplateLineRequest,
    ),
    # detective (L2-ROUTES-06 / L2-EXPOSE-05; new segment — no
    # collision with the existing segments; stateless —
    # DetectiveMechanicsService has no __init__ / instance state,
    # case/clue/link/solution dicts are deep-copied per call and the
    # resulting case dict is threaded by the caller; NOT in
    # _STATEFUL_SEGMENTS)
    ("detective", "collect_clue", DetectiveMechanicsService, CollectClueRequest),
    (
        "detective",
        "deduction_report",
        DetectiveMechanicsService,
        DeductionReportRequest,
    ),
    (
        "detective",
        "accusation_score",
        DetectiveMechanicsService,
        AccusationScoreRequest,
    ),
    ("detective", "case_report", DetectiveMechanicsService, CaseReportRequest),
    # assets acceptance (L2-ROUTES-14 / EXP-P2-56; new segment — no
    # collision with the existing segments (audited: no "/assets/"
    # rows pre-slice); stateless — AssetsMechanicsService has no
    # __init__ / instance state, acceptance evaluation is pure over
    # the caller's manifest dict(s) deep-copied per call, gate
    # failures are quarantine data, assets NOT in _STATEFUL_SEGMENTS.
    # ValidateManifestRequest aliased (mods name collision), see the
    # module docstring)
    (
        "assets",
        "evaluate_acceptance",
        AssetsMechanicsService,
        EvaluateAcceptanceRequest,
    ),
    (
        "assets",
        "evaluate_fixture_harness",
        AssetsMechanicsService,
        FixtureHarnessRequest,
    ),
    (
        "assets",
        "validate_manifest",
        AssetsMechanicsService,
        AssetsValidateManifestRequest,
    ),
    ("assets", "preset_catalogue", AssetsMechanicsService, PresetCatalogueRequest),
)


# Instance-stateful segments (INT-3g; vehicles added INT-3h; economy
# added TF-ECON-03b): their service owns the presence/lock/oplog
# registries, the SessionManager, the {vehicle_id: (FixedStepVehicle,
# DamageModel)} registry, or — for economy — the LedgerStore-per-root
# cache + append lock behind the ledger-persistence rows, so the
# instance must outlive a single HTTP request. ``stealth`` / ``nemesis``
# (L2-ROUTES-01) and ``social`` (L2-ROUTES-02) are deliberately absent —
# all three facades are stateless (no ``__init__``, no instance
# mutation beyond the static ``_run`` helper; ledger/counter/nemesis
# and loans/bonds/gossip/lifecycle dicts are threaded by the caller).
# ``combat`` (L2-ROUTES-03) is likewise deliberately absent — no
# ``__init__``, no instance mutation beyond the static ``_run`` helper;
# meter_state / tag_state / buffer dicts are threaded by the caller
# and rebuilt per call.
# ``cosmetics`` / ``quests`` / ``equipment`` (L2-ROUTES-04) are
# likewise deliberately absent — no ``__init__``, no instance mutation
# (cosmetics/quests beyond the static ``_run`` helper); packs /
# codex-entries / rumours lists are threaded by the caller, and
# ``scale_build`` is pure over module-level catalogue data.
# ``combat`` (L2-ROUTES-05 martial row), ``character`` (L2-ROUTES-05
# loadout rows) and the new ``llm-dialogue`` segment are likewise
# deliberately absent — no instance mutation (combat/llm-dialogue
# beyond the static ``_run`` helper; character stores only the
# delegate and its loadout methods bypass it); state/defense,
# wardrobe and packet dicts are threaded by the caller.
# ``economy`` is already present (ledger rows); its pure
# ``vendor_price_breakdown`` row simply shares that singleton.
# ``detective`` (L2-ROUTES-06) is likewise deliberately absent — no
# ``__init__``, no instance mutation beyond the static ``_run``
# helper; case/clue/link/solution dicts are threaded by the caller.
# ``nemesis`` ``apply_shaming`` and ``multiplayer`` ratings/tickets
# (L2-ROUTES-07) are likewise deliberately absent — no ``__init__`` /
# no instance mutation (multiplayer beyond the static ``_run``
# helper); nemesis / rating-record / ticket dicts are threaded by
# the caller.
# ``traversal`` wrap rows (L2-ROUTES-11) are likewise deliberately
# absent — no ``__init__``, no instance mutation beyond the static
# ``_run`` helper; the rope state dict is threaded by the caller.
# ``farming`` work-order rows (L2-ROUTES-12) are likewise absent —
# no ``__init__``, no instance mutation beyond the static ``_run``
# helper; order/plot dicts are threaded by the caller and a fresh
# ``FarmSim`` is built per call.
# ``combat`` melee-sequence row (L2-ROUTES-13) is likewise absent —
# no ``__init__``, no instance mutation beyond the static ``_run``
# helper; the combo and press rows are resolved fresh per call.
# ``assets`` acceptance rows (L2-ROUTES-14) are likewise absent —
# no ``__init__``, no instance mutation beyond the static ``_run``
# helper; manifest dict(s) are threaded by the caller and deep-copied
# per call, evaluation is pure over them.
# See module docstring.
_STATEFUL_SEGMENTS = frozenset({"collaboration", "economy", "minigames", "vehicles"})
_SERVICE_SINGLETONS: dict[type, Any] = {}


def _service_for(segment: str, service_class: type) -> Any:
    """Resolve the service instance for one row.

    Stateful segments get the lazily-created per-class module
    singleton (created on first request, reused thereafter);
    every other segment keeps the INT-3c per-request instantiation.
    """
    if segment not in _STATEFUL_SEGMENTS:
        return service_class()
    service = _SERVICE_SINGLETONS.get(service_class)
    if service is None:
        service = service_class()
        _SERVICE_SINGLETONS[service_class] = service
    return service


def _make_handler(
    segment: str,
    service_class: type,
    method_name: str,
    request_model: type[BaseModel],
    endpoint_name: str,
) -> Any:
    """Build one thin endpoint: parse -> one service call -> dict out."""

    def handler(request: Any) -> dict[str, Any]:
        try:
            return getattr(_service_for(segment, service_class), method_name)(
                **request.model_dump()
            )
        except GameEngineError as exc:
            raise _http_error(exc) from exc

    handler.__name__ = endpoint_name
    handler.__qualname__ = endpoint_name
    # FastAPI resolves the body model from __annotations__; the real
    # annotation is the per-row service-layer request model.
    handler.__annotations__ = {"request": request_model, "return": dict[str, Any]}
    return handler


for _segment, _method_name, _service_class, _request_model in _ROUTE_TABLE:
    _endpoint_name = f"{_segment}_{_method_name}"
    router.post(f"/{_segment}/{_method_name.replace('_', '-')}")(
        _make_handler(
            _segment, _service_class, _method_name, _request_model, _endpoint_name
        )
    )

__all__ = ["router"]
