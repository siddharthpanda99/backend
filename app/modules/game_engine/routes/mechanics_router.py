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
WAVE0-2/6-ROUTES adds 89 rows (255 -> 344 routes) registering the
Wave 0-2/6 mechanics facades (``docs/research/game-mechanics-gap.md``
§8 waves 0-2 + 6, serialized integration step): ``save`` (5 rows over
``SaveMechanicsService``), ``events`` (6 over
``EventsMechanicsService``), ``survival`` (7 over
``SurvivalMechanicsService``), ``inventory`` (6 over
``InventoryMechanicsService``), ``security`` (14 over
``SecurityMechanicsService``), ``crowd`` (8 over
``CrowdMechanicsService``), ``hunting`` (9 over
``HuntingMechanicsService``), ``law`` (13 over
``LawMechanicsService``), ``factions`` (6 over
``FactionTickService``), ``psych`` (5 over
``PsychMechanicsService``), ``discovery`` (5 over
``DiscoveryLedgerService`` — the ``quests`` ledger facade, on its own
segment so the pre-existing ``quests`` lifetime is untouched) and
``vehicles-combat`` (5 over ``VehicleCombatMechanicsService`` — own
segment because ``vehicles/apply-damage`` already belongs to
``VehiclesMechanicsService``). Excluded deliberately (see Signature
deviations): callable-taking ops (``save.register_migration``,
``events.subscribe``), test-only resets (``hunting.reset_state``,
``vehicles-combat.reset_state`` — no @node either), the
``discovery_progress`` alias of ``completeness`` (the ephemeris
precedent), and the @node-only pure surfaces with no ``service_api``
facade to bind (``character/combat`` bullet-time verbs,
``combat/customization`` pure catalogue fns — weapon/vehicle
customization proper already lives on ``customization_router`` and
the ``equipment`` segment, never duplicated here).
WAVE0-2/6-ROUTES-R2 adds 15 rows (344 -> 359 routes) registering the
round-2 facades: ``mining`` (11 rows over ``MiningMechanicsService``,
``mechanics/mining/service_api.py``) and ``cosmos`` (4 rows over
``CosmosMechanicsService``, ``terraforge/cosmos/service_api.py`` —
star systems/orbits, cube-sphere surfaces, atmospheres; gated inside
the service by ``TERRAFORGE_COSMOS_ENABLED``, parent-chained to
``GAME_ENGINE_ENABLED``, like every other segment's service-level
gate). Excluded deliberately (see Signature deviations): the
``cosmos.system_at_tick`` alias of ``get_system_at_tick`` (the
ephemeris precedent) and ``cosmos.clear_registry`` (a test-isolation
helper, the ``reset_state`` precedent — no @node either); mining has
no alias/helper surface to exclude — all 11 public methods bind.
WAVE5C-ROUTES adds 8 rows (359 -> 367 routes) registering the
``space`` segment over ``SpaceMechanicsService``
(``mechanics/space/service_api.py`` — ship registry, rocket-equation
burn planning/application, Kepler propagation, refuel, seeded salvage
scan/claim; gated inside the service by ``GAME_ENGINE_ENABLED``
directly, no sub-flag). Excluded deliberately (see Signature
deviations): the ``propagate`` brief-alias of ``propagate_ship``
(the ephemeris precedent) and ``clear_registry`` (the
``reset_state``/cosmos test-isolation helper precedent — no @node
either); the other 8 public methods bind.
MECHANICS-R4-ROUTES adds 27 rows (367 -> 394 routes) registering the
round-4 facades: ``medical`` (3 rows over ``MedicalMechanicsService``,
``mechanics/medical/service_api.py`` — triage / apply-treatment /
tick-patient; *stateless*, see below), ``missions`` (8 rows over
``MissionGraphService``, ``mechanics/quests/service_api_missions.py``
— register-graph / record-fact / get-facts / available-missions /
resolve-outcomes / get-mission-state / dump-state / load-state;
*stateful*) and ``detective-evidence`` (16 rows over
``DetectiveEvidenceService``, ``mechanics/detective/service_api_evidence.py``
— the 7 ``custody_*`` + 5 ``surveillance_*`` + 4 ``hypothesis_*`` methods;
*stateful*, own kebab segment beside the pre-existing stateless
``detective`` segment). Excluded deliberately (see Signature
deviations): the ``missions.set_fact`` alias of ``record_fact`` (the
ephemeris precedent) and ``detective-evidence``'s module-level
``reset_default_detective_evidence_service`` test-isolation helper
(the ``reset_state`` precedent — no @node route either). Every round-4
service gates on ``GAME_ENGINE_ENABLED`` inside the service; the
router adds no second gate.
MECHANICS-R5-ROUTES adds 87 rows (394 -> 481 routes) registering the
round-5 facades, every one stateful (router-local singletons via
``_STATEFUL_SEGMENTS`` — each service owns instance registries its
op sequences depend on between POSTs): ``table-games`` (8 rows over
``TableGamesService``, ``mechanics/minigames/service_api_table.py`` —
the service_api layer defines no request models, so every method
binds a route-local model; gated inside the service by
``GAME_MECHANICS_TABLE_GAMES_ENABLED``, parent-chained), ``mobility``
(4 over ``MobilityMechanicsService``), ``training`` (6 over
``SurvivalTrainingService`` — no service request models, route-local
models bind), ``rpg-condition`` (3 over ``RpgConditionService``),
``combat-flanking`` (15 over ``CombatFlankingService`` — no service
request models, route-local models bind; gated by
``GAME_ENGINE_ENABLED``), ``stealth-sensors`` (5 over
``SensorContractService`` — route-local models bind),
``factions-logistics`` (10 over ``LogisticsService`` incl.
dump/load-state), ``infection-mutations`` (4 over ``MutationService``),
``destruction-nav`` (11 over ``DestructionNavService`` — see below),
``law-evidence`` (14 over ``LawEvidenceService``) and ``builds``
(7 over ``BuildsMechanicsService`` incl. dump/load-state routes).
Excluded deliberately (see Signature deviations): ``flanking.reset``
(the ``reset_state`` precedent), the ``mobility`` / ``training`` /
``rpg-condition`` host dump/load ops (not in the FE hooks' facades),
the ``law-evidence.record_crime_heat`` alias and its host
export/restore-state ops, and the remaining ``DestructionNavService``
ops the FE nav hook does not consume (``configure_grid`` /
``register_debris`` / ``apply_collapse_event`` / ``clear_debris`` /
``is_reachable``). The ``destruction-nav`` segment did not exist in
this router before this slice (verified as-read: only the stateless
``destruction`` segment was registered), so this slice creates it
with the 11 ops the on-disk FE hook
``mechanics/destructionnav/hooks/useDestructionNav.ts`` specifies —
a superset of the 5 newest ops (``repair_cells`` + dump/load/
persist/restore). Its router singleton is constructed with
``snapshot_store=get_default_save_service()`` (see ``_service_for``)
so ``persist_snapshot`` / ``restore_snapshot`` are wired to the save
registry instead of typed-erroring not-configured.
SETTLEMENT-BUILDER-ROUTES adds 17 rows (481 -> 498 routes) completing
the existing ``settlement`` segment over ``SettlementMechanicsService``
(``mechanics/settlement/service_api.py``): the 8 supply-lines/themes
rows (``transport-report-to-supply-edges`` / ``shared-stocks-by-class`` /
``cover-deficit`` / ``settlement-theme-catalogue`` /
``settlement-themes-for`` / ``settlement-theme-by-id`` /
``catalogue-is-disjoint-from-ssot-c`` / ``select-settlement-theme``),
the 8 builder rows (``building-catalogue`` / ``building-def-by-id`` /
``settlement-presets`` / ``adapt-parcel`` / ``place-building`` /
``store-building`` / ``scrap-building`` / ``move-building``, gated inside
the service by ``SETTLEMENT_BUILDER_ENABLED`` parent-chained to
``GAME_ENGINE_ENABLED``) and ``restore-on-start`` (the builder
persistence host op; ``profile_id`` rides the builder request models'
explicit field into the service). The segment joins
``_STATEFUL_SEGMENTS``: the router singleton owns the settlement
persistence store (in-memory by default; durable when the service is
constructed with a ``db_url``) that ``restore-on-start`` reads across
POSTs — the stateless sim rows are unaffected by sharing it.
``building-catalogue`` binds the shared ``_TenantOnlyRequest``
(tenant-only method, no service request model — the loot/equipment
empty-body pattern); every other new row binds its service request
model verbatim (audited).
WORLD-HOST-ROUTES adds 2 rows (498 -> 500 routes) registering the
``world-host`` segment over ``WorldHostService``
(``mechanics/host/service_api.py`` — ``tick_world`` / ``get_world_state``
only; both bind their service request models ``TickWorldRequest`` /
``GetWorldStateRequest`` verbatim, audited). Excluded deliberately
(see Signature deviations): ``dump_state`` / ``load_state`` /
``register_adapter`` (and ``unregister_adapter`` /
``restore_from_snapshots``) are host ops per the host ``service_api``
docstring — composition-time / persistence-seam operations with no
``@node`` wrapper, never HTTP-callable — while only the two tenant
ops above are reachable over the wire. The segment joins
``_STATEFUL_SEGMENTS``: its router singleton is the host composition
root ``get_default_host()`` (see ``_service_for``), so every tick
runs the same wired subsystem adapters and the same world state
across POSTs.
WORLD-HOST-PERSISTENCE wiring: the ``survival`` and ``psych``
router singletons are constructed in ``_service_for`` with
``snapshot_store=get_default_save_service()`` (lazy import inside the
factory, avoiding import cycles at router load) and
``restore_from_snapshots()`` is called exactly once at singleton
creation. That restore call is guarded (try/except + warning log):
a restore failure — damaged snapshot, store unavailable, flag off
at first request — must never break router startup; the singleton
is kept with whatever in-memory state it has and later ops gate /
persist through the normal service paths.
DETECTIVE-TICK-ROUTES adds 1 row (500 -> 501 routes) on the existing
``detective`` segment over ``DetectiveTickService``
(``mechanics/detective/service_api_tick.py`` — ``tick-case``,
@node ``game_engine.detective_tick_case``). The service binds its
``TickCaseRequest`` model verbatim (audited: ``case`` / ``tick`` /
``links`` / ``solution`` / ``previous_tick`` / ``expiry_window_ticks``
/ ``tenant_id`` exactly the ``tick_case`` signature) and is
*stateless* like ``DetectiveMechanicsService`` (no ``__init__`` /
no instance state; the case dict is threaded in/out by the caller
and carries its ``current_tick`` stamp), so ``detective`` stays
deliberately *not* in ``_STATEFUL_SEGMENTS``.
ACTIVITY-MINIGAME-ROUTES (T059 follow-up) adds 5 rows (501 -> 506
routes) on the existing ``ui`` segment over ``UiMechanicsService``
(``mechanics/ui/service_api.py`` — ``fishing-session-run`` /
``qte-generate-sequence`` / ``qte-evaluate`` / ``rhythm-generate-grid``
/ ``rhythm-score``, EXP-UI-07), binding their service request models
verbatim (audited: every request-model field is accepted by its
method). The segment stays *stateless* — ``UiMechanicsService``
defines no ``__init__`` and no method assigns instance state; the
activity methods rebuild a ``FishingSession`` / ``QteSequence`` /
``RhythmGrid`` per call from the caller's seed/params/script (the
docstrings' "stateless rebuild-then-apply" pattern), so ``ui`` stays
deliberately *not* in ``_STATEFUL_SEGMENTS``.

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
The Wave 0-2/6 segments (WAVE0-2/6-ROUTES) split the other way —
verified as-read in each ``service_api.py``: ``save`` (``_store`` /
``_profile_by_save`` dicts), ``events`` (owned ``EventBus``),
``survival`` / ``psych`` (per-profile state dicts), ``security``
(``_networks`` registry), ``crowd`` (``_agents`` registry), ``hunting``
(animals/carcasses/trails world), ``law`` (zones/units/profiles/
orders), ``factions`` (the ``FactionSystem`` holder used whenever
``state`` is omitted), ``discovery`` (the internal ``DiscoveryLedger``
used whenever ``records`` is omitted) and ``vehicles-combat``
(``_vehicles`` registry) all hold instance state its sequence-shaped
ops (create -> tick -> query) depend on between POSTs, so all eleven
join ``_STATEFUL_SEGMENTS`` (router-local singletons per service
class, the INT-3g mechanism — distinct instances from the facades'
``get_default_*`` @node singletons; a discovery record published to
the events bus therefore lands on the @node bus, not this router's
``events`` instance). ``inventory`` is the deliberate exception:
``InventoryMechanicsService`` defines no ``__init__`` and every op
takes the inventory ``state`` dict in and returns a fresh one to
thread (``add_item`` / ``remove_item`` / ``get_encumbrance`` /
``movement_stats`` / ``can_carry`` / ``transfer_to``), so it stays
per-request and out of ``_STATEFUL_SEGMENTS``.
``mining`` and ``cosmos`` (WAVE0-2/6-ROUTES-R2) are stateful the same
way — verified as-read in their ``service_api.py`` files:
``MiningMechanicsService.__init__`` owns the ``_deposits`` / ``_cells``
/ ``_surveyed`` / ``_packets`` / ``_lots`` registries plus the
packet/lot sequence counters its prospect -> extract -> refine flow
depends on between POSTs (its ``nodes.py`` likewise keeps a module
singleton), and ``CosmosMechanicsService.__init__`` owns the
``_systems`` registry plus the ``_surfaces`` mesh cache keyed by
(system, planet, resolution, amplitude, flattening) — so both join
``_STATEFUL_SEGMENTS`` (router-local singletons per service class,
distinct instances from the facades' ``get_default_*``/``_SERVICE``
@node singletons, the WAVE0-2/6 mechanism).
``space`` (WAVE5C-ROUTES) is stateful the same way — verified
as-read in ``mechanics/space/service_api.py``:
``SpaceMechanicsService.__init__`` owns the ``_ships`` registry plus
the ``_salvage`` registry its register -> plan/apply/propagate ->
scan -> claim flow depends on between POSTs (its ``nodes.py``
likewise keeps a module ``_SERVICE`` singleton) — so ``space`` joins
``_STATEFUL_SEGMENTS`` (router-local singleton per service class,
distinct from the facade's @node singleton, the mining/cosmos
mechanism).
``medical`` (MECHANICS-R4-ROUTES) is deliberately *not* stateful —
verified as-read in ``mechanics/medical/service_api.py``:
``MedicalMechanicsService`` defines no ``__init__`` and no method
assigns instance state — the only ``self`` use is the static ``_run``
logging helper; the patient travels as a plain ``to_dict()`` dict
in/out (deep-copied per call, never mutated), so the caller threads
the returned ``patient`` dict between POSTs (the detective/time
pattern its docstring declares). ``missions`` and
``detective-evidence`` (MECHANICS-R4-ROUTES) are stateful the same
way as ``space`` — verified as-read in their ``service_api`` files:
``MissionGraphService.__init__`` owns the registered ``MissionGraph``
plus the ``NarrativeFactStore`` and per-profile mission states its
register -> record-fact -> available/resolve flow depends on between
POSTs (its ``get_default_mission_graph_service`` @node singleton is a
distinct instance), and ``DetectiveEvidenceService.__init__`` owns
the custody-record list, the ``{camera_id: SurveillanceFeed}``
registry and the ``HypothesisEngine`` its custody/surveillance/
hypothesis sequences depend on between POSTs — so both join
``_STATEFUL_SEGMENTS`` (router-local singletons per service class,
the mining/cosmos/space mechanism).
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

RIG-INFO-ROUTES adds 1 row on the existing ``animation`` segment
(506 -> 507 routes): ``rig-info`` over the dedicated
``RigInfoService`` facade (``mechanics/animation/service_api_rig.py`` —
the combat-flanking precedent; ``AnimationMechanicsService`` is a
stateless pure dict-in/dict-out facade owning no file/DB access, so the
row binds the small facade that gates on ``GAME_ENGINE_ENABLED`` and
delegates to the morph-library GLB probe; ``animation`` stays OUT of
``_STATEFUL_SEGMENTS`` — the facade holds only an optional injected
morph service).

Error mapping at this boundary (rule 10, local copy of the
``terraforge_router`` ``_http_error`` pattern):
``FeatureDisabledError`` / ``MorphFeatureDisabledError`` -> 503;
``MorphNotFoundError`` -> 404 (rig-info's delegated morph errors);
``InvalidArgumentError`` -> 400 with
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
- ``hunting`` (WAVE0-2/6-ROUTES): the service request models name
  their first fields ``animal_id`` / ``carcass_id`` while
  ``apply_hit(animal, ...)`` / ``harvest(carcass, ...)`` take
  ``animal`` / ``carcass`` (the @node wrappers pass positionally), so
  the generated kwargs handler cannot bind them verbatim; route-local
  models ``_HuntingApplyHitRequest`` / ``_HuntingHarvestRequest``
  mirror the method signatures (``animal`` / ``carcass`` accept an id
  string, a dict, or an object — the service resolves all three).
  ``hunting.TickRequest`` is imported aliased as
  ``HuntingTickRequest`` (generic bare name, assets precedent).
- ``survival`` / ``psych`` (WAVE0-2/6-ROUTES): every method takes
  ``profile_id`` (default ``"default"``) but no request model declares
  it; the service models use ``extra="allow"``, so a client-sent
  ``profile_id`` passes through ``model_dump()`` to the method and an
  omitted one takes the service default.
- ``security.set_device_state`` (WAVE0-2/6-ROUTES): its ``tick``
  kwarg is not in ``SetDeviceStateRequest`` and always takes the
  service default over HTTP (the pre-existing deviation class).
- Tenant-only ops with no service request model
  (WAVE0-2/6-ROUTES) bind the shared route-local
  ``_TenantOnlyRequest``: ``law.list_units`` / ``list_profiles`` /
  ``export_state``, ``events.list_dead_letters``,
  ``hunting.species_table`` (the loot/equipment empty-body pattern).
  ``law.restore_state`` binds route-local ``_LawRestoreStateRequest``
  (``state``), ``events.unsubscribe`` binds
  ``_EventsUnsubscribeRequest`` (``subscription_id``),
  ``events.publish_envelope`` binds ``_EventsPublishEnvelopeRequest``
  (``event``) and ``discovery.has_discovered`` binds
  ``_DiscoveryHasDiscoveredRequest`` — each mirrors its method
  signature verbatim (the vendor-price-breakdown pattern).
- ``discovery`` (WAVE0-2/6-ROUTES): ``discovery_progress`` is a pure
  alias of ``completeness`` (``*args`` passthrough) and gets no second
  route (the ``ephemeris`` precedent); ``factions.get_state`` reuses
  ``TerritoryMapRequest`` (identical ``state`` / ``tenant_id`` fields,
  the vendor-buy/sell precedent).
- ``vehicles-combat`` (WAVE0-2/6-ROUTES) is gated by
  ``GAME_MECHANICS_VEHICLES_ENABLED`` (parent-chained to
  ``GAME_ENGINE_ENABLED``) inside the service, like every other
  segment's service-level gate; the router adds no second gate.
- ``cosmos.atmosphere_query`` (WAVE0-2/6-ROUTES-R2): the service
  request model ``AtmosphereQueryRequest`` declares a ``planet_id``
  field the method does not accept (the method takes ``planet`` — a
  planet profile/dict, an atmosphere profile/dict, or a planet-id
  string resolved inside ``system``/``system_id`` — plus
  ``altitude_m``), so the generated kwargs handler passing
  ``request.model_dump()`` wholesale would raise ``TypeError``;
  route-local ``_CosmosAtmosphereQueryRequest`` mirrors the method
  signature verbatim (``planet`` / ``altitude_m`` / ``system_id`` /
  ``system``) — the hunting/vendor-price-breakdown pattern. Clients
  address a planet by id via ``planet`` (string) + ``system_id`` (or
  ``system``), never via a separate ``planet_id`` field.
- ``cosmos.generate_planet_surface`` (WAVE0-2/6-ROUTES-R2): binds
  ``GeneratePlanetSurfaceRequest`` verbatim — its missing ``system``
  field is harmless (the method's ``system`` defaults to ``None`` and
  resolves through the ``system_id`` alias), and a client-sent
  ``system`` rides the service model's ``extra="allow"`` pass-through
  (the survival/psych ``profile_id`` precedent).
  ``cosmos.get_system_at_tick`` likewise binds ``SystemAtTickRequest``
  verbatim (``system`` / ``system_id`` alias resolution lives in the
  method). The ``system_at_tick`` alias method gets no second route
  (the ``ephemeris`` precedent) and ``clear_registry`` — the
  documented test-isolation helper — gets no route (the
  ``reset_state`` precedent).
- ``cosmos`` (WAVE0-2/6-ROUTES-R2) is gated by
  ``TERRAFORGE_COSMOS_ENABLED`` (parent-chained to
  ``GAME_ENGINE_ENABLED``) inside the service, like
  ``vehicles-combat``; the router adds no second gate. Every
  ``mining`` request-model field is accepted by its method verbatim
  (audited; no route-local mining model was needed).
- ``space.plan_burn`` (WAVE5C-ROUTES): the service request model
  ``PlanBurnRequest`` declares a ``to_orbit`` field but the method
  takes ``to_orbit_or_delta_v`` (an orbit dict/elements/radius or a
  bare delta-v number — the @node wrapper passes it positionally), so
  the generated kwargs handler passing ``request.model_dump()``
  wholesale would raise ``TypeError``; route-local
  ``_SpacePlanBurnRequest`` mirrors the method signature verbatim
  (``from_orbit`` / ``to_orbit_or_delta_v`` / ``ship`` / ``delta_v_m_s``
  / ``isp_s`` / ``ship_id``) — the hunting/vendor-price-breakdown
  pattern. Every other space request-model field is accepted by its
  method verbatim (audited). The ``propagate`` alias method gets no
  second route (the ``ephemeris`` precedent) and ``clear_registry``
  gets no route (the ``reset_state`` precedent).
- ``space`` (WAVE5C-ROUTES) is gated by ``GAME_ENGINE_ENABLED``
  (no sub-flag) inside the service, like every other segment's
  service-level gate; the router adds no second gate.
- ``missions.load_state`` (MECHANICS-R4-ROUTES): the service request
  model ``LoadStateRequest`` names its field ``state`` but the method
  takes ``snapshot`` (the @node wrapper passes it positionally), so
  the generated kwargs handler passing ``request.model_dump()``
  wholesale would raise ``TypeError``; route-local
  ``_MissionsLoadStateRequest`` mirrors the method signature verbatim
  (``snapshot`` / ``tenant_id``) — the hunting/vendor-price-breakdown
  pattern. ``missions.dump_state`` binds ``DumpStateRequest`` imported
  aliased as ``MissionsDumpStateRequest`` (``security.DumpStateRequest``
  name collision, the assets precedent). Every other missions
  request-model field is accepted by its method verbatim (audited).
  The ``set_fact`` alias method gets no second route (the
  ``ephemeris`` precedent).
- ``detective-evidence`` (MECHANICS-R4-ROUTES): the
  ``service_api_evidence`` layer defines *no* request models at all
  (the vendor-price-breakdown case for every method), so route-local
  models mirror each method signature verbatim
  (``_DetectiveEvidenceCustodyHolderRequest`` shared by the four
  identical holder signatures ``custody_collect`` / ``custody_seal`` /
  ``custody_open`` / ``custody_store`` — the vendor-buy/sell shared-model
  precedent — plus transfer / verify / list-chain and the
  surveillance/hypothesis models). ``reset_default_detective_evidence_service``
  is a module-level test-isolation helper and gets no route (the
  ``reset_state`` precedent).
- ``medical`` (MECHANICS-R4-ROUTES): every ``TriageRequest`` /
  ``ApplyTreatmentRequest`` / ``TickPatientRequest`` field is accepted
  by its method verbatim (audited; no route-local medical model was
  needed). ``medical`` is gated by ``GAME_ENGINE_ENABLED`` (no
  sub-flag) inside the service, like ``space``.
- ``table-games`` (MECHANICS-R5-ROUTES): the ``service_api_table``
  layer defines *no* request models at all, so route-local models
  mirror each method signature verbatim (the detective-evidence
  pattern), with ``get_session`` / ``verify_session`` sharing one
  model (identical signatures, the vendor-buy/sell shared-model
  precedent). ``_TableGamesSessionRequest`` etc. ``table-games`` is
  gated by ``GAME_MECHANICS_TABLE_GAMES_ENABLED`` (parent-chained to
  ``GAME_MECHANICS_MINIGAMES_ENABLED`` -> ``GAME_ENGINE_ENABLED``)
  inside the service; the router adds no second gate.
- ``mobility`` / ``rpg-condition`` / ``infection-mutations``
  (MECHANICS-R5-ROUTES): every service request-model field is
  accepted by its method verbatim (audited; no route-local model was
  needed). The mobility/rpg-condition host ``dump_state`` /
  ``load_state`` ops are not in this slice's op lists (their FE hooks
  consume only the listed ops) and get no route.
- ``training`` (MECHANICS-R5-ROUTES): the ``service_api_training``
  layer defines no request models, so route-local models mirror each
  method verbatim (``get_skills`` / ``list_achievements`` share one
  profile-only model). ``dump_profile`` / ``load_profile`` are not in
  the slice's op list and get no route.
- ``combat-flanking`` (MECHANICS-R5-ROUTES): no service request
  models exist, so route-local models mirror each method verbatim
  (``flank_detect`` / ``flank_angle`` share one model;
  ``get_orders`` / ``effective_order`` share one model;
  ``list_units`` binds the shared ``_TenantOnlyRequest``).
  ``flank_angle`` is registered as its own route per the slice's
  explicit op list even though it is a class-level alias of
  ``flank_detect`` (a documented deviation from the ephemeris
  alias precedent — both names are public FE contract).
  ``effective_order`` may legitimately return ``None`` (no order
  delivered yet) and ``list_units`` returns a plain list; the
  generated handlers pass both through unshaped. ``reset`` is a
  test-isolation helper with no route (the ``reset_state``
  precedent).
- ``stealth-sensors`` (MECHANICS-R5-ROUTES): no service request
  models exist, so route-local models mirror each method verbatim
  (the detective-evidence pattern).
- ``factions-logistics`` (MECHANICS-R5-ROUTES): ``get_state`` binds
  route-local ``_FactionsLogisticsGetStateRequest``
  (``state`` / ``faction_state`` — the service ``StockpilesRequest``
  would pass a ``faction`` kwarg the method does not accept) and
  ``load_state`` binds route-local
  ``_FactionsLogisticsLoadStateRequest`` (``snapshot`` — the service
  ``LoadStateRequest`` names its field ``state`` but the method takes
  ``snapshot``, the missions pattern). ``dump_state`` binds the
  service ``DumpStateRequest`` imported aliased (security name
  collision, the assets precedent). Every other logistics
  request-model field is accepted verbatim (audited).
- ``destruction-nav`` (MECHANICS-R5-ROUTES): the new segment's
  ``grid_info`` / ``dump_state`` bind the shared ``_TenantOnlyRequest``
  (tenant-only methods, no service request model for either — the
  loot/equipment empty-body pattern); the other 9 FE-spec ops bind
  their ``DestructionNav*Request`` service models verbatim (audited).
  The router singleton is constructed in ``_service_for`` with
  ``snapshot_store=get_default_save_service()`` (the save
  ``SaveMechanicsService`` singleton, duck-typed ``put_snapshot`` /
  ``get_snapshot``) so persist/restore work over HTTP instead of
  raising the service's typed not-configured error.
- ``law-evidence`` (MECHANICS-R5-ROUTES): 6 ops bind their service
  request models verbatim (``RegisterEvidenceRequest`` /
  ``LinkEvidenceRequest`` / ``AnalyzeEvidenceRequest`` /
  ``MatchIdentityRequest`` / ``SetJurisdictionZoneRequest`` /
  ``OfferBribeRequest`` — audited); the other 8 ops have no service
  request model, so route-local models mirror each method signature
  verbatim (the vendor-price-breakdown pattern). The
  ``record_crime_heat`` alias of ``record_jurisdiction_crime`` gets
  no second route (the ephemeris precedent) and the host
  ``export_state`` / ``restore_state`` ops are not in this slice's
  op list.
- ``builds`` (MECHANICS-R5-ROUTES): ``create_build_profile`` binds
  route-local ``_BuildsCreateProfileRequest`` (``profile`` defaults
  to ``None``, mirroring the method — the service model's
  ``profile: dict = {}`` default would force the empty-dict profile
  path on explicit-field creates); ``derive_build`` binds
  route-local ``_BuildsDeriveBuildRequest`` (``parent`` / ``mods`` /
  ``build_id`` / ``name`` — the service ``DeriveBuildRequest`` names
  a ``parent_build_id`` field the method does not accept, the
  hunting pattern); ``load_state`` binds route-local
  ``_BuildsLoadStateRequest`` (``data``, the method's parameter
  name); ``dump_state`` binds the shared ``_TenantOnlyRequest``
  (tenant-only, no service request model). ``get_build_profile`` /
  ``record_performance`` / ``get_difficulty`` bind their service
  models verbatim (audited). The host dump/load ops ARE routed here
  per the slice instruction (the law ``export_state`` precedent of
  WAVE0-2/6-ROUTES), unlike the unlisted mobility/training/
  rpg-condition host ops above.
- ``world-host`` (WORLD-HOST-ROUTES): ``tick_world`` /
  ``get_world_state`` bind their service request models verbatim
  (``TickWorldRequest`` ``dt`` / ``ctx`` / ``tenant_id`` exactly the
  method signature; ``GetWorldStateRequest`` tenant-only — audited,
  no route-local model needed). ``dump_state`` / ``load_state`` /
  ``register_adapter`` / ``unregister_adapter`` /
  ``restore_from_snapshots`` are host ops per the host ``service_api``
  docstring (no ``@node`` wrappers; composition-time wiring and the
  persistence seam) and deliberately get no route. ``survival`` /
  ``psych`` persistence (WORLD-HOST-PERSISTENCE): their router
  singletons take ``snapshot_store=get_default_save_service()``
  (lazy import inside ``_service_for``) and restore once at creation
  under a guarded try/except — a restore failure logs a warning and
  never breaks router startup.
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
    MorphFeatureDisabledError,
    MorphNotFoundError,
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
from common_lib.modules.game_engine.mechanics.animation.service_api_rig import (
    RigInfoRequest,
    RigInfoService,
)
from common_lib.modules.game_engine.mechanics.assets.service_api import (
    AssetsMechanicsService,
    EvaluateAcceptanceRequest,
    FixtureHarnessRequest,
    PresetCatalogueRequest,
    ValidateManifestRequest as AssetsValidateManifestRequest,
)
from common_lib.modules.game_engine.mechanics.builds.service_api import (
    BuildsMechanicsService,
    GetBuildProfileRequest,
    GetDifficultyRequest,
    RecordPerformanceRequest,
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
from common_lib.modules.game_engine.mechanics.combat.service_api_flanking import (
    CombatFlankingService,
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
from common_lib.modules.game_engine.mechanics.crowd.service_api import (
    CrowdMechanicsService,
    DensityAtRequest,
    DensityGridRequest,
    GetAgentRequest,
    ListAgentsRequest,
    SetGoalRequest,
    SpawnAgentRequest,
    TickCrowdRequest,
    TriggerPanicRequest,
)
from common_lib.modules.game_engine.mechanics.destruction.service_api import (
    ApplyDeltaRequest,
    CollapseOrderRequest,
    DestructionMechanicsService,
    DestructionNavBlockCellsRequest,
    DestructionNavFindPathRequest,
    DestructionNavGetBlockedCellsRequest,
    DestructionNavIsCellBlockedRequest,
    DestructionNavLoadStateRequest,
    DestructionNavPersistSnapshotRequest,
    DestructionNavRepairCellsRequest,
    DestructionNavRestoreSnapshotRequest,
    DestructionNavService,
    DestructionNavUnblockCellsRequest,
    ValidateDeltaLogRequest,
)
from common_lib.modules.game_engine.mechanics.detective.service_api import (
    AccusationScoreRequest,
    CaseReportRequest,
    CollectClueRequest,
    DeductionReportRequest,
    DetectiveMechanicsService,
)
from common_lib.modules.game_engine.mechanics.detective.service_api_evidence import (
    DetectiveEvidenceService,
)
from common_lib.modules.game_engine.mechanics.detective.service_api_tick import (
    DetectiveTickService,
    TickCaseRequest,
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
from common_lib.modules.game_engine.mechanics.events.service_api import (
    EventsMechanicsService,
    ListEventsRequest,
    PublishEventRequest,
    ReplayEventsRequest,
)
from common_lib.modules.game_engine.mechanics.factions.service_api import (
    ApplyFactionActionRequest,
    FactionTickService,
    RelationsRequest,
    ReputationRequest,
    TerritoryMapRequest,
    TickFactionSystemRequest,
)
from common_lib.modules.game_engine.mechanics.factions.service_api_logistics import (
    ConvoyRequest,
    CreateRouteNetworkRequest,
    DispatchConvoyRequest,
    DumpStateRequest as FactionsLogisticsDumpStateRequest,
    LogisticsService,
    RegisterRouteRequest,
    ShortestPathRequest,
    StockpilesRequest,
    TickLogisticsRequest,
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
from common_lib.modules.game_engine.mechanics.host.service_api import (
    GetWorldStateRequest,
    TickWorldRequest,
    WorldHostService,
)
from common_lib.modules.game_engine.mechanics.hunting.service_api import (
    GetAnimalRequest,
    GetCarcassRequest,
    HuntingMechanicsService,
    PerceiveRequest,
    QueryTrailRequest,
    SpawnPreyRequest,
    TickRequest as HuntingTickRequest,
)
from common_lib.modules.game_engine.mechanics.infection.service_api_mutation import (
    ApplyStimulusRequest,
    GetMutantRequest,
    MutationService,
    RegisterMutantRequest,
    TickMutationsRequest,
)
from common_lib.modules.game_engine.mechanics.inventory.service_api import (
    AddItemRequest,
    CanCarryRequest,
    EncumbranceRequest,
    InventoryMechanicsService,
    RemoveItemRequest,
    TransferRequest,
)
from common_lib.modules.game_engine.mechanics.law.service_api import (
    AddUnitRequest,
    ConfigureWorldRequest,
    DispatchRequest,
    GetWantedRequest,
    LawMechanicsService,
    ReleaseRequest,
    ReportCrimeRequest,
    ResolveEncounterRequest,
    ServeSentenceRequest,
    TickLawRequest,
)
from common_lib.modules.game_engine.mechanics.law.service_api_law2 import (
    AnalyzeEvidenceRequest,
    LawEvidenceService,
    LinkEvidenceRequest,
    MatchIdentityRequest,
    OfferBribeRequest,
    RegisterEvidenceRequest,
    SetJurisdictionZoneRequest,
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
from common_lib.modules.game_engine.mechanics.medical.service_api import (
    ApplyTreatmentRequest,
    MedicalMechanicsService,
    TickPatientRequest,
    TriageRequest,
)
from common_lib.modules.game_engine.mechanics.minigames.service_api import (
    ApplyMoveRequest,
    CreateSessionRequest,
    EscrowStakesRequest,
    MinigamesMechanicsService,
    SettleSessionRequest,
)
from common_lib.modules.game_engine.mechanics.minigames.service_api_table import (
    TableGamesService,
)
from common_lib.modules.game_engine.mechanics.mining.service_api import (
    AdvanceDepositRequest,
    ExtractRequest,
    GenerateDepositsRequest,
    GetDepositRequest,
    GetSurveyRequest,
    MergePacketsRequest,
    MiningMechanicsService,
    ProspectRequest,
    RefineRequest,
    RegisterDepositRequest,
    SplitPacketRequest,
    VerifyProvenanceRequest,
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
from common_lib.modules.game_engine.mechanics.psych.service_api import (
    CalmDownRequest,
    CapabilityQueryRequest,
    DesensitizeRequest,
    GetPsychStateRequest,
    PsychMechanicsService,
    TickPsychRequest,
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
from common_lib.modules.game_engine.mechanics.quests.service_api_ledger import (
    DiscoveryLedgerService,
    DiscoveryProgressRequest,
    ListDiscoveriesRequest,
    RecordDiscoveryRequest,
    VerifyDiscoveryRequest,
)
from common_lib.modules.game_engine.mechanics.quests.service_api_missions import (
    DumpStateRequest as MissionsDumpStateRequest,
    GetMissionStateRequest,
    GetNarrativeFactsRequest,
    ListAvailableMissionsRequest,
    MissionGraphService,
    RecordNarrativeFactRequest,
    RegisterMissionGraphRequest,
    ResolveMissionOutcomesRequest,
)
from common_lib.modules.game_engine.mechanics.rpg.service_api import (
    ApplyXpRequest,
    ComputeStatsRequest,
    RollLootRequest,
    RpgMechanicsService,
    SpendSkillPointsRequest,
    TickStatusesRequest,
)
from common_lib.modules.game_engine.mechanics.rpg.service_api_condition import (
    ConditionScoreRequest,
    GetPerformanceHistoryRequest,
    RecordPerformanceHistoryRequest,
    RpgConditionService,
)
from common_lib.modules.game_engine.mechanics.rpg.service_api_training import (
    SurvivalTrainingService,
)
from common_lib.modules.game_engine.mechanics.sailing.service_api import (
    BoatSpeedRequest,
    CanBoardRequest,
    SailingMechanicsService,
    StepShipRequest,
)
from common_lib.modules.game_engine.mechanics.save.service_api import (
    CreateSaveRequest,
    DeleteSaveRequest,
    ListSavesRequest,
    LoadSaveRequest,
    MigrateSaveRequest,
    SaveMechanicsService,
    get_default_save_service,
)
from common_lib.modules.game_engine.mechanics.security.service_api import (
    AcknowledgeAlarmRequest,
    CheckAccessRequest,
    CheckCredentialRequest,
    DumpStateRequest,
    GetNetworkStateRequest,
    IssueCredentialRequest,
    LoadStateRequest,
    RegisterDeviceRequest,
    RegisterNetworkRequest,
    ResolveAlarmRequest,
    RevokeCredentialRequest,
    SecurityMechanicsService,
    SetDeviceStateRequest,
    TickNetworkRequest,
    TriggerAlarmRequest,
)
from common_lib.modules.game_engine.mechanics.settlement.service_api import (
    AdaptParcelRequest,
    BuildingDefByIdRequest,
    CoverDeficitRequest,
    MoveBuildingRequest,
    PlaceBuildingRequest,
    RestoreOnStartRequest,
    ScrapBuildingRequest,
    SelectSettlementThemeRequest,
    SettlementMechanicsService,
    SettlementPresetsRequest,
    SettlementThemeByIdRequest,
    SettlementThemeCatalogueRequest,
    SettlementThemeDisjointRequest,
    SettlementThemesForRequest,
    SharedStocksByClassRequest,
    SolveUtilitiesRequest,
    StoreBuildingRequest,
    SupplySharingRequest,
    TickSimulationRequest,
    TransportReportToSupplyEdgesRequest,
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
from common_lib.modules.game_engine.mechanics.space.service_api import (
    ApplyBurnRequest,
    ClaimSalvageRequest,
    GetShipRequest,
    PropagateShipRequest,
    RefuelShipRequest,
    RegisterShipRequest,
    ScanSalvageRequest,
    SpaceMechanicsService,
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
from common_lib.modules.game_engine.mechanics.stealth.service_api_sensors import (
    SensorContractService,
)
from common_lib.modules.game_engine.mechanics.survival.service_api import (
    ApplyCoolRequest,
    ApplyDrinkRequest,
    ApplyEatRequest,
    ApplyRestRequest,
    ApplyWarmRequest,
    GetPhysiologyStateRequest,
    SurvivalMechanicsService,
    TickPhysiologyRequest,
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
from common_lib.modules.game_engine.mechanics.traversal.service_api_mobility import (
    GetRehabPlanRequest,
    MobilityMechanicsService,
    MobilityProfileRequest,
    RehabPlanStartRequest,
    RehabProgressTickRequest,
)
from common_lib.modules.game_engine.mechanics.ui.service_api import (
    FishingSessionRunRequest,
    HackingGuessRequest,
    HudEmitRequest,
    LockpickAttemptRequest,
    QteEvaluateRequest,
    QteGenerateSequenceRequest,
    RhythmGenerateGridRequest,
    RhythmScoreRequest,
    StackOpsRequest,
    UiMechanicsService,
)
from common_lib.modules.game_engine.mechanics.vehicles.service_api import (
    ApplyDamageRequest,
    CreateVehicleRequest,
    StepVehicleRequest,
    VehiclesMechanicsService,
)
from common_lib.modules.game_engine.mechanics.vehicles.service_api_combat import (
    CreateCombatVehicleRequest,
    VehicleApplyDamageRequest,
    VehicleCombatMechanicsService,
    VehicleResolveAttackRequest,
    VehicleStateRequest,
    VehicleTickRequest,
)
from common_lib.modules.game_engine.mechanics.vfx.service_api import (
    BlastCalcRequest,
    EmitterStepRequest,
    FireStepRequest,
    VfxMechanicsService,
    WaterDepthColorRequest,
)
from common_lib.modules.game_engine.terraforge.cosmos.service_api import (
    CosmosMechanicsService,
    GeneratePlanetSurfaceRequest,
    GenerateStarSystemRequest,
    SystemAtTickRequest,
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
    if isinstance(exc, (FeatureDisabledError, MorphFeatureDisabledError)):
        return HTTPException(status_code=503, detail=detail)
    if isinstance(exc, MorphNotFoundError):
        return HTTPException(status_code=404, detail=detail)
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


class _TenantOnlyRequest(BaseModel):
    """Route-local empty-body model for tenant-only Wave 0-2/6 ops.

    ``law.list_units`` / ``list_profiles`` / ``export_state``,
    ``events.list_dead_letters`` and ``hunting.species_table`` take
    only ``tenant_id`` and their ``service_api`` layers define no
    request model for them (see module docstring, Signature
    deviations) — the loot/equipment empty-body pattern, shared.
    """

    model_config = ConfigDict(extra="allow")

    tenant_id: str | None = None


class _LawRestoreStateRequest(BaseModel):
    """Route-local model for ``law.restore_state`` (mirrors signature)."""

    model_config = ConfigDict(extra="allow")

    state: Any = None
    tenant_id: str | None = None


class _EventsUnsubscribeRequest(BaseModel):
    """Route-local model for ``events.unsubscribe`` (mirrors signature).

    ``events.subscribe`` itself (a callable handler) cannot cross
    HTTP and has no route — see module docstring.
    """

    model_config = ConfigDict(extra="allow")

    subscription_id: str = ""
    tenant_id: str | None = None


class _EventsPublishEnvelopeRequest(BaseModel):
    """Route-local model for ``events.publish_envelope`` (mirrors signature)."""

    model_config = ConfigDict(extra="allow")

    event: Any = None
    tenant_id: str | None = None


class _DiscoveryHasDiscoveredRequest(BaseModel):
    """Route-local model for ``discovery.has_discovered`` (mirrors signature)."""

    model_config = ConfigDict(extra="allow")

    records: Any = None
    discovered_by: str | None = None
    subject_ref: str | None = None
    verified_only: bool = False
    tenant_id: str | None = None


class _HuntingApplyHitRequest(BaseModel):
    """Route-local model for ``hunting.apply_hit`` (mirrors signature).

    The service model names the field ``animal_id`` but the method
    takes ``animal`` (id string, dict, or object) — see module
    docstring, Signature deviations.
    """

    model_config = ConfigDict(extra="allow")

    animal: Any = ""
    zone: str | None = None
    roll: float | None = None
    aim_offset: Any = None
    damage_scale: float = 1.0
    tenant_id: str | None = None


class _HuntingHarvestRequest(BaseModel):
    """Route-local model for ``hunting.harvest`` (mirrors signature).

    The service model names the field ``carcass_id`` but the method
    takes ``carcass`` (id string, dict, or object) — see module
    docstring, Signature deviations.
    """

    model_config = ConfigDict(extra="allow")

    carcass: Any = ""
    tool_skill: float | None = None
    tenant_id: str | None = None


class _CosmosAtmosphereQueryRequest(BaseModel):
    """Route-local model for ``cosmos.atmosphere_query`` (mirrors signature).

    The service model ``AtmosphereQueryRequest`` declares a
    ``planet_id`` field the method does not accept; the method takes
    ``planet`` (id string / planet dict / atmosphere-profile dict)
    plus ``system`` / ``system_id`` — see module docstring, Signature
    deviations.
    """

    model_config = ConfigDict(extra="allow")

    planet: Any = None
    altitude_m: float = 0.0
    system_id: str | None = None
    system: Any = None
    tenant_id: str | None = None


class _SpacePlanBurnRequest(BaseModel):
    """Route-local model for ``space.plan_burn`` (mirrors signature).

    The service model ``PlanBurnRequest`` declares ``to_orbit`` but
    the method takes ``to_orbit_or_delta_v`` (orbit dict / radius /
    bare delta-v number) — see module docstring, Signature
    deviations.
    """

    model_config = ConfigDict(extra="allow")

    from_orbit: Any = None
    to_orbit_or_delta_v: Any = None
    ship: Any = None
    delta_v_m_s: float | None = None
    isp_s: float | None = None
    ship_id: str | None = None
    tenant_id: str | None = None


class _MissionsLoadStateRequest(BaseModel):
    """Route-local model for ``missions.load_state`` (mirrors signature).

    The service model ``LoadStateRequest`` names its field ``state``
    but the method takes ``snapshot`` — see module docstring,
    Signature deviations.
    """

    model_config = ConfigDict(extra="allow")

    snapshot: Any = None
    tenant_id: str | None = None


class _DetectiveEvidenceCustodyHolderRequest(BaseModel):
    """Route-local model for the custody holder ops (mirrors signature).

    Shared by ``custody_collect`` / ``custody_seal`` / ``custody_open``
    / ``custody_store`` (identical signatures — the vendor-buy/sell
    shared-model precedent); the service_api layer defines no request
    models for any detective-evidence method (see module docstring).
    """

    model_config = ConfigDict(extra="allow")

    evidence_id: str = ""
    holder: str = ""
    tick: float = 0.0
    note: str = ""
    tenant_id: str | None = None


class _DetectiveEvidenceCustodyTransferRequest(BaseModel):
    """Route-local model for ``detective-evidence.custody_transfer``."""

    model_config = ConfigDict(extra="allow")

    evidence_id: str = ""
    from_holder: str = ""
    to_holder: str = ""
    tick: float = 0.0
    note: str = ""
    tenant_id: str | None = None


class _DetectiveEvidenceCustodyVerifyRequest(BaseModel):
    """Route-local model for ``detective-evidence.custody_verify``."""

    model_config = ConfigDict(extra="allow")

    evidence_id: str = ""
    records: Any = None
    tenant_id: str | None = None


class _DetectiveEvidenceCustodyListChainRequest(BaseModel):
    """Route-local model for ``detective-evidence.custody_list_chain``."""

    model_config = ConfigDict(extra="allow")

    evidence_id: str = ""
    tenant_id: str | None = None


class _DetectiveEvidenceSurveillanceRegisterFeedRequest(BaseModel):
    """Route-local model for ``surveillance_register_feed``."""

    model_config = ConfigDict(extra="allow")

    camera_id: str = ""
    zone: str = ""
    retention_ticks: float = 0.0
    tenant_id: str | None = None


class _DetectiveEvidenceSurveillanceAddSegmentRequest(BaseModel):
    """Route-local model for ``surveillance_add_segment``."""

    model_config = ConfigDict(extra="allow")

    camera_id: str = ""
    segment: Any = None
    tick_from: Any = None
    tick_to: Any = None
    subjects_present: Any = None
    tenant_id: str | None = None


class _DetectiveEvidenceSurveillanceQueryFootageRequest(BaseModel):
    """Route-local model for ``surveillance_query_footage``."""

    model_config = ConfigDict(extra="allow")

    zone: str = ""
    tick_from: float = 0.0
    tick_to: float = 0.0
    camera_id: str | None = None
    tenant_id: str | None = None


class _DetectiveEvidenceSurveillanceAdvanceRetentionRequest(BaseModel):
    """Route-local model for ``surveillance_advance_retention``."""

    model_config = ConfigDict(extra="allow")

    tick: float = 0.0
    tenant_id: str | None = None


class _DetectiveEvidenceSurveillanceSubjectSeenRequest(BaseModel):
    """Route-local model for ``surveillance_subject_seen``."""

    model_config = ConfigDict(extra="allow")

    camera_id: str = ""
    subject: str = ""
    tenant_id: str | None = None


class _DetectiveEvidenceHypothesisCreateRequest(BaseModel):
    """Route-local model for ``hypothesis_create``."""

    model_config = ConfigDict(extra="allow")

    hypothesis_id: str = ""
    statement: str = ""
    case_id: str = ""
    supporting_clue_ids: Any = None
    contradicting_clue_ids: Any = None
    reliabilities: Any = None
    tenant_id: str | None = None


class _DetectiveEvidenceHypothesisLinkEvidenceRequest(BaseModel):
    """Route-local model for ``hypothesis_link_evidence``."""

    model_config = ConfigDict(extra="allow")

    hypothesis_id: str = ""
    clue_id: str = ""
    polarity: str = "support"
    reliability: Any = None
    tenant_id: str | None = None


class _DetectiveEvidenceHypothesisRecomputeRequest(BaseModel):
    """Route-local model for ``hypothesis_recompute``."""

    model_config = ConfigDict(extra="allow")

    hypothesis_id: str = ""
    reliabilities: Any = None
    tenant_id: str | None = None


class _DetectiveEvidenceHypothesisRankRequest(BaseModel):
    """Route-local model for ``hypothesis_rank``."""

    model_config = ConfigDict(extra="allow")

    case_id: str = ""
    tenant_id: str | None = None


class _TableGamesCreateSessionRequest(BaseModel):
    """Route-local model for ``table-games.create_session`` (mirrors signature)."""

    model_config = ConfigDict(extra="allow")

    game: Any = "chess_lite.classic"
    players: Any = None
    stake: Any = None
    stakes: Any = None
    purses: Any = None
    seed: str = ""
    engine_config: Any = None
    session_id: str | None = None
    tenant_id: str | None = None


class _TableGamesSubmitMoveRequest(BaseModel):
    """Route-local model for ``table-games.submit_move`` (mirrors signature)."""

    model_config = ConfigDict(extra="allow")

    session_id: str = ""
    player: str = ""
    move: Any = None
    idempotency_key: str | None = None
    tenant_id: str | None = None


class _TableGamesSessionRequest(BaseModel):
    """Route-local model for ``table-games.get_session`` / ``verify_session``.

    Shared by both ops (identical signatures — the vendor-buy/sell
    shared-model precedent); the service_api layer defines no request
    models for any table-games method (see module docstring).
    """

    model_config = ConfigDict(extra="allow")

    session_id: str = ""
    tenant_id: str | None = None


class _TableGamesAbandonSessionRequest(BaseModel):
    """Route-local model for ``table-games.abandon_session``."""

    model_config = ConfigDict(extra="allow")

    session_id: str = ""
    refund_rule: str = "full"
    tenant_id: str | None = None


class _TableGamesCreateTournamentRequest(BaseModel):
    """Route-local model for ``table-games.create_tournament``."""

    model_config = ConfigDict(extra="allow")

    entrants: Any = None
    name: str = ""
    game: Any = None
    stake_per_player: int = 0
    shuffle_seed: str | None = None
    tenant_id: str | None = None


class _TableGamesReportMatchResultRequest(BaseModel):
    """Route-local model for ``table-games.report_match_result``."""

    model_config = ConfigDict(extra="allow")

    tournament_id: str = ""
    match_id: str = ""
    winner: Any = None
    session_id: str | None = None
    tenant_id: str | None = None


class _TableGamesGetTournamentRequest(BaseModel):
    """Route-local model for ``table-games.get_tournament``."""

    model_config = ConfigDict(extra="allow")

    tournament_id: str = ""
    tenant_id: str | None = None


class _TrainingStartTrainingRequest(BaseModel):
    """Route-local model for ``training.start_training`` (mirrors signature)."""

    model_config = ConfigDict(extra="allow")

    profile_id: str = ""
    skill_id: str = ""
    target_level: Any = None
    sessions_required: Any = None
    xp_per_session: Any = None
    fatigue_cost: Any = None
    tenant_id: str | None = None


class _TrainingPracticeTrainingRequest(BaseModel):
    """Route-local model for ``training.practice_training``."""

    model_config = ConfigDict(extra="allow")

    profile_id: str = ""
    skill_id: str = ""
    roll: Any = 1.0
    fatigue_available: Any = None
    tenant_id: str | None = None


class _TrainingProfileRequest(BaseModel):
    """Route-local model for ``training.get_skills`` / ``list_achievements``.

    Shared by both ops (identical profile-only signatures).
    """

    model_config = ConfigDict(extra="allow")

    profile_id: str = ""
    tenant_id: str | None = None


class _TrainingSkillCheckRequest(BaseModel):
    """Route-local model for ``training.skill_check``."""

    model_config = ConfigDict(extra="allow")

    profile_id: str = ""
    skill_id: str = ""
    difficulty: Any = 0
    roll: Any = None
    tenant_id: str | None = None


class _TrainingRecordAchievementEventRequest(BaseModel):
    """Route-local model for ``training.record_achievement_event``."""

    model_config = ConfigDict(extra="allow")

    profile_id: str = ""
    kind: str = ""
    value: Any = 1.0
    tick: Any = None
    tenant_id: str | None = None


class _FlankingRegisterUnitRequest(BaseModel):
    """Route-local model for ``combat-flanking.register_unit``."""

    model_config = ConfigDict(extra="allow")

    unit_id: str = ""
    commander_id: str | None = None
    squad_id: str | None = None
    pos: Any = None
    facing: Any = None
    facing_deg: float | None = None
    tenant_id: str | None = None


class _FlankingRegisterSquadRequest(BaseModel):
    """Route-local model for ``combat-flanking.register_squad``."""

    model_config = ConfigDict(extra="allow")

    squad_id: str = ""
    unit_ids: Any = None
    leader_id: str | None = None
    tenant_id: str | None = None


class _FlankingGetUnitRequest(BaseModel):
    """Route-local model for ``combat-flanking.get_unit``."""

    model_config = ConfigDict(extra="allow")

    unit_id: str = ""
    tenant_id: str | None = None


class _FlankingGetSquadRequest(BaseModel):
    """Route-local model for ``combat-flanking.get_squad``."""

    model_config = ConfigDict(extra="allow")

    squad_id: str = ""
    tenant_id: str | None = None


class _FlankingCoverScoreRequest(BaseModel):
    """Route-local model for ``combat-flanking.cover_score``."""

    model_config = ConfigDict(extra="allow")

    position: Any = None
    threat_pos: Any = None
    obstacles: Any = ()
    sample_count: int | None = None
    defender_radius_m: float | None = None
    tenant_id: str | None = None


class _FlankingFlankDetectRequest(BaseModel):
    """Route-local model for ``combat-flanking.flank_detect`` / ``flank_angle``.

    Shared by both ops (identical signatures; ``flank_angle`` is a
    class-level alias of ``flank_detect`` in the service).
    """

    model_config = ConfigDict(extra="allow")

    attacker_pos: Any = None
    defender_pos: Any = None
    defender_facing: Any = None
    tenant_id: str | None = None


class _FlankingRecordFlankEventRequest(BaseModel):
    """Route-local model for ``combat-flanking.record_flank_event``."""

    model_config = ConfigDict(extra="allow")

    defender_id: str = ""
    flank: Any = None
    side: str | None = None
    attacker_pos: Any = None
    tick: int | None = None
    tenant_id: str | None = None


class _FlankingCountermeasurePostureRequest(BaseModel):
    """Route-local model for ``combat-flanking.countermeasure_posture``."""

    model_config = ConfigDict(extra="allow")

    defender_id: str = ""
    attacker_side: str | None = None
    tenant_id: str | None = None


class _FlankingTickCountermeasuresRequest(BaseModel):
    """Route-local model for ``combat-flanking.tick_countermeasures``."""

    model_config = ConfigDict(extra="allow")

    defender_id: str | None = None
    tick: int | None = None
    attacker_pos: Any = None
    tenant_id: str | None = None


class _FlankingAdvanceTickRequest(BaseModel):
    """Route-local model for ``combat-flanking.advance_tick``."""

    model_config = ConfigDict(extra="allow")

    tick: int = 0
    tenant_id: str | None = None


class _FlankingIssueOrderRequest(BaseModel):
    """Route-local model for ``combat-flanking.issue_order``."""

    model_config = ConfigDict(extra="allow")

    commander_id: str = ""
    unit_id: str = ""
    order: Any = None
    order_type: str | None = None
    target_pos: Any = None
    tick: int | None = None
    tenant_id: str | None = None


class _FlankingGetOrdersRequest(BaseModel):
    """Route-local model for ``combat-flanking.get_orders`` / ``effective_order``."""

    model_config = ConfigDict(extra="allow")

    unit_id: str = ""
    tick: int | None = None
    tenant_id: str | None = None


class _SensorsRegisterProfileRequest(BaseModel):
    """Route-local model for ``stealth-sensors.register_profile``."""

    model_config = ConfigDict(extra="allow")

    profile: Any = None
    tenant_id: str | None = None


class _SensorsGetProfileRequest(BaseModel):
    """Route-local model for ``stealth-sensors.get_profile``."""

    model_config = ConfigDict(extra="allow")

    profile_id: Any = ""
    tenant_id: str | None = None


class _SensorsObserveRequest(BaseModel):
    """Route-local model for ``stealth-sensors.observe``."""

    model_config = ConfigDict(extra="allow")

    observer_id: Any = ""
    target_id: Any = ""
    sense: Any = "vision"
    observer_pos: Any = None
    target_pos: Any = None
    profile: Any = None
    profile_id: Any = None
    facing_yaw_deg: float = 0.0
    occluders: Any = None
    obstacles: Any = None
    modifiers: Any = None
    impairment: Any = None
    wind_dir: Any = None
    wind_speed: float = 0.0
    tick: Any = 0
    tenant_id: str | None = None


class _SensorsOcclusionQueryRequest(BaseModel):
    """Route-local model for ``stealth-sensors.occlusion_query``."""

    model_config = ConfigDict(extra="allow")

    from_pos: Any = None
    to_pos: Any = None
    obstacles: Any = None
    tenant_id: str | None = None


class _SensorsProfileWithEquipmentRequest(BaseModel):
    """Route-local model for ``stealth-sensors.profile_with_equipment``."""

    model_config = ConfigDict(extra="allow")

    profile: Any = None
    equipment_ids: Any = None
    profile_id: Any = None
    tenant_id: str | None = None


class _FactionsLogisticsGetStateRequest(BaseModel):
    """Route-local model for ``factions-logistics.get_state`` (mirrors signature)."""

    model_config = ConfigDict(extra="allow")

    state: Any = None
    faction_state: Any = None
    tenant_id: str | None = None


class _FactionsLogisticsLoadStateRequest(BaseModel):
    """Route-local model for ``factions-logistics.load_state`` (mirrors signature).

    The service model names the field ``state`` but the method takes
    ``snapshot`` — see module docstring, Signature deviations.
    """

    model_config = ConfigDict(extra="allow")

    snapshot: Any = None
    tenant_id: str | None = None


class _LawEvidenceGetEvidenceRequest(BaseModel):
    """Route-local model for ``law-evidence.get_evidence`` (mirrors signature)."""

    model_config = ConfigDict(extra="allow")

    evidence_id: str = ""
    tenant_id: str | None = None


class _LawEvidenceListEvidenceRequest(BaseModel):
    """Route-local model for ``law-evidence.list_evidence``."""

    model_config = ConfigDict(extra="allow")

    crime_id: str = ""
    profile_id: str = ""
    tenant_id: str | None = None


class _LawEvidenceExpungeRequest(BaseModel):
    """Route-local model for ``law-evidence.expunge_expired_evidence``."""

    model_config = ConfigDict(extra="allow")

    current_tick: Any = None
    tenant_id: str | None = None


class _LawEvidenceRegisterSubjectRequest(BaseModel):
    """Route-local model for ``law-evidence.register_subject``."""

    model_config = ConfigDict(extra="allow")

    subject_id: str = ""
    features: Any = None
    tenant_id: str | None = None


class _LawEvidenceRecordJurisdictionCrimeRequest(BaseModel):
    """Route-local model for ``law-evidence.record_jurisdiction_crime``."""

    model_config = ConfigDict(extra="allow")

    profile_id: str = ""
    zone: str = ""
    heat_gain: Any = 0.0
    crime_id: str = ""
    tick: Any = None
    tenant_id: str | None = None


class _LawEvidenceGetJurisdictionWantedRequest(BaseModel):
    """Route-local model for ``law-evidence.get_jurisdiction_wanted``."""

    model_config = ConfigDict(extra="allow")

    profile_id: str = ""
    tenant_id: str | None = None


class _LawEvidenceTickJurisdictionRequest(BaseModel):
    """Route-local model for ``law-evidence.tick_jurisdiction``."""

    model_config = ConfigDict(extra="allow")

    dt: Any = 1
    profile_zones: Any = None
    seen_profile_ids: Any = None
    tenant_id: str | None = None


class _LawEvidenceRegisterOfficialRequest(BaseModel):
    """Route-local model for ``law-evidence.register_official``."""

    model_config = ConfigDict(extra="allow")

    official_id: str = ""
    jurisdiction_id: str = ""
    authority_level: Any = 1
    tenant_id: str | None = None


class _BuildsCreateProfileRequest(BaseModel):
    """Route-local model for ``builds.create_build_profile`` (mirrors signature).

    ``profile`` defaults to ``None`` like the method (the service
    model's ``{}`` default would force the empty-profile path) —
    see module docstring, Signature deviations.
    """

    model_config = ConfigDict(extra="allow")

    profile: Any = None
    build_id: str = ""
    name: str = ""
    stat_mods: Any = None
    capability_overrides: Any = None
    equipment_refs: Any = None
    entity_refs: Any = None
    metadata: Any = None
    tenant_id: str | None = None


class _BuildsDeriveBuildRequest(BaseModel):
    """Route-local model for ``builds.derive_build`` (mirrors signature)."""

    model_config = ConfigDict(extra="allow")

    parent: Any = None
    mods: Any = None
    build_id: str | None = None
    name: str | None = None
    tenant_id: str | None = None


class _BuildsLoadStateRequest(BaseModel):
    """Route-local model for ``builds.load_state`` (mirrors signature)."""

    model_config = ConfigDict(extra="allow")

    data: Any = None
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
    # settlement supply-lines / themes / builder remainders (T050 routes;
    # segment is STATEFUL now — the singleton owns the persistence store
    # restore_on_start reads; the stateless sim ops above are unaffected.
    # building_catalogue is tenant-only -> shared _TenantOnlyRequest, the
    # loot/equipment empty-body pattern. Builder ops gate additionally on
    # SETTLEMENT_BUILDER_ENABLED inside the service.)
    (
        "settlement",
        "transport_report_to_supply_edges",
        SettlementMechanicsService,
        TransportReportToSupplyEdgesRequest,
    ),
    (
        "settlement",
        "shared_stocks_by_class",
        SettlementMechanicsService,
        SharedStocksByClassRequest,
    ),
    ("settlement", "cover_deficit", SettlementMechanicsService, CoverDeficitRequest),
    (
        "settlement",
        "settlement_theme_catalogue",
        SettlementMechanicsService,
        SettlementThemeCatalogueRequest,
    ),
    (
        "settlement",
        "settlement_themes_for",
        SettlementMechanicsService,
        SettlementThemesForRequest,
    ),
    (
        "settlement",
        "settlement_theme_by_id",
        SettlementMechanicsService,
        SettlementThemeByIdRequest,
    ),
    (
        "settlement",
        "catalogue_is_disjoint_from_ssot_c",
        SettlementMechanicsService,
        SettlementThemeDisjointRequest,
    ),
    (
        "settlement",
        "select_settlement_theme",
        SettlementMechanicsService,
        SelectSettlementThemeRequest,
    ),
    (
        "settlement",
        "building_catalogue",
        SettlementMechanicsService,
        _TenantOnlyRequest,
    ),
    (
        "settlement",
        "building_def_by_id",
        SettlementMechanicsService,
        BuildingDefByIdRequest,
    ),
    (
        "settlement",
        "settlement_presets",
        SettlementMechanicsService,
        SettlementPresetsRequest,
    ),
    ("settlement", "adapt_parcel", SettlementMechanicsService, AdaptParcelRequest),
    ("settlement", "place_building", SettlementMechanicsService, PlaceBuildingRequest),
    ("settlement", "store_building", SettlementMechanicsService, StoreBuildingRequest),
    ("settlement", "scrap_building", SettlementMechanicsService, ScrapBuildingRequest),
    ("settlement", "move_building", SettlementMechanicsService, MoveBuildingRequest),
    (
        "settlement",
        "restore_on_start",
        SettlementMechanicsService,
        RestoreOnStartRequest,
    ),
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
    # rig-info (RIG/ANIM audit systems slice): dedicated facade over the
    # morph-library GLB probe — AnimationMechanicsService is stateless
    # pure dict-in/dict-out and owns no file/DB access, so the row binds
    # RigInfoService (service_api_rig, combat-flanking precedent);
    # animation is NOT stateful (the facade holds only an optional
    # injected morph service; the default is built per request).
    ("animation", "rig_info", RigInfoService, RigInfoRequest),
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
    # activity minigames (T059 follow-up, EXP-UI-07; stateless
    # rebuild-then-apply — UiMechanicsService has no __init__ / no
    # instance state, so ui stays OUT of _STATEFUL_SEGMENTS)
    ("ui", "fishing_session_run", UiMechanicsService, FishingSessionRunRequest),
    (
        "ui",
        "qte_generate_sequence",
        UiMechanicsService,
        QteGenerateSequenceRequest,
    ),
    ("ui", "qte_evaluate", UiMechanicsService, QteEvaluateRequest),
    (
        "ui",
        "rhythm_generate_grid",
        UiMechanicsService,
        RhythmGenerateGridRequest,
    ),
    ("ui", "rhythm_score", UiMechanicsService, RhythmScoreRequest),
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
    # detective tick (DETECTIVE-TICK-ROUTES; existing segment —
    # DetectiveTickService is likewise stateless: no __init__ / no
    # instance state, the case dict (with its current_tick stamp) is
    # threaded by the caller; NOT in _STATEFUL_SEGMENTS. Binds its
    # TickCaseRequest service model verbatim, audited)
    ("detective", "tick_case", DetectiveTickService, TickCaseRequest),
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
    # save (WAVE0-2/6-ROUTES, STATEFUL — sealed-envelope store owned by
    # the instance, save IN _STATEFUL_SEGMENTS; register_migration
    # takes a callable step and has no route)
    ("save", "create_save", SaveMechanicsService, CreateSaveRequest),
    ("save", "load_save", SaveMechanicsService, LoadSaveRequest),
    ("save", "migrate_save", SaveMechanicsService, MigrateSaveRequest),
    ("save", "list_saves", SaveMechanicsService, ListSavesRequest),
    ("save", "delete_save", SaveMechanicsService, DeleteSaveRequest),
    # events (WAVE0-2/6-ROUTES, STATEFUL — owned EventBus, events IN
    # _STATEFUL_SEGMENTS; subscribe takes a callable handler and the
    # bus property is not an op, neither has a route; unsubscribe /
    # publish-envelope / list-dead-letters bind route-local models)
    ("events", "publish_event", EventsMechanicsService, PublishEventRequest),
    (
        "events",
        "publish_envelope",
        EventsMechanicsService,
        _EventsPublishEnvelopeRequest,
    ),
    (
        "events",
        "unsubscribe",
        EventsMechanicsService,
        _EventsUnsubscribeRequest,
    ),
    ("events", "list_events", EventsMechanicsService, ListEventsRequest),
    ("events", "replay_events", EventsMechanicsService, ReplayEventsRequest),
    ("events", "list_dead_letters", EventsMechanicsService, _TenantOnlyRequest),
    # survival (WAVE0-2/6-ROUTES, STATEFUL — per-profile physiology
    # store, survival IN _STATEFUL_SEGMENTS; profile_id rides the
    # service models' extra="allow" pass-through, default "default")
    (
        "survival",
        "get_physiology_state",
        SurvivalMechanicsService,
        GetPhysiologyStateRequest,
    ),
    (
        "survival",
        "tick_physiology",
        SurvivalMechanicsService,
        TickPhysiologyRequest,
    ),
    ("survival", "apply_eat", SurvivalMechanicsService, ApplyEatRequest),
    ("survival", "apply_drink", SurvivalMechanicsService, ApplyDrinkRequest),
    ("survival", "apply_rest", SurvivalMechanicsService, ApplyRestRequest),
    ("survival", "apply_warm", SurvivalMechanicsService, ApplyWarmRequest),
    ("survival", "apply_cool", SurvivalMechanicsService, ApplyCoolRequest),
    # inventory (WAVE0-2/6-ROUTES, stateless — no __init__, the state
    # dict is threaded by the caller, inventory NOT in
    # _STATEFUL_SEGMENTS; EncumbranceRequest serves get_encumbrance
    # and movement_stats, identical field sets)
    ("inventory", "add_item", InventoryMechanicsService, AddItemRequest),
    ("inventory", "remove_item", InventoryMechanicsService, RemoveItemRequest),
    (
        "inventory",
        "get_encumbrance",
        InventoryMechanicsService,
        EncumbranceRequest,
    ),
    (
        "inventory",
        "movement_stats",
        InventoryMechanicsService,
        EncumbranceRequest,
    ),
    ("inventory", "can_carry", InventoryMechanicsService, CanCarryRequest),
    ("inventory", "transfer_to", InventoryMechanicsService, TransferRequest),
    # security (WAVE0-2/6-ROUTES, STATEFUL — owned network registry,
    # security IN _STATEFUL_SEGMENTS; set_device_state's tick kwarg
    # takes the service default over HTTP, see module docstring)
    (
        "security",
        "register_network",
        SecurityMechanicsService,
        RegisterNetworkRequest,
    ),
    (
        "security",
        "register_device",
        SecurityMechanicsService,
        RegisterDeviceRequest,
    ),
    (
        "security",
        "set_device_state",
        SecurityMechanicsService,
        SetDeviceStateRequest,
    ),
    (
        "security",
        "issue_credential",
        SecurityMechanicsService,
        IssueCredentialRequest,
    ),
    (
        "security",
        "revoke_credential",
        SecurityMechanicsService,
        RevokeCredentialRequest,
    ),
    (
        "security",
        "check_credential",
        SecurityMechanicsService,
        CheckCredentialRequest,
    ),
    (
        "security",
        "check_access",
        SecurityMechanicsService,
        CheckAccessRequest,
    ),
    (
        "security",
        "trigger_alarm",
        SecurityMechanicsService,
        TriggerAlarmRequest,
    ),
    (
        "security",
        "acknowledge_alarm",
        SecurityMechanicsService,
        AcknowledgeAlarmRequest,
    ),
    (
        "security",
        "resolve_alarm",
        SecurityMechanicsService,
        ResolveAlarmRequest,
    ),
    ("security", "tick_network", SecurityMechanicsService, TickNetworkRequest),
    (
        "security",
        "get_network_state",
        SecurityMechanicsService,
        GetNetworkStateRequest,
    ),
    ("security", "dump_state", SecurityMechanicsService, DumpStateRequest),
    ("security", "load_state", SecurityMechanicsService, LoadStateRequest),
    # crowd (WAVE0-2/6-ROUTES, STATEFUL — owned agent registry, crowd
    # IN _STATEFUL_SEGMENTS)
    ("crowd", "spawn_agent", CrowdMechanicsService, SpawnAgentRequest),
    ("crowd", "tick_crowd", CrowdMechanicsService, TickCrowdRequest),
    ("crowd", "set_goal", CrowdMechanicsService, SetGoalRequest),
    ("crowd", "trigger_panic", CrowdMechanicsService, TriggerPanicRequest),
    ("crowd", "get_agent", CrowdMechanicsService, GetAgentRequest),
    ("crowd", "list_agents", CrowdMechanicsService, ListAgentsRequest),
    ("crowd", "density_at", CrowdMechanicsService, DensityAtRequest),
    ("crowd", "get_density_grid", CrowdMechanicsService, DensityGridRequest),
    # hunting (WAVE0-2/6-ROUTES, STATEFUL — one in-memory world held by
    # the instance, hunting IN _STATEFUL_SEGMENTS; apply-hit / harvest
    # bind route-local models, species-table the tenant-only model;
    # reset_state is a test/host helper with no route)
    ("hunting", "spawn_prey", HuntingMechanicsService, SpawnPreyRequest),
    ("hunting", "get_animal", HuntingMechanicsService, GetAnimalRequest),
    ("hunting", "get_carcass", HuntingMechanicsService, GetCarcassRequest),
    ("hunting", "species_table", HuntingMechanicsService, _TenantOnlyRequest),
    ("hunting", "perceive", HuntingMechanicsService, PerceiveRequest),
    ("hunting", "apply_hit", HuntingMechanicsService, _HuntingApplyHitRequest),
    ("hunting", "tick", HuntingMechanicsService, HuntingTickRequest),
    ("hunting", "harvest", HuntingMechanicsService, _HuntingHarvestRequest),
    ("hunting", "query_trail", HuntingMechanicsService, QueryTrailRequest),
    # law (WAVE0-2/6-ROUTES, STATEFUL — owned zones/units/profiles/
    # orders world, law IN _STATEFUL_SEGMENTS; list-*/export-state
    # bind the tenant-only model, restore-state its route-local model)
    ("law", "configure_world", LawMechanicsService, ConfigureWorldRequest),
    ("law", "add_unit", LawMechanicsService, AddUnitRequest),
    ("law", "report_crime", LawMechanicsService, ReportCrimeRequest),
    ("law", "tick_law", LawMechanicsService, TickLawRequest),
    ("law", "get_wanted", LawMechanicsService, GetWantedRequest),
    ("law", "dispatch", LawMechanicsService, DispatchRequest),
    (
        "law",
        "resolve_encounter",
        LawMechanicsService,
        ResolveEncounterRequest,
    ),
    ("law", "serve_sentence", LawMechanicsService, ServeSentenceRequest),
    ("law", "release", LawMechanicsService, ReleaseRequest),
    ("law", "list_units", LawMechanicsService, _TenantOnlyRequest),
    ("law", "list_profiles", LawMechanicsService, _TenantOnlyRequest),
    ("law", "export_state", LawMechanicsService, _TenantOnlyRequest),
    ("law", "restore_state", LawMechanicsService, _LawRestoreStateRequest),
    # factions (WAVE0-2/6-ROUTES, STATEFUL — the FactionSystem holder
    # mutates when state is omitted, factions IN _STATEFUL_SEGMENTS;
    # get_state reuses TerritoryMapRequest, discovery_progress-style
    # alias pattern in reverse — identical fields, one model)
    (
        "factions",
        "tick_faction_system",
        FactionTickService,
        TickFactionSystemRequest,
    ),
    (
        "factions",
        "apply_faction_action",
        FactionTickService,
        ApplyFactionActionRequest,
    ),
    (
        "factions",
        "get_territory_map",
        FactionTickService,
        TerritoryMapRequest,
    ),
    ("factions", "get_relations", FactionTickService, RelationsRequest),
    ("factions", "get_reputation", FactionTickService, ReputationRequest),
    (
        "factions",
        "get_state",
        FactionTickService,
        TerritoryMapRequest,
    ),
    # psych (WAVE0-2/6-ROUTES, STATEFUL — per-profile psych store,
    # psych IN _STATEFUL_SEGMENTS; profile_id rides extra="allow"
    # like survival)
    ("psych", "get_psych_state", PsychMechanicsService, GetPsychStateRequest),
    ("psych", "tick_psych", PsychMechanicsService, TickPsychRequest),
    (
        "psych",
        "capability_query",
        PsychMechanicsService,
        CapabilityQueryRequest,
    ),
    ("psych", "calm_down", PsychMechanicsService, CalmDownRequest),
    ("psych", "desensitize", PsychMechanicsService, DesensitizeRequest),
    # discovery (WAVE0-2/6-ROUTES, STATEFUL — the internal ledger
    # mutates when records is omitted, discovery IN
    # _STATEFUL_SEGMENTS on its own segment; has-discovered binds a
    # route-local model; the discovery_progress alias omitted)
    (
        "discovery",
        "record_discovery",
        DiscoveryLedgerService,
        RecordDiscoveryRequest,
    ),
    (
        "discovery",
        "verify_discovery",
        DiscoveryLedgerService,
        VerifyDiscoveryRequest,
    ),
    (
        "discovery",
        "get_discoveries",
        DiscoveryLedgerService,
        ListDiscoveriesRequest,
    ),
    (
        "discovery",
        "has_discovered",
        DiscoveryLedgerService,
        _DiscoveryHasDiscoveredRequest,
    ),
    (
        "discovery",
        "completeness",
        DiscoveryLedgerService,
        DiscoveryProgressRequest,
    ),
    # vehicles-combat (WAVE0-2/6-ROUTES, STATEFUL — owned combat-
    # vehicle registry, vehicles-combat IN _STATEFUL_SEGMENTS on its
    # own segment (vehicles/apply-damage already belongs to the
    # drivable-vehicle facade); reset_state excluded, test helper)
    (
        "vehicles-combat",
        "create_combat_vehicle",
        VehicleCombatMechanicsService,
        CreateCombatVehicleRequest,
    ),
    (
        "vehicles-combat",
        "vehicle_state",
        VehicleCombatMechanicsService,
        VehicleStateRequest,
    ),
    (
        "vehicles-combat",
        "apply_damage",
        VehicleCombatMechanicsService,
        VehicleApplyDamageRequest,
    ),
    (
        "vehicles-combat",
        "tick_vehicle",
        VehicleCombatMechanicsService,
        VehicleTickRequest,
    ),
    (
        "vehicles-combat",
        "resolve_attack",
        VehicleCombatMechanicsService,
        VehicleResolveAttackRequest,
    ),
    # mining (WAVE0-2/6-ROUTES-R2, STATEFUL — owned deposits/cells/
    # surveyed/packets/lots registries, mining IN _STATEFUL_SEGMENTS;
    # every service request model binds verbatim, audited)
    (
        "mining",
        "generate_deposits",
        MiningMechanicsService,
        GenerateDepositsRequest,
    ),
    (
        "mining",
        "register_deposit",
        MiningMechanicsService,
        RegisterDepositRequest,
    ),
    ("mining", "get_deposit", MiningMechanicsService, GetDepositRequest),
    ("mining", "prospect", MiningMechanicsService, ProspectRequest),
    ("mining", "get_survey", MiningMechanicsService, GetSurveyRequest),
    (
        "mining",
        "advance_deposit",
        MiningMechanicsService,
        AdvanceDepositRequest,
    ),
    ("mining", "extract", MiningMechanicsService, ExtractRequest),
    ("mining", "refine", MiningMechanicsService, RefineRequest),
    ("mining", "split_packet", MiningMechanicsService, SplitPacketRequest),
    ("mining", "merge_packets", MiningMechanicsService, MergePacketsRequest),
    (
        "mining",
        "verify_provenance",
        MiningMechanicsService,
        VerifyProvenanceRequest,
    ),
    # cosmos (WAVE0-2/6-ROUTES-R2, STATEFUL — owned system registry +
    # surface cache, cosmos IN _STATEFUL_SEGMENTS; gated by
    # TERRAFORGE_COSMOS_ENABLED inside the service; atmosphere-query
    # binds the route-local model, system_at_tick alias and the
    # clear_registry test helper excluded — see module docstring)
    (
        "cosmos",
        "generate_star_system",
        CosmosMechanicsService,
        GenerateStarSystemRequest,
    ),
    (
        "cosmos",
        "get_system_at_tick",
        CosmosMechanicsService,
        SystemAtTickRequest,
    ),
    (
        "cosmos",
        "generate_planet_surface",
        CosmosMechanicsService,
        GeneratePlanetSurfaceRequest,
    ),
    (
        "cosmos",
        "atmosphere_query",
        CosmosMechanicsService,
        _CosmosAtmosphereQueryRequest,
    ),
    # space (WAVE5C-ROUTES, STATEFUL — owned ship + salvage registries,
    # space IN _STATEFUL_SEGMENTS; gated by GAME_ENGINE_ENABLED inside
    # the service; plan-burn binds the route-local model, the
    # propagate alias and the clear_registry test helper excluded —
    # see module docstring)
    ("space", "register_ship", SpaceMechanicsService, RegisterShipRequest),
    ("space", "get_ship", SpaceMechanicsService, GetShipRequest),
    ("space", "plan_burn", SpaceMechanicsService, _SpacePlanBurnRequest),
    ("space", "apply_burn", SpaceMechanicsService, ApplyBurnRequest),
    ("space", "refuel_ship", SpaceMechanicsService, RefuelShipRequest),
    ("space", "propagate_ship", SpaceMechanicsService, PropagateShipRequest),
    ("space", "scan_salvage", SpaceMechanicsService, ScanSalvageRequest),
    ("space", "claim_salvage", SpaceMechanicsService, ClaimSalvageRequest),
    # medical (MECHANICS-R4-ROUTES, stateless — MedicalMechanicsService
    # defines no __init__ / assigns no instance state; the patient dict
    # is threaded by the caller between POSTs, medical NOT in
    # _STATEFUL_SEGMENTS; service request models bind verbatim)
    ("medical", "triage", MedicalMechanicsService, TriageRequest),
    (
        "medical",
        "apply_treatment",
        MedicalMechanicsService,
        ApplyTreatmentRequest,
    ),
    ("medical", "tick_patient", MedicalMechanicsService, TickPatientRequest),
    # missions (MECHANICS-R4-ROUTES, STATEFUL — owned MissionGraph +
    # NarrativeFactStore + per-profile states, missions IN
    # _STATEFUL_SEGMENTS; load-state binds the route-local model,
    # dump-state the aliased model, set_fact alias excluded — see
    # module docstring)
    (
        "missions",
        "register_graph",
        MissionGraphService,
        RegisterMissionGraphRequest,
    ),
    (
        "missions",
        "record_fact",
        MissionGraphService,
        RecordNarrativeFactRequest,
    ),
    ("missions", "get_facts", MissionGraphService, GetNarrativeFactsRequest),
    (
        "missions",
        "available_missions",
        MissionGraphService,
        ListAvailableMissionsRequest,
    ),
    (
        "missions",
        "resolve_outcomes",
        MissionGraphService,
        ResolveMissionOutcomesRequest,
    ),
    (
        "missions",
        "get_mission_state",
        MissionGraphService,
        GetMissionStateRequest,
    ),
    ("missions", "dump_state", MissionGraphService, MissionsDumpStateRequest),
    ("missions", "load_state", MissionGraphService, _MissionsLoadStateRequest),
    # detective-evidence (MECHANICS-R4-ROUTES, STATEFUL — owned custody
    # records + feed registry + HypothesisEngine, detective-evidence IN
    # _STATEFUL_SEGMENTS on its own segment beside the stateless
    # detective segment; all methods bind route-local models — the
    # service_api layer defines none; reset helper excluded)
    (
        "detective-evidence",
        "custody_collect",
        DetectiveEvidenceService,
        _DetectiveEvidenceCustodyHolderRequest,
    ),
    (
        "detective-evidence",
        "custody_transfer",
        DetectiveEvidenceService,
        _DetectiveEvidenceCustodyTransferRequest,
    ),
    (
        "detective-evidence",
        "custody_seal",
        DetectiveEvidenceService,
        _DetectiveEvidenceCustodyHolderRequest,
    ),
    (
        "detective-evidence",
        "custody_open",
        DetectiveEvidenceService,
        _DetectiveEvidenceCustodyHolderRequest,
    ),
    (
        "detective-evidence",
        "custody_store",
        DetectiveEvidenceService,
        _DetectiveEvidenceCustodyHolderRequest,
    ),
    (
        "detective-evidence",
        "custody_verify",
        DetectiveEvidenceService,
        _DetectiveEvidenceCustodyVerifyRequest,
    ),
    (
        "detective-evidence",
        "custody_list_chain",
        DetectiveEvidenceService,
        _DetectiveEvidenceCustodyListChainRequest,
    ),
    (
        "detective-evidence",
        "surveillance_register_feed",
        DetectiveEvidenceService,
        _DetectiveEvidenceSurveillanceRegisterFeedRequest,
    ),
    (
        "detective-evidence",
        "surveillance_add_segment",
        DetectiveEvidenceService,
        _DetectiveEvidenceSurveillanceAddSegmentRequest,
    ),
    (
        "detective-evidence",
        "surveillance_query_footage",
        DetectiveEvidenceService,
        _DetectiveEvidenceSurveillanceQueryFootageRequest,
    ),
    (
        "detective-evidence",
        "surveillance_advance_retention",
        DetectiveEvidenceService,
        _DetectiveEvidenceSurveillanceAdvanceRetentionRequest,
    ),
    (
        "detective-evidence",
        "surveillance_subject_seen",
        DetectiveEvidenceService,
        _DetectiveEvidenceSurveillanceSubjectSeenRequest,
    ),
    (
        "detective-evidence",
        "hypothesis_create",
        DetectiveEvidenceService,
        _DetectiveEvidenceHypothesisCreateRequest,
    ),
    (
        "detective-evidence",
        "hypothesis_link_evidence",
        DetectiveEvidenceService,
        _DetectiveEvidenceHypothesisLinkEvidenceRequest,
    ),
    (
        "detective-evidence",
        "hypothesis_recompute",
        DetectiveEvidenceService,
        _DetectiveEvidenceHypothesisRecomputeRequest,
    ),
    (
        "detective-evidence",
        "hypothesis_rank",
        DetectiveEvidenceService,
        _DetectiveEvidenceHypothesisRankRequest,
    ),
    # table-games (MECHANICS-R5-ROUTES, STATEFUL — owned SessionManager +
    # session/tournament registries, table-games IN _STATEFUL_SEGMENTS;
    # every method binds a route-local model — the service_api layer
    # defines none; gated by GAME_MECHANICS_TABLE_GAMES_ENABLED inside
    # the service — see module docstring)
    (
        "table-games",
        "create_session",
        TableGamesService,
        _TableGamesCreateSessionRequest,
    ),
    (
        "table-games",
        "submit_move",
        TableGamesService,
        _TableGamesSubmitMoveRequest,
    ),
    ("table-games", "get_session", TableGamesService, _TableGamesSessionRequest),
    (
        "table-games",
        "verify_session",
        TableGamesService,
        _TableGamesSessionRequest,
    ),
    (
        "table-games",
        "abandon_session",
        TableGamesService,
        _TableGamesAbandonSessionRequest,
    ),
    (
        "table-games",
        "create_tournament",
        TableGamesService,
        _TableGamesCreateTournamentRequest,
    ),
    (
        "table-games",
        "report_match_result",
        TableGamesService,
        _TableGamesReportMatchResultRequest,
    ),
    (
        "table-games",
        "get_tournament",
        TableGamesService,
        _TableGamesGetTournamentRequest,
    ),
    # mobility (MECHANICS-R5-ROUTES, STATEFUL — owned per-profile
    # mobility/rehab records, mobility IN _STATEFUL_SEGMENTS; service
    # request models bind verbatim; host dump/load excluded per the
    # slice op list)
    (
        "mobility",
        "mobility_profile",
        MobilityMechanicsService,
        MobilityProfileRequest,
    ),
    (
        "mobility",
        "rehab_plan_start",
        MobilityMechanicsService,
        RehabPlanStartRequest,
    ),
    (
        "mobility",
        "rehab_progress_tick",
        MobilityMechanicsService,
        RehabProgressTickRequest,
    ),
    (
        "mobility",
        "get_rehab_plan",
        MobilityMechanicsService,
        GetRehabPlanRequest,
    ),
    # training (MECHANICS-R5-ROUTES, STATEFUL — owned per-profile skill
    # /plan/achievement registry, training IN _STATEFUL_SEGMENTS;
    # route-local models bind; host dump/load-profile excluded)
    (
        "training",
        "start_training",
        SurvivalTrainingService,
        _TrainingStartTrainingRequest,
    ),
    (
        "training",
        "practice_training",
        SurvivalTrainingService,
        _TrainingPracticeTrainingRequest,
    ),
    ("training", "get_skills", SurvivalTrainingService, _TrainingProfileRequest),
    (
        "training",
        "skill_check",
        SurvivalTrainingService,
        _TrainingSkillCheckRequest,
    ),
    (
        "training",
        "record_achievement_event",
        SurvivalTrainingService,
        _TrainingRecordAchievementEventRequest,
    ),
    (
        "training",
        "list_achievements",
        SurvivalTrainingService,
        _TrainingProfileRequest,
    ),
    # rpg-condition (MECHANICS-R5-ROUTES, STATEFUL — owned condition +
    # performance-history registries, rpg-condition IN
    # _STATEFUL_SEGMENTS on its own segment beside the stateless rpg
    # segment; service request models bind verbatim; host dump/load
    # excluded per the slice op list)
    (
        "rpg-condition",
        "condition_score",
        RpgConditionService,
        ConditionScoreRequest,
    ),
    (
        "rpg-condition",
        "record_performance_history",
        RpgConditionService,
        RecordPerformanceHistoryRequest,
    ),
    (
        "rpg-condition",
        "get_performance_history",
        RpgConditionService,
        GetPerformanceHistoryRequest,
    ),
    # combat-flanking (MECHANICS-R5-ROUTES, STATEFUL — owned unit/squad
    # registries + order queue, combat-flanking IN _STATEFUL_SEGMENTS
    # on its own segment beside the stateless combat segment;
    # route-local models bind; flank_angle alias routed per the slice
    # op list (documented deviation); reset excluded)
    (
        "combat-flanking",
        "register_unit",
        CombatFlankingService,
        _FlankingRegisterUnitRequest,
    ),
    (
        "combat-flanking",
        "register_squad",
        CombatFlankingService,
        _FlankingRegisterSquadRequest,
    ),
    ("combat-flanking", "get_unit", CombatFlankingService, _FlankingGetUnitRequest),
    ("combat-flanking", "list_units", CombatFlankingService, _TenantOnlyRequest),
    (
        "combat-flanking",
        "get_squad",
        CombatFlankingService,
        _FlankingGetSquadRequest,
    ),
    (
        "combat-flanking",
        "cover_score",
        CombatFlankingService,
        _FlankingCoverScoreRequest,
    ),
    (
        "combat-flanking",
        "flank_detect",
        CombatFlankingService,
        _FlankingFlankDetectRequest,
    ),
    (
        "combat-flanking",
        "flank_angle",
        CombatFlankingService,
        _FlankingFlankDetectRequest,
    ),
    (
        "combat-flanking",
        "record_flank_event",
        CombatFlankingService,
        _FlankingRecordFlankEventRequest,
    ),
    (
        "combat-flanking",
        "countermeasure_posture",
        CombatFlankingService,
        _FlankingCountermeasurePostureRequest,
    ),
    (
        "combat-flanking",
        "tick_countermeasures",
        CombatFlankingService,
        _FlankingTickCountermeasuresRequest,
    ),
    (
        "combat-flanking",
        "advance_tick",
        CombatFlankingService,
        _FlankingAdvanceTickRequest,
    ),
    (
        "combat-flanking",
        "issue_order",
        CombatFlankingService,
        _FlankingIssueOrderRequest,
    ),
    (
        "combat-flanking",
        "get_orders",
        CombatFlankingService,
        _FlankingGetOrdersRequest,
    ),
    (
        "combat-flanking",
        "effective_order",
        CombatFlankingService,
        _FlankingGetOrdersRequest,
    ),
    # stealth-sensors (MECHANICS-R5-ROUTES, STATEFUL — owned sensor
    # profile registry, stealth-sensors IN _STATEFUL_SEGMENTS on its
    # own segment beside the stateless stealth segment; route-local
    # models bind)
    (
        "stealth-sensors",
        "register_profile",
        SensorContractService,
        _SensorsRegisterProfileRequest,
    ),
    (
        "stealth-sensors",
        "get_profile",
        SensorContractService,
        _SensorsGetProfileRequest,
    ),
    ("stealth-sensors", "observe", SensorContractService, _SensorsObserveRequest),
    (
        "stealth-sensors",
        "occlusion_query",
        SensorContractService,
        _SensorsOcclusionQueryRequest,
    ),
    (
        "stealth-sensors",
        "profile_with_equipment",
        SensorContractService,
        _SensorsProfileWithEquipmentRequest,
    ),
    # factions-logistics (MECHANICS-R5-ROUTES, STATEFUL — the owned
    # LogisticsSystem holder mutates when state is omitted,
    # factions-logistics IN _STATEFUL_SEGMENTS on its own segment
    # beside the factions segment; get-state/load-state bind
    # route-local models, dump-state the aliased service model)
    (
        "factions-logistics",
        "register_route",
        LogisticsService,
        RegisterRouteRequest,
    ),
    (
        "factions-logistics",
        "create_route_network",
        LogisticsService,
        CreateRouteNetworkRequest,
    ),
    (
        "factions-logistics",
        "dispatch_convoy",
        LogisticsService,
        DispatchConvoyRequest,
    ),
    (
        "factions-logistics",
        "tick_logistics",
        LogisticsService,
        TickLogisticsRequest,
    ),
    (
        "factions-logistics",
        "get_stockpiles",
        LogisticsService,
        StockpilesRequest,
    ),
    ("factions-logistics", "get_convoy", LogisticsService, ConvoyRequest),
    (
        "factions-logistics",
        "find_shortest_path",
        LogisticsService,
        ShortestPathRequest,
    ),
    (
        "factions-logistics",
        "get_state",
        LogisticsService,
        _FactionsLogisticsGetStateRequest,
    ),
    (
        "factions-logistics",
        "dump_state",
        LogisticsService,
        FactionsLogisticsDumpStateRequest,
    ),
    (
        "factions-logistics",
        "load_state",
        LogisticsService,
        _FactionsLogisticsLoadStateRequest,
    ),
    # infection-mutations (MECHANICS-R5-ROUTES, STATEFUL — owned mutant
    # registry + stimuli, infection-mutations IN _STATEFUL_SEGMENTS;
    # service request models bind verbatim)
    (
        "infection-mutations",
        "register_mutant",
        MutationService,
        RegisterMutantRequest,
    ),
    (
        "infection-mutations",
        "tick_mutations",
        MutationService,
        TickMutationsRequest,
    ),
    (
        "infection-mutations",
        "apply_stimulus",
        MutationService,
        ApplyStimulusRequest,
    ),
    ("infection-mutations", "get_mutant", MutationService, GetMutantRequest),
    # destruction-nav (MECHANICS-R5-ROUTES, STATEFUL — owned grid +
    # stored-query registry, destruction-nav IN _STATEFUL_SEGMENTS on
    # its own new segment beside the stateless destruction segment;
    # the 11 ops the FE nav hook specifies; grid-info/dump-state bind
    # the tenant-only model, the rest their service models verbatim;
    # singleton wired with the save snapshot store — see _service_for)
    ("destruction-nav", "grid_info", DestructionNavService, _TenantOnlyRequest),
    (
        "destruction-nav",
        "get_blocked_cells",
        DestructionNavService,
        DestructionNavGetBlockedCellsRequest,
    ),
    (
        "destruction-nav",
        "find_path",
        DestructionNavService,
        DestructionNavFindPathRequest,
    ),
    (
        "destruction-nav",
        "is_cell_blocked",
        DestructionNavService,
        DestructionNavIsCellBlockedRequest,
    ),
    (
        "destruction-nav",
        "block_cells",
        DestructionNavService,
        DestructionNavBlockCellsRequest,
    ),
    (
        "destruction-nav",
        "unblock_cells",
        DestructionNavService,
        DestructionNavUnblockCellsRequest,
    ),
    (
        "destruction-nav",
        "repair_cells",
        DestructionNavService,
        DestructionNavRepairCellsRequest,
    ),
    ("destruction-nav", "dump_state", DestructionNavService, _TenantOnlyRequest),
    (
        "destruction-nav",
        "load_state",
        DestructionNavService,
        DestructionNavLoadStateRequest,
    ),
    (
        "destruction-nav",
        "persist_snapshot",
        DestructionNavService,
        DestructionNavPersistSnapshotRequest,
    ),
    (
        "destruction-nav",
        "restore_snapshot",
        DestructionNavService,
        DestructionNavRestoreSnapshotRequest,
    ),
    # law-evidence (MECHANICS-R5-ROUTES, STATEFUL — owned evidence /
    # jurisdiction / corruption worlds, law-evidence IN
    # _STATEFUL_SEGMENTS on its own segment beside the law segment;
    # 6 ops bind service models, 8 bind route-local models;
    # record_crime_heat alias + host export/restore excluded)
    (
        "law-evidence",
        "register_evidence",
        LawEvidenceService,
        RegisterEvidenceRequest,
    ),
    (
        "law-evidence",
        "link_evidence_crime",
        LawEvidenceService,
        LinkEvidenceRequest,
    ),
    (
        "law-evidence",
        "analyze_evidence",
        LawEvidenceService,
        AnalyzeEvidenceRequest,
    ),
    (
        "law-evidence",
        "get_evidence",
        LawEvidenceService,
        _LawEvidenceGetEvidenceRequest,
    ),
    (
        "law-evidence",
        "list_evidence",
        LawEvidenceService,
        _LawEvidenceListEvidenceRequest,
    ),
    (
        "law-evidence",
        "expunge_expired_evidence",
        LawEvidenceService,
        _LawEvidenceExpungeRequest,
    ),
    (
        "law-evidence",
        "register_subject",
        LawEvidenceService,
        _LawEvidenceRegisterSubjectRequest,
    ),
    (
        "law-evidence",
        "match_identity",
        LawEvidenceService,
        MatchIdentityRequest,
    ),
    (
        "law-evidence",
        "set_jurisdiction_zone",
        LawEvidenceService,
        SetJurisdictionZoneRequest,
    ),
    (
        "law-evidence",
        "record_jurisdiction_crime",
        LawEvidenceService,
        _LawEvidenceRecordJurisdictionCrimeRequest,
    ),
    (
        "law-evidence",
        "get_jurisdiction_wanted",
        LawEvidenceService,
        _LawEvidenceGetJurisdictionWantedRequest,
    ),
    (
        "law-evidence",
        "tick_jurisdiction",
        LawEvidenceService,
        _LawEvidenceTickJurisdictionRequest,
    ),
    (
        "law-evidence",
        "register_official",
        LawEvidenceService,
        _LawEvidenceRegisterOfficialRequest,
    ),
    (
        "law-evidence",
        "offer_bribe",
        LawEvidenceService,
        OfferBribeRequest,
    ),
    # builds (MECHANICS-R5-ROUTES, STATEFUL — owned build-profile +
    # director registries, builds IN _STATEFUL_SEGMENTS; create/derive/
    # load bind route-local models, dump-state the tenant-only model,
    # the rest their service models verbatim — see module docstring)
    (
        "builds",
        "create_build_profile",
        BuildsMechanicsService,
        _BuildsCreateProfileRequest,
    ),
    (
        "builds",
        "get_build_profile",
        BuildsMechanicsService,
        GetBuildProfileRequest,
    ),
    (
        "builds",
        "derive_build",
        BuildsMechanicsService,
        _BuildsDeriveBuildRequest,
    ),
    (
        "builds",
        "record_performance",
        BuildsMechanicsService,
        RecordPerformanceRequest,
    ),
    (
        "builds",
        "get_difficulty",
        BuildsMechanicsService,
        GetDifficultyRequest,
    ),
    ("builds", "dump_state", BuildsMechanicsService, _TenantOnlyRequest),
    ("builds", "load_state", BuildsMechanicsService, _BuildsLoadStateRequest),
    # world-host (WORLD-HOST-ROUTES; STATEFUL — the singleton is the
    # host composition root get_default_host(), see _service_for.
    # dump_state / load_state / register_adapter (+ unregister /
    # restore) are host ops per host service_api and get no route.)
    ("world-host", "tick_world", WorldHostService, TickWorldRequest),
    ("world-host", "get_world_state", WorldHostService, GetWorldStateRequest),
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
# Wave 0-2/6 segments (WAVE0-2/6-ROUTES) are present — each facade
# owns instance state its sequence depends on (save store, event bus,
# physiology/psych profile stores, security network registry, crowd
# agents, hunting world, law world, faction-system holder, discovery
# ledger, combat-vehicle registry). ``inventory`` is verified
# stateless (no ``__init__``; state dict threaded by the caller) and
# stays absent.
# ``mining`` / ``cosmos`` (WAVE0-2/6-ROUTES-R2) are likewise present —
# mining owns its deposit/cell/survey/packet/lot registries + sequence
# counters, cosmos owns its system registry + surface cache.
# ``space`` (WAVE5C-ROUTES) is likewise present — it owns its ship +
# salvage registries.
# ``missions`` / ``detective-evidence`` (MECHANICS-R4-ROUTES) are
# likewise present — missions owns its graph + fact store + profile
# states, detective-evidence its custody/feed/hypothesis registries.
# ``medical`` (MECHANICS-R4-ROUTES) is likewise absent — no
# ``__init__``, no instance mutation beyond the static ``_run``
# helper; the patient dict is threaded by the caller.
# All eleven MECHANICS-R5-ROUTES segments are present — each facade
# owns instance registries its op sequences depend on between POSTs
# (table sessions/tournaments, mobility/rehab records, training
# profiles, condition histories, flanking units/orders, sensor
# profiles, the logistics system holder, the mutant registry, the
# nav grid, the law-evidence worlds, build profiles/directors).
# ``world-host`` (WORLD-HOST-ROUTES) is likewise present — the host
# owns the unified world state + tick count + adapter registry its
# tick/get-state ops depend on between POSTs; its singleton is the
# host composition root ``get_default_host()`` (see ``_service_for``).
# See module docstring.
_STATEFUL_SEGMENTS = frozenset(
    {
        "builds",
        "collaboration",
        "combat-flanking",
        "cosmos",
        "crowd",
        "destruction-nav",
        "detective-evidence",
        "discovery",
        "events",
        "factions",
        "factions-logistics",
        "hunting",
        "infection-mutations",
        "law",
        "law-evidence",
        "minigames",
        "mining",
        "missions",
        "mobility",
        "psych",
        "rpg-condition",
        "save",
        "security",
        "settlement",
        "space",
        "stealth-sensors",
        "survival",
        "table-games",
        "training",
        "vehicles",
        "vehicles-combat",
        "world-host",
        "economy",
    }
)
_SERVICE_SINGLETONS: dict[type, Any] = {}


def _service_for(segment: str, service_class: type) -> Any:
    """Resolve the service instance for one row.

    Stateful segments get the lazily-created per-class module
    singleton (created on first request, reused thereafter);
    every other segment keeps the INT-3c per-request instantiation.
    Special singleton constructions (each created exactly once, on
    first request for that segment):

    - ``destruction-nav``: wired with the save registry singleton as
      its duck-typed snapshot store (MECHANICS-R5-ROUTES).
    - ``survival`` / ``psych`` (WORLD-HOST-PERSISTENCE): wired with
      ``snapshot_store=get_default_save_service()`` (lazy import
      inside this factory to avoid cycles) and restored once via
      ``restore_from_snapshots()`` under a guarded try/except — a
      restore failure logs a warning and never breaks router startup.
    - ``world-host`` (WORLD-HOST-ROUTES): the host composition root
      ``get_default_host()`` singleton (lazy import inside this
      factory), so tick/get-state share one wired world.
    """
    if segment not in _STATEFUL_SEGMENTS:
        return service_class()
    service = _SERVICE_SINGLETONS.get(service_class)
    if service is None:
        if segment == "world-host":
            # WORLD-HOST-ROUTES: singleton = the host composition
            # root factory (get_default_host exists in host
            # service_api), which wires the real subsystem adapters.
            from common_lib.modules.game_engine.mechanics.host.service_api import (
                get_default_host,
            )

            service = get_default_host()
        elif segment in ("survival", "psych"):
            # WORLD-HOST-PERSISTENCE: wire the save registry singleton
            # as the duck-typed snapshot store so every mutating op
            # persists its dump_state envelope, then restore the
            # latest snapshots once. The import is lazy (inside this
            # factory) to avoid cycles at router load. Restore is
            # guarded: failure (damaged snapshot, store down, flag
            # off at first request) logs a warning and keeps the
            # singleton — it must not break router startup.
            # (Aliased local import: importing the bare name here would
            # make it function-local and break the destruction-nav
            # branch below, which uses the module-level import.)
            from common_lib.modules.game_engine.mechanics.save.service_api import (
                get_default_save_service as _get_default_save_service,
            )

            service = service_class(snapshot_store=_get_default_save_service())
            try:
                service.restore_from_snapshots()
            except Exception as exc:  # restore must never break startup
                logger.warning(
                    "mechanics router: %s restore_from_snapshots failed at "
                    "singleton creation — continuing with in-memory state: %s: %s",
                    segment,
                    type(exc).__name__,
                    exc,
                )
        elif segment == "destruction-nav":
            # MECHANICS-R5-ROUTES: wire the save registry singleton as
            # the nav service's duck-typed snapshot store
            # (put_snapshot/get_snapshot) so persist_snapshot /
            # restore_snapshot work over HTTP instead of raising the
            # service's typed not-configured error. Destruction-nav
            # only — every other segment keeps the no-arg construction.
            service = service_class(snapshot_store=get_default_save_service())
        else:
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
