"""FastAPI CRUD router for Game Mechanic Blueprints & Instances.

Backed by the Pydantic ``WorldHostConfig`` schema and pre-seeded with all
20 curated World Host instances so the UI works out of the box.
"""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from common_lib.modules.game_engine.mechanics.host.config_schema import WorldHostConfig
from common_lib.modules.game_engine.mechanics.host.presets import list_all_presets
from common_lib.modules.game_engine.mechanics.cosmos_space.config_schema import CosmosSpaceConfig
from common_lib.modules.game_engine.mechanics.cosmos_space.presets import list_cosmos_space_presets
from common_lib.modules.game_engine.mechanics.detective.config_schema import DetectiveConfig
from common_lib.modules.game_engine.mechanics.detective.presets import list_detective_presets
from common_lib.modules.game_engine.mechanics.law.config_schema import LawConfig
from common_lib.modules.game_engine.mechanics.law.presets import list_law_presets
from common_lib.modules.game_engine.mechanics.survival.config_schema import SurvivalConfig
from common_lib.modules.game_engine.mechanics.survival.presets import list_survival_presets
from common_lib.modules.game_engine.mechanics.medical.config_schema import MedicalConfig
from common_lib.modules.game_engine.mechanics.medical.presets import list_medical_presets
from common_lib.modules.game_engine.mechanics.combat.config_schema import CombatConfig
from common_lib.modules.game_engine.mechanics.combat.presets import list_combat_presets
from common_lib.modules.game_engine.mechanics.stealth.config_schema import StealthConfig
from common_lib.modules.game_engine.mechanics.stealth.presets import list_stealth_presets
from common_lib.modules.game_engine.mechanics.economy.config_schema import EconomyConfig
from common_lib.modules.game_engine.mechanics.economy.presets import list_economy_presets
from common_lib.modules.game_engine.mechanics.factions.config_schema import FactionsConfig
from common_lib.modules.game_engine.mechanics.factions.presets import list_factions_presets
from common_lib.modules.game_engine.mechanics.quests.config_schema import QuestsConfig
from common_lib.modules.game_engine.mechanics.quests.presets import list_quests_presets
from common_lib.modules.game_engine.mechanics.crafting.config_schema import CraftingConfig
from common_lib.modules.game_engine.mechanics.crafting.presets import list_crafting_presets
from common_lib.modules.game_engine.mechanics.inventory.config_schema import InventoryConfig
from common_lib.modules.game_engine.mechanics.inventory.presets import list_inventory_presets
from common_lib.modules.game_engine.mechanics.magic.config_schema import MagicConfig
from common_lib.modules.game_engine.mechanics.magic.presets import list_magic_presets
from common_lib.modules.game_engine.mechanics.vehicles.config_schema import VehiclesConfig
from common_lib.modules.game_engine.mechanics.vehicles.presets import list_vehicles_presets
from common_lib.modules.game_engine.mechanics.sailing.config_schema import SailingConfig
from common_lib.modules.game_engine.mechanics.sailing.presets import list_sailing_presets
from common_lib.modules.game_engine.mechanics.farming.config_schema import FarmingConfig
from common_lib.modules.game_engine.mechanics.farming.presets import list_farming_presets
from common_lib.modules.game_engine.mechanics.settlement.config_schema import SettlementConfig
from common_lib.modules.game_engine.mechanics.settlement.presets import list_settlement_presets
from common_lib.modules.game_engine.mechanics.time.config_schema import TimeConfig
from common_lib.modules.game_engine.mechanics.time.presets import list_time_presets
from common_lib.modules.game_engine.mechanics.environment.config_schema import EnvironmentConfig
from common_lib.modules.game_engine.mechanics.environment.presets import list_environment_presets
from common_lib.modules.game_engine.mechanics.social.config_schema import SocialConfig
from common_lib.modules.game_engine.mechanics.social.presets import list_social_presets
from common_lib.modules.game_engine.mechanics.nemesis.config_schema import NemesisConfig
from common_lib.modules.game_engine.mechanics.nemesis.presets import list_nemesis_presets
from common_lib.modules.game_engine.mechanics.llm_dialogue.config_schema import LlmDialogueConfig
from common_lib.modules.game_engine.mechanics.llm_dialogue.presets import list_llm_dialogue_presets
from common_lib.modules.game_engine.mechanics.mining.config_schema import MiningConfig
from common_lib.modules.game_engine.mechanics.mining.presets import list_mining_presets
from common_lib.modules.game_engine.mechanics.destruction.config_schema import DestructionConfig
from common_lib.modules.game_engine.mechanics.destruction.presets import list_destruction_presets
from common_lib.modules.game_engine.mechanics.security.config_schema import SecurityConfig
from common_lib.modules.game_engine.mechanics.security.presets import list_security_presets
from common_lib.modules.game_engine.mechanics.psych.config_schema import PsychConfig
from common_lib.modules.game_engine.mechanics.psych.presets import list_psych_presets
from common_lib.modules.game_engine.mechanics.infection.config_schema import InfectionConfig
from common_lib.modules.game_engine.mechanics.infection.presets import list_infection_presets
from common_lib.modules.game_engine.mechanics.hunting.config_schema import HuntingConfig
from common_lib.modules.game_engine.mechanics.hunting.presets import list_hunting_presets
from common_lib.modules.game_engine.mechanics.crowd.config_schema import CrowdConfig
from common_lib.modules.game_engine.mechanics.crowd.presets import list_crowd_presets
from common_lib.modules.game_engine.mechanics.equipment.config_schema import EquipmentConfig
from common_lib.modules.game_engine.mechanics.equipment.presets import list_equipment_presets
from common_lib.modules.game_engine.mechanics.loot.config_schema import LootConfig
from common_lib.modules.game_engine.mechanics.loot.presets import list_loot_presets
from common_lib.modules.game_engine.mechanics.ai_agents.config_schema import AiAgentsConfig
from common_lib.modules.game_engine.mechanics.ai_agents.presets import list_ai_agents_presets
from common_lib.modules.game_engine.mechanics.sensors.config_schema import SensorsConfig
from common_lib.modules.game_engine.mechanics.sensors.presets import list_sensors_presets
from common_lib.modules.game_engine.mechanics.logistics.config_schema import LogisticsConfig
from common_lib.modules.game_engine.mechanics.logistics.presets import list_logistics_presets
from common_lib.modules.game_engine.mechanics.rpg.config_schema import RpgConfig
from common_lib.modules.game_engine.mechanics.rpg.presets import list_rpg_presets
from common_lib.modules.game_engine.mechanics.builds.config_schema import BuildsConfig
from common_lib.modules.game_engine.mechanics.builds.presets import list_builds_presets
from common_lib.modules.game_engine.mechanics.traversal.config_schema import TraversalConfig
from common_lib.modules.game_engine.mechanics.traversal.presets import list_traversal_presets
from common_lib.modules.game_engine.mechanics.minigames.config_schema import MinigamesConfig
from common_lib.modules.game_engine.mechanics.minigames.presets import list_minigames_presets
from common_lib.modules.game_engine.mechanics.animation.config_schema import AnimationConfig
from common_lib.modules.game_engine.mechanics.animation.presets import list_animation_presets
from common_lib.modules.game_engine.mechanics.assets.config_schema import AssetsConfig
from common_lib.modules.game_engine.mechanics.assets.presets import list_assets_presets
from common_lib.modules.game_engine.mechanics.camera.config_schema import CameraConfig
from common_lib.modules.game_engine.mechanics.camera.presets import list_camera_presets
from common_lib.modules.game_engine.mechanics.capability.config_schema import CapabilityConfig
from common_lib.modules.game_engine.mechanics.capability.presets import list_capability_presets
from common_lib.modules.game_engine.mechanics.character.config_schema import CharacterConfig
from common_lib.modules.game_engine.mechanics.character.presets import list_character_presets
from common_lib.modules.game_engine.mechanics.chronic.config_schema import ChronicConfig
from common_lib.modules.game_engine.mechanics.chronic.presets import list_chronic_presets
from common_lib.modules.game_engine.mechanics.collaboration.config_schema import CollaborationConfig
from common_lib.modules.game_engine.mechanics.collaboration.presets import list_collaboration_presets
from common_lib.modules.game_engine.mechanics.cosmetics.config_schema import CosmeticsConfig
from common_lib.modules.game_engine.mechanics.cosmetics.presets import list_cosmetics_presets
from common_lib.modules.game_engine.mechanics.creatures.config_schema import CreaturesConfig
from common_lib.modules.game_engine.mechanics.creatures.presets import list_creatures_presets
from common_lib.modules.game_engine.mechanics.debug_tooling.config_schema import DebugToolingConfig
from common_lib.modules.game_engine.mechanics.debug_tooling.presets import list_debug_tooling_presets
from common_lib.modules.game_engine.mechanics.disease.config_schema import DiseaseConfig
from common_lib.modules.game_engine.mechanics.disease.presets import list_disease_presets
from common_lib.modules.game_engine.mechanics.dishonored.config_schema import DishonoredConfig
from common_lib.modules.game_engine.mechanics.dishonored.presets import list_dishonored_presets
from common_lib.modules.game_engine.mechanics.ecs.config_schema import EcsConfig
from common_lib.modules.game_engine.mechanics.ecs.presets import list_ecs_presets
from common_lib.modules.game_engine.mechanics.editor.config_schema import EditorConfig
from common_lib.modules.game_engine.mechanics.editor.presets import list_editor_presets
from common_lib.modules.game_engine.mechanics.epidemic.config_schema import EpidemicConfig
from common_lib.modules.game_engine.mechanics.epidemic.presets import list_epidemic_presets
from common_lib.modules.game_engine.mechanics.equipment_slots.config_schema import EquipmentSlotsConfig
from common_lib.modules.game_engine.mechanics.equipment_slots.presets import list_equipment_slots_presets
from common_lib.modules.game_engine.mechanics.events.config_schema import EventsConfig
from common_lib.modules.game_engine.mechanics.events.presets import list_events_presets
from common_lib.modules.game_engine.mechanics.exposure.config_schema import ExposureConfig
from common_lib.modules.game_engine.mechanics.exposure.presets import list_exposure_presets
from common_lib.modules.game_engine.mechanics.field_fabrication.config_schema import FieldFabricationConfig
from common_lib.modules.game_engine.mechanics.field_fabrication.presets import list_field_fabrication_presets
from common_lib.modules.game_engine.mechanics.food_composition.config_schema import FoodCompositionConfig
from common_lib.modules.game_engine.mechanics.food_composition.presets import list_food_composition_presets
from common_lib.modules.game_engine.mechanics.food_web.config_schema import FoodWebConfig
from common_lib.modules.game_engine.mechanics.food_web.presets import list_food_web_presets
from common_lib.modules.game_engine.mechanics.habitats.config_schema import HabitatsConfig
from common_lib.modules.game_engine.mechanics.habitats.presets import list_habitats_presets
from common_lib.modules.game_engine.mechanics.hazard_dose.config_schema import HazardDoseConfig
from common_lib.modules.game_engine.mechanics.hazard_dose.presets import list_hazard_dose_presets
from common_lib.modules.game_engine.mechanics.immunity.config_schema import ImmunityConfig
from common_lib.modules.game_engine.mechanics.immunity.presets import list_immunity_presets
from common_lib.modules.game_engine.mechanics.live_ops.config_schema import LiveOpsConfig
from common_lib.modules.game_engine.mechanics.live_ops.presets import list_live_ops_presets
from common_lib.modules.game_engine.mechanics.localization.config_schema import LocalizationConfig
from common_lib.modules.game_engine.mechanics.localization.presets import list_localization_presets
from common_lib.modules.game_engine.mechanics.mods.config_schema import ModsConfig
from common_lib.modules.game_engine.mechanics.mods.presets import list_mods_presets
from common_lib.modules.game_engine.mechanics.morale.config_schema import MoraleConfig
from common_lib.modules.game_engine.mechanics.morale.presets import list_morale_presets
from common_lib.modules.game_engine.mechanics.multiplayer.config_schema import MultiplayerConfig
from common_lib.modules.game_engine.mechanics.multiplayer.presets import list_multiplayer_presets
from common_lib.modules.game_engine.mechanics.npc_identity.config_schema import NpcIdentityConfig
from common_lib.modules.game_engine.mechanics.npc_identity.presets import list_npc_identity_presets
from common_lib.modules.game_engine.mechanics.perf_budgets.config_schema import PerfBudgetsConfig
from common_lib.modules.game_engine.mechanics.perf_budgets.presets import list_perf_budgets_presets
from common_lib.modules.game_engine.mechanics.physics.config_schema import PhysicsConfig
from common_lib.modules.game_engine.mechanics.physics.presets import list_physics_presets
from common_lib.modules.game_engine.mechanics.repro.config_schema import ReproConfig
from common_lib.modules.game_engine.mechanics.repro.presets import list_repro_presets
from common_lib.modules.game_engine.mechanics.save.config_schema import SaveConfig
from common_lib.modules.game_engine.mechanics.save.presets import list_save_presets
from common_lib.modules.game_engine.mechanics.scene.config_schema import SceneConfig
from common_lib.modules.game_engine.mechanics.scene.presets import list_scene_presets
from common_lib.modules.game_engine.mechanics.ui.config_schema import UiConfig
from common_lib.modules.game_engine.mechanics.ui.presets import list_ui_presets
from common_lib.modules.game_engine.mechanics.vfx.config_schema import VfxConfig
from common_lib.modules.game_engine.mechanics.vfx.presets import list_vfx_presets
from common_lib.modules.game_engine.mechanics.water_quality.config_schema import WaterQualityConfig
from common_lib.modules.game_engine.mechanics.water_quality.presets import list_water_quality_presets
from common_lib.modules.game_engine.mechanics.world_dynamics.config_schema import WorldDynamicsConfig
from common_lib.modules.game_engine.mechanics.world_dynamics.presets import list_world_dynamics_presets
from common_lib.modules.game_engine.mechanics.survival.engine import SurvivalEngine
from common_lib.modules.game_engine.mechanics.medical.engine import MedicalEngine
from common_lib.modules.game_engine.mechanics.combat.engine import CombatEngine
from common_lib.modules.game_engine.mechanics.stealth.engine import StealthEngine
from common_lib.modules.game_engine.mechanics.detective.engine import DetectiveEngine
from common_lib.modules.game_engine.mechanics.law.engine import LawEngine
from common_lib.modules.game_engine.mechanics.economy.engine import EconomyEngine
from common_lib.modules.game_engine.mechanics.factions.engine import FactionsEngine
from common_lib.modules.game_engine.mechanics.quests.engine import QuestsEngine
from common_lib.modules.game_engine.mechanics.crafting.engine import CraftingEngine
from common_lib.modules.game_engine.mechanics.inventory.engine import InventoryEngine
from common_lib.modules.game_engine.mechanics.magic.engine import MagicEngine
from common_lib.modules.game_engine.mechanics.mining.engine import MiningEngine
from common_lib.modules.game_engine.mechanics.settlement.engine import SettlementEngine
from common_lib.modules.game_engine.mechanics.farming.engine import FarmingEngine
from common_lib.modules.game_engine.mechanics.vehicles.engine import VehiclesEngine
from common_lib.modules.game_engine.mechanics.sailing.engine import SailingEngine
from common_lib.modules.game_engine.mechanics.time.engine import TimeEngine
from common_lib.modules.game_engine.mechanics.environment.engine import EnvironmentEngine
from common_lib.modules.game_engine.mechanics.social.engine import SocialEngine
from common_lib.modules.game_engine.mechanics.nemesis.engine import NemesisEngine
from common_lib.modules.game_engine.mechanics.llm_dialogue.engine import LlmDialogueEngine
from common_lib.modules.game_engine.mechanics.destruction.engine import DestructionEngine
from common_lib.modules.game_engine.mechanics.security.engine import SecurityEngine
from common_lib.modules.game_engine.mechanics.psych.engine import PsychEngine
from common_lib.modules.game_engine.mechanics.infection.engine import InfectionEngine
from common_lib.modules.game_engine.mechanics.hunting.engine import HuntingEngine
from common_lib.modules.game_engine.mechanics.crowd.engine import CrowdEngine
from common_lib.modules.game_engine.mechanics.equipment.engine import EquipmentEngine
from common_lib.modules.game_engine.mechanics.loot.engine import LootEngine
from common_lib.modules.game_engine.mechanics.ai_agents.engine import AiAgentsEngine
from common_lib.modules.game_engine.mechanics.rpg.engine import RpgEngine
from common_lib.modules.game_engine.mechanics.builds.engine import BuildsEngine
from common_lib.modules.game_engine.mechanics.traversal.engine import TraversalEngine
from common_lib.modules.game_engine.mechanics.minigames.engine import MinigamesEngine
from common_lib.modules.game_engine.mechanics.animation.engine import AnimationEngine
from common_lib.modules.game_engine.mechanics.assets.engine import AssetsEngine
from common_lib.modules.game_engine.mechanics.camera.engine import CameraEngine
from common_lib.modules.game_engine.mechanics.capability.engine import CapabilityEngine
from common_lib.modules.game_engine.mechanics.character.engine import CharacterEngine
from common_lib.modules.game_engine.mechanics.chronic.engine import ChronicEngine
from common_lib.modules.game_engine.mechanics.collaboration.engine import CollaborationEngine
from common_lib.modules.game_engine.mechanics.cosmetics.engine import CosmeticsEngine
from common_lib.modules.game_engine.mechanics.creatures.engine import CreaturesEngine
from common_lib.modules.game_engine.mechanics.disease.engine import DiseaseEngine
from common_lib.modules.game_engine.mechanics.dishonored.engine import DishonoredEngine
from common_lib.modules.game_engine.mechanics.ecs.engine import EcsEngine
from common_lib.modules.game_engine.mechanics.editor.engine import EditorEngine
from common_lib.modules.game_engine.mechanics.epidemic.engine import EpidemicEngine
from common_lib.modules.game_engine.mechanics.logistics.engine import LogisticsEngine
from common_lib.modules.game_engine.mechanics.sensors.engine import SensorsEngine
from common_lib.modules.game_engine.mechanics.debug_tooling.engine import DebugToolingEngine
from common_lib.modules.game_engine.mechanics.repro.engine import ReproEngine
from common_lib.modules.game_engine.mechanics.cosmos_space.engine import CosmosSpaceEngine
from common_lib.modules.game_engine.mechanics.equipment_slots.engine import EquipmentSlotsEngine
from common_lib.modules.game_engine.mechanics.events.engine import EventsEngine
from common_lib.modules.game_engine.mechanics.exposure.engine import ExposureEngine
from common_lib.modules.game_engine.mechanics.field_fabrication.engine import FieldFabricationEngine
from common_lib.modules.game_engine.mechanics.food_composition.engine import FoodCompositionEngine
from common_lib.modules.game_engine.mechanics.habitats.engine import HabitatsEngine
from common_lib.modules.game_engine.mechanics.hazard_dose.engine import HazardDoseEngine
from common_lib.modules.game_engine.mechanics.host.engine import WorldHostEngine
from common_lib.modules.game_engine.mechanics.immunity.engine import ImmunityEngine
from common_lib.modules.game_engine.mechanics.live_ops.engine import LiveOpsEngine
from common_lib.modules.game_engine.mechanics.localization.engine import LocalizationEngine
from common_lib.modules.game_engine.mechanics.mods.engine import ModsEngine
from common_lib.modules.game_engine.mechanics.morale.engine import MoraleEngine
from common_lib.modules.game_engine.mechanics.multiplayer.engine import MultiplayerEngine
from common_lib.modules.game_engine.mechanics.npc_identity.engine import NpcIdentityEngine
from common_lib.modules.game_engine.mechanics.perf_budgets.engine import PerfBudgetsEngine
from common_lib.modules.game_engine.mechanics.physics.engine import PhysicsEngine
from common_lib.modules.game_engine.mechanics.save.engine import SaveEngine
from common_lib.modules.game_engine.mechanics.scene.engine import SceneEngine
from common_lib.modules.game_engine.mechanics.ui.engine import UiEngine
from common_lib.modules.game_engine.mechanics.vfx.engine import VfxEngine
from common_lib.modules.game_engine.mechanics.water_quality.engine import WaterQualityEngine
from common_lib.modules.game_engine.mechanics.world_dynamics.engine import WorldDynamicsEngine

router = APIRouter(prefix="/game-engine/mechanics/config", tags=["game_engine_mechanics_config"])

_ENGINE_CLASSES: dict[str, type[Any]] = {
    "survival": SurvivalEngine,
    "medical": MedicalEngine,
    "combat": CombatEngine,
    "stealth": StealthEngine,
    "detective": DetectiveEngine,
    "law": LawEngine,
    "economy": EconomyEngine,
    "factions": FactionsEngine,
    "quests": QuestsEngine,
    "crafting": CraftingEngine,
    "inventory": InventoryEngine,
    "magic": MagicEngine,
    "mining": MiningEngine,
    "settlement": SettlementEngine,
    "farming": FarmingEngine,
    "vehicles": VehiclesEngine,
    "sailing": SailingEngine,
    "time": TimeEngine,
    "environment": EnvironmentEngine,
    "social": SocialEngine,
    "nemesis": NemesisEngine,
    "llm_dialogue": LlmDialogueEngine,
    "destruction": DestructionEngine,
    "security": SecurityEngine,
    "psych": PsychEngine,
    "infection": InfectionEngine,
    "hunting": HuntingEngine,
    "crowd": CrowdEngine,
    "equipment": EquipmentEngine,
    "loot": LootEngine,
    "ai_agents": AiAgentsEngine,
    "rpg": RpgEngine,
    "builds": BuildsEngine,
    "traversal": TraversalEngine,
    "minigames": MinigamesEngine,
    "animation": AnimationEngine,
    "assets": AssetsEngine,
    "camera": CameraEngine,
    "capability": CapabilityEngine,
    "character": CharacterEngine,
    "chronic": ChronicEngine,
    "collaboration": CollaborationEngine,
    "cosmetics": CosmeticsEngine,
    "creatures": CreaturesEngine,
    "disease": DiseaseEngine,
    "dishonored": DishonoredEngine,
    "ecs": EcsEngine,
    "editor": EditorEngine,
    "epidemic": EpidemicEngine,
    "logistics": LogisticsEngine,
    "sensors": SensorsEngine,
    "debug_tooling": DebugToolingEngine,
    "repro": ReproEngine,
    "cosmos_space": CosmosSpaceEngine,
    "equipment_slots": EquipmentSlotsEngine,
    "events": EventsEngine,
    "exposure": ExposureEngine,
    "field_fabrication": FieldFabricationEngine,
    "food_composition": FoodCompositionEngine,
    "habitats": HabitatsEngine,
    "hazard_dose": HazardDoseEngine,
    "world_host": WorldHostEngine,
    "immunity": ImmunityEngine,
    "live_ops": LiveOpsEngine,
    "localization": LocalizationEngine,
    "mods": ModsEngine,
    "morale": MoraleEngine,
    "multiplayer": MultiplayerEngine,
    "npc_identity": NpcIdentityEngine,
    "perf_budgets": PerfBudgetsEngine,
    "physics": PhysicsEngine,
    "save": SaveEngine,
    "scene": SceneEngine,
    "ui": UiEngine,
    "vfx": VfxEngine,
    "water_quality": WaterQualityEngine,
    "world_dynamics": WorldDynamicsEngine,
}

_SCHEMA_CLASSES: dict[str, type[BaseModel]] = {
    "world_host": WorldHostConfig,
    "cosmos_space": CosmosSpaceConfig,
    "detective": DetectiveConfig,
    "law": LawConfig,
    "survival": SurvivalConfig,
    "medical": MedicalConfig,
    "combat": CombatConfig,
    "stealth": StealthConfig,
    "economy": EconomyConfig,
    "factions": FactionsConfig,
    "quests": QuestsConfig,
    "crafting": CraftingConfig,
    "inventory": InventoryConfig,
    "magic": MagicConfig,
    "vehicles": VehiclesConfig,
    "sailing": SailingConfig,
    "farming": FarmingConfig,
    "settlement": SettlementConfig,
    "time": TimeConfig,
    "environment": EnvironmentConfig,
    "social": SocialConfig,
    "nemesis": NemesisConfig,
    "llm_dialogue": LlmDialogueConfig,
    "mining": MiningConfig,
    "destruction": DestructionConfig,
    "security": SecurityConfig,
    "psych": PsychConfig,
    "infection": InfectionConfig,
    "hunting": HuntingConfig,
    "crowd": CrowdConfig,
    "equipment": EquipmentConfig,
    "loot": LootConfig,
    "ai_agents": AiAgentsConfig,
    "sensors": SensorsConfig,
    "logistics": LogisticsConfig,
    "rpg": RpgConfig,
    "builds": BuildsConfig,
    "traversal": TraversalConfig,
    "minigames": MinigamesConfig,
    "animation": AnimationConfig,
    "assets": AssetsConfig,
    "camera": CameraConfig,
    "capability": CapabilityConfig,
    "character": CharacterConfig,
    "chronic": ChronicConfig,
    "collaboration": CollaborationConfig,
    "cosmetics": CosmeticsConfig,
    "creatures": CreaturesConfig,
    "debug_tooling": DebugToolingConfig,
    "disease": DiseaseConfig,
    "dishonored": DishonoredConfig,
    "ecs": EcsConfig,
    "editor": EditorConfig,
    "epidemic": EpidemicConfig,
    "equipment_slots": EquipmentSlotsConfig,
    "events": EventsConfig,
    "exposure": ExposureConfig,
    "field_fabrication": FieldFabricationConfig,
    "food_composition": FoodCompositionConfig,
    "food_web": FoodWebConfig,
    "habitats": HabitatsConfig,
    "hazard_dose": HazardDoseConfig,
    "immunity": ImmunityConfig,
    "live_ops": LiveOpsConfig,
    "localization": LocalizationConfig,
    "mods": ModsConfig,
    "morale": MoraleConfig,
    "multiplayer": MultiplayerConfig,
    "npc_identity": NpcIdentityConfig,
    "perf_budgets": PerfBudgetsConfig,
    "physics": PhysicsConfig,
    "repro": ReproConfig,
    "save": SaveConfig,
    "scene": SceneConfig,
    "ui": UiConfig,
    "vfx": VfxConfig,
    "water_quality": WaterQualityConfig,
    "world_dynamics": WorldDynamicsConfig,
}

_BLUEPRINTS: dict[str, dict[str, Any]] = {
    "world_host": {
        "id": "world_host",
        "label": "World Host",
        "category": "World & Systems",
        "backend_module": "host",
        "description": "Unified world tick host across registered subsystems (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": WorldHostConfig().model_dump(),
        "json_schema": WorldHostConfig.model_json_schema(),
    },
    "cosmos_space": {
        "id": "cosmos_space",
        "label": "Cosmos & Space",
        "category": "World & Systems",
        "backend_module": "cosmos_space",
        "description": "Unified star systems, orbits, atmospheres, surfaces, spacecraft, burns, refuel/salvage, habitats & expeditions (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": CosmosSpaceConfig().model_dump(),
        "json_schema": CosmosSpaceConfig.model_json_schema(),
    },
    "detective": {
        "id": "detective",
        "label": "Detective",
        "category": "Gameplay & Narrative",
        "backend_module": "detective",
        "description": "Case generation, crime scenes, clues, forensics, interrogation, suspect AI, alibis, deduction board & evidence chains (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": DetectiveConfig().model_dump(),
        "json_schema": DetectiveConfig.model_json_schema(),
    },
    "law": {
        "id": "law",
        "label": "Law",
        "category": "Combat & Tactical",
        "backend_module": "law",
        "description": "Wanted tiers, heat & decay, crime classification, dispatch units, pursuits, arrest, bounties, court & prison (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": LawConfig().model_dump(),
        "json_schema": LawConfig.model_json_schema(),
    },
    "survival": {
        "id": "survival",
        "label": "Survival",
        "category": "Character & Health",
        "backend_module": "survival",
        "description": "Hydration, nutrition, thermoregulation, stamina, sleep, shelter, foraging, hygiene, morale & adaptation (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": SurvivalConfig().model_dump(),
        "json_schema": SurvivalConfig.model_json_schema(),
    },
    "medical": {
        "id": "medical",
        "label": "Medical",
        "category": "Character & Health",
        "backend_module": "medical",
        "description": "Organ integrity, wounds, bleeding, shock, triage, surgery, pharmacology, transfusion, infection & prosthetics (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": MedicalConfig().model_dump(),
        "json_schema": MedicalConfig.model_json_schema(),
    },
    "combat": {
        "id": "combat",
        "label": "Combat",
        "category": "Combat & Tactical",
        "backend_module": "combat",
        "description": "Melee, ranged, ballistics, hitboxes/armor, stamina/posture, stagger/poise, cover, status effects & AI tactics (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": CombatConfig().model_dump(),
        "json_schema": CombatConfig.model_json_schema(),
    },
    "stealth": {
        "id": "stealth",
        "label": "Stealth",
        "category": "Combat & Tactical",
        "backend_module": "stealth",
        "description": "Visibility/light, acoustics, detection meters, suspicion states, alert propagation, disguise, cover, takedowns & search AI (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": StealthConfig().model_dump(),
        "json_schema": StealthConfig.model_json_schema(),
    },
    "economy": {
        "id": "economy",
        "label": "Economy",
        "category": "Gear & Economy",
        "backend_module": "economy",
        "description": "Currency/inflation, dynamic pricing, markets/auctions, trade routes, crafting margins, taxes, banking & black market (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": EconomyConfig().model_dump(),
        "json_schema": EconomyConfig.model_json_schema(),
    },
    "factions": {
        "id": "factions",
        "label": "Factions",
        "category": "Combat & Tactical",
        "backend_module": "factions",
        "description": "Reputation, territory control, diplomacy/treaties, war/peace, economy, garrisons, espionage, leadership & ideology (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": FactionsConfig().model_dump(),
        "json_schema": FactionsConfig.model_json_schema(),
    },
    "quests": {
        "id": "quests",
        "label": "Quests",
        "category": "Activities & Builds",
        "backend_module": "quests",
        "description": "Lifecycle, objectives, rewards, branching, pacing, difficulty, dialogue & journal (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": QuestsConfig().model_dump(),
        "json_schema": QuestsConfig.model_json_schema(),
    },
    "crafting": {
        "id": "crafting",
        "label": "Crafting",
        "category": "Gear & Economy",
        "backend_module": "crafting",
        "description": "Recipes, ingredients, stations, duration, quality, failures, salvage, blueprints & automation (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": CraftingConfig().model_dump(),
        "json_schema": CraftingConfig.model_json_schema(),
    },
    "inventory": {
        "id": "inventory",
        "label": "Inventory",
        "category": "Character & Health",
        "backend_module": "inventory",
        "description": "Capacity, stacking, equipment, containers, loot, crafting, degradation & organization (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": InventoryConfig().model_dump(),
        "json_schema": InventoryConfig.model_json_schema(),
    },
    "magic": {
        "id": "magic",
        "label": "Magic",
        "category": "Combat & Tactical",
        "backend_module": "magic",
        "description": "Mana, schools, spellcasting, targeting, scaling, rituals, summoning, enchanting & corruption (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": MagicConfig().model_dump(),
        "json_schema": MagicConfig.model_json_schema(),
    },
    "vehicles": {
        "id": "vehicles",
        "label": "Vehicles",
        "category": "Combat & Tactical",
        "backend_module": "vehicles",
        "description": "Chassis, powertrain, handling, suspension, fuel, damage, combat, hijack & pursuit (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": VehiclesConfig().model_dump(),
        "json_schema": VehiclesConfig.model_json_schema(),
    },
    "sailing": {
        "id": "sailing",
        "label": "Sailing",
        "category": "World & Systems",
        "backend_module": "sailing",
        "description": "Vessel, sails, wind, waves, navigation, crew, cargo, naval combat & weather (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": SailingConfig().model_dump(),
        "json_schema": SailingConfig.model_json_schema(),
    },
    "farming": {
        "id": "farming",
        "label": "Farming",
        "category": "World & Systems",
        "backend_module": "farming",
        "description": "Soil, crops, irrigation, weather, fertilizer, pests, livestock, equipment & economy (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": FarmingConfig().model_dump(),
        "json_schema": FarmingConfig.model_json_schema(),
    },
    "settlement": {
        "id": "settlement",
        "label": "Settlement",
        "category": "World & Systems",
        "backend_module": "settlement",
        "description": "Colony, layout, construction, power, utilities, workforce, production, logistics & maintenance (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": SettlementConfig().model_dump(),
        "json_schema": SettlementConfig.model_json_schema(),
    },
    "time": {
        "id": "time",
        "label": "Time System",
        "category": "World & Systems",
        "backend_module": "time",
        "description": "Clock, calendar, ephemeris, seasons, schedules, weather coupling, dilation & sync (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": TimeConfig().model_dump(),
        "json_schema": TimeConfig.model_json_schema(),
    },
    "environment": {
        "id": "environment",
        "label": "Environment",
        "category": "World & Systems",
        "backend_module": "environment",
        "description": "Cover, props, traps, hazards, propagation, materials, weather, destruction & lighting (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": EnvironmentConfig().model_dump(),
        "json_schema": EnvironmentConfig.model_json_schema(),
    },
    "social": {
        "id": "social",
        "label": "Social",
        "category": "Activities & Builds",
        "backend_module": "social",
        "description": "Relationships, dialogue, factions, reputation, companions, rumors, persuasion & events (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": SocialConfig().model_dump(),
        "json_schema": SocialConfig.model_json_schema(),
    },
    "nemesis": {
        "id": "nemesis",
        "label": "Nemesis",
        "category": "Activities & Builds",
        "backend_module": "nemesis",
        "description": "Generation, traits, memory, wounds, hierarchy, branding, simulation, dossier & encounters (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": NemesisConfig().model_dump(),
        "json_schema": NemesisConfig.model_json_schema(),
    },
    "llm_dialogue": {
        "id": "llm_dialogue",
        "label": "LLM Dialogue",
        "category": "Activities & Builds",
        "backend_module": "llm_dialogue",
        "description": "Persona, generation, memory, tone, emotion, knowledge, safety, voice & quests (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": LlmDialogueConfig().model_dump(),
        "json_schema": LlmDialogueConfig.model_json_schema(),
    },
    "mining": {
        "id": "mining",
        "label": "Mining",
        "category": "World & Systems",
        "backend_module": "mining",
        "description": "Deposits, extraction, tools, safety, processing, logistics, prospecting & automation (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": MiningConfig().model_dump(),
        "json_schema": MiningConfig.model_json_schema(),
    },
    "destruction": {
        "id": "destruction",
        "label": "Destruction / Nav Repair",
        "category": "World & Systems",
        "backend_module": "destruction",
        "description": "Structural, fracture, debris, explosives, navgrid, repair, building graph & fire (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": DestructionConfig().model_dump(),
        "json_schema": DestructionConfig.model_json_schema(),
    },
    "security": {
        "id": "security",
        "label": "Security",
        "category": "Combat & Tactical",
        "backend_module": "security",
        "description": "Locks, lockpick, hacking, cameras, alarms, sensors, guards, access & countermeasures (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": SecurityConfig().model_dump(),
        "json_schema": SecurityConfig.model_json_schema(),
    },
    "psych": {
        "id": "psych",
        "label": "Psych",
        "category": "Character & Health",
        "backend_module": "psych",
        "description": "Stress, fear, trauma, panic, recovery, desensitization, cognition & physiology (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": PsychConfig().model_dump(),
        "json_schema": PsychConfig.model_json_schema(),
    },
    "infection": {
        "id": "infection",
        "label": "Infection",
        "category": "Character & Health",
        "backend_module": "infection",
        "description": "Transmission, progression, horde, spawning, mutation, stimuli, gore & epidemic (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": InfectionConfig().model_dump(),
        "json_schema": InfectionConfig.model_json_schema(),
    },
    "hunting": {
        "id": "hunting",
        "label": "Hunting",
        "category": "Combat & Tactical",
        "backend_module": "hunting",
        "description": "Prey perception, tracking, scent/blood trails, stalking, trophies & harvest (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": HuntingConfig().model_dump(),
        "json_schema": HuntingConfig.model_json_schema(),
    },
    "crowd": {
        "id": "crowd",
        "label": "Crowd",
        "category": "Combat & Tactical",
        "backend_module": "crowd",
        "description": "Density, steering, avoidance, pathfinding, formations, panic, social & LOD (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": CrowdConfig().model_dump(),
        "json_schema": CrowdConfig.model_json_schema(),
    },
    "equipment": {
        "id": "equipment",
        "label": "Equipment",
        "category": "Gear & Economy",
        "backend_module": "equipment",
        "description": "Slots, durability, rarity, crafting, scrap, legendary, sets & weights (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": EquipmentConfig().model_dump(),
        "json_schema": EquipmentConfig.model_json_schema(),
    },
    "loot": {
        "id": "loot",
        "label": "Loot",
        "category": "Gear & Economy",
        "backend_module": "loot",
        "description": "Drop tables, rarity tiers, affixes, pity, pricing, currency, chests & smart loot (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": LootConfig().model_dump(),
        "json_schema": LootConfig.model_json_schema(),
    },
    "ai_agents": {
        "id": "ai_agents",
        "label": "AI Agents",
        "category": "Gear & Economy",
        "backend_module": "ai_agents",
        "description": "Agent core, memory, planning, tools, multi-agent, safety, autonomy & NPC behavior (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": AiAgentsConfig().model_dump(),
        "json_schema": AiAgentsConfig.model_json_schema(),
    },
    "sensors": {
        "id": "sensors",
        "label": "Sensors",
        "category": "Combat & Tactical",
        "backend_module": "sensors",
        "description": "Vision, hearing, smell, thermal, radar, sonar, seismic, EM & sensor fusion (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": SensorsConfig().model_dump(),
        "json_schema": SensorsConfig.model_json_schema(),
    },
    "logistics": {
        "id": "logistics",
        "label": "Logistics",
        "category": "World & Systems",
        "backend_module": "logistics",
        "description": "Network, warehousing, fleet, routing, scheduling, throughput, cargo & risks (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": LogisticsConfig().model_dump(),
        "json_schema": LogisticsConfig.model_json_schema(),
    },
    "rpg": {
        "id": "rpg",
        "label": "RPG / Condition",
        "category": "Character & Health",
        "backend_module": "rpg",
        "description": "Attributes, progression, skills, classes, conditions, buffs/debuffs, checks & party (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": RpgConfig().model_dump(),
        "json_schema": RpgConfig.model_json_schema(),
    },
    "builds": {
        "id": "builds",
        "label": "Builds",
        "category": "Activities & Builds",
        "backend_module": "builds",
        "description": "Attributes, archetypes, skills, talents, synergies, loadouts, progression & respec (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": BuildsConfig().model_dump(),
        "json_schema": BuildsConfig.model_json_schema(),
    },
    "traversal": {
        "id": "traversal",
        "label": "Traversal / Mobility",
        "category": "Combat & Tactical",
        "backend_module": "traversal",
        "description": "Locomotion, jumping, climbing, gliding, stamina, physics, FSM & fast travel (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": TraversalConfig().model_dump(),
        "json_schema": TraversalConfig.model_json_schema(),
    },
    "minigames": {
        "id": "minigames",
        "label": "Minigames / Table Games",
        "category": "Activities & Builds",
        "backend_module": "minigames",
        "description": "Framework, chess, backgammon, token race, liar's dice, escrow, tournament & AI (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": MinigamesConfig().model_dump(),
        "json_schema": MinigamesConfig.model_json_schema(),
    },
    "animation": {
        "id": "animation",
        "label": "Animation",
        "category": "Core Engine & Backend",
        "backend_module": "animation",
        "description": "Graph, motion matching, IK, retarget, secondary, style, gaits, emotes, gaze & lip sync (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": AnimationConfig().model_dump(),
        "json_schema": AnimationConfig.model_json_schema(),
    },
    "assets": {
        "id": "assets",
        "label": "Assets",
        "category": "Core Engine & Backend",
        "backend_module": "assets",
        "description": "Catalog, mesh, textures, materials, audio/anim assets, streaming, caching & validation (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": AssetsConfig().model_dump(),
        "json_schema": AssetsConfig.model_json_schema(),
    },
    "camera": {
        "id": "camera",
        "label": "Camera",
        "category": "Core Engine & Backend",
        "backend_module": "camera",
        "description": "Rig, optics, smoothing, collision, orbit, cinematics, shake, DOF & framing (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": CameraConfig().model_dump(),
        "json_schema": CameraConfig.model_json_schema(),
    },
    "capability": {
        "id": "capability",
        "label": "Capability",
        "category": "Core Engine & Backend",
        "backend_module": "capability",
        "description": "Attributes, grip, climbing, swimming, sprinting, encumbrance, mobility & rehab (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": CapabilityConfig().model_dump(),
        "json_schema": CapabilityConfig.model_json_schema(),
    },
    "character": {
        "id": "character",
        "label": "Character",
        "category": "Core Engine & Backend",
        "backend_module": "character",
        "description": "Body, appearance, apparel, expression, voice, personality, attributes & rig (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": CharacterConfig().model_dump(),
        "json_schema": CharacterConfig.model_json_schema(),
    },
    "chronic": {
        "id": "chronic",
        "label": "Chronic",
        "category": "Core Engine & Backend",
        "backend_module": "chronic",
        "description": "Timeline, eras, dynasties, legends, calendar, omens, historiography & archives (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": ChronicConfig().model_dump(),
        "json_schema": ChronicConfig.model_json_schema(),
    },
    "collaboration": {
        "id": "collaboration",
        "label": "Collaboration",
        "category": "Core Engine & Backend",
        "backend_module": "collaboration",
        "description": "Rooms, presence, roles, locks, oplog, snapshots, conflict, sync & moderation (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": CollaborationConfig().model_dump(),
        "json_schema": CollaborationConfig.model_json_schema(),
    },
    "cosmetics": {
        "id": "cosmetics",
        "label": "Cosmetics",
        "category": "Core Engine & Backend",
        "backend_module": "cosmetics",
        "description": "Catalogue, skins, decorations, packs, collections, UGC, delta & rendering (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": CosmeticsConfig().model_dump(),
        "json_schema": CosmeticsConfig.model_json_schema(),
    },
    "creatures": {
        "id": "creatures",
        "label": "Creatures",
        "category": "Core Engine & Backend",
        "backend_module": "creatures",
        "description": "Anatomy, dismemberment, taming, NPC life, swarm, lifecycle & population (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": CreaturesConfig().model_dump(),
        "json_schema": CreaturesConfig.model_json_schema(),
    },
    "debug_tooling": {
        "id": "debug_tooling",
        "label": "Debug Tooling",
        "category": "Core Engine & Backend",
        "backend_module": "debug_tooling",
        "description": "Overlay, gizmos, logging, console, profiler, replay, inspector & crash (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": DebugToolingConfig().model_dump(),
        "json_schema": DebugToolingConfig.model_json_schema(),
    },
    "disease": {
        "id": "disease",
        "label": "Disease",
        "category": "Core Engine & Backend",
        "backend_module": "disease",
        "description": "Transmission, pathology, immunity, symptoms, diagnostics, treatments & vectors (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": DiseaseConfig().model_dump(),
        "json_schema": DiseaseConfig.model_json_schema(),
    },
    "dishonored": {
        "id": "dishonored",
        "label": "Dishonored",
        "category": "Core Engine & Backend",
        "backend_module": "dishonored",
        "description": "Chaos, powers, stealth, combat, gear, bonecharms, AI, world & mission (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": DishonoredConfig().model_dump(),
        "json_schema": DishonoredConfig.model_json_schema(),
    },
    "ecs": {
        "id": "ecs",
        "label": "ECS",
        "category": "Core Engine & Backend",
        "backend_module": "ecs",
        "description": "Entities, components, archetypes, queries, systems, events & concurrency (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": EcsConfig().model_dump(),
        "json_schema": EcsConfig.model_json_schema(),
    },
    "editor": {
        "id": "editor",
        "label": "Editor",
        "category": "Core Engine & Backend",
        "backend_module": "editor",
        "description": "Viewport, gizmos, hierarchy, inspector, snapping, selection & terrain brush (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": EditorConfig().model_dump(),
        "json_schema": EditorConfig.model_json_schema(),
    },
    "epidemic": {
        "id": "epidemic",
        "label": "Epidemic",
        "category": "Core Engine & Backend",
        "backend_module": "epidemic",
        "description": "Pathogen, transmission, population, compartments, symptoms, healthcare & vaccines (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": EpidemicConfig().model_dump(),
        "json_schema": EpidemicConfig.model_json_schema(),
    },
    "equipment_slots": {
        "id": "equipment_slots",
        "label": "Equipment Slots",
        "category": "Core Engine & Backend",
        "backend_module": "equipment_slots",
        "description": "Layout, weapons, armor, accessories, compatibility, encumbrance & swapping (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": EquipmentSlotsConfig().model_dump(),
        "json_schema": EquipmentSlotsConfig.model_json_schema(),
    },
    "events": {
        "id": "events",
        "label": "Events",
        "category": "Core Engine & Backend",
        "backend_module": "events",
        "description": "Triggers, scheduling, conditions, dispatch, chaining, world impact & rewards (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": EventsConfig().model_dump(),
        "json_schema": EventsConfig.model_json_schema(),
    },
    "exposure": {
        "id": "exposure",
        "label": "Exposure",
        "category": "Core Engine & Backend",
        "backend_module": "exposure",
        "description": "Suit, thermal, particulate, hazmat, radiation, barometric & decontamination (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": ExposureConfig().model_dump(),
        "json_schema": ExposureConfig.model_json_schema(),
    },
    "field_fabrication": {
        "id": "field_fabrication",
        "label": "Field Fabrication",
        "category": "Core Engine & Backend",
        "backend_module": "field_fabrication",
        "description": "Workbench, materials, recipes, power, assembly, quality & salvage (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": FieldFabricationConfig().model_dump(),
        "json_schema": FieldFabricationConfig.model_json_schema(),
    },
    "food_composition": {
        "id": "food_composition",
        "label": "Food Composition",
        "category": "Core Engine & Backend",
        "backend_module": "food_composition",
        "description": "Macronutrients, vitamins, minerals, allergens, processing, spoilage & sensory (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": FoodCompositionConfig().model_dump(),
        "json_schema": FoodCompositionConfig.model_json_schema(),
    },
    "food_web": {
        "id": "food_web",
        "label": "Food Web",
        "category": "Core Engine & Backend",
        "backend_module": "food_web",
        "description": "Producers, consumers, predators, decomposers, trophic, habitat & climate (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": FoodWebConfig().model_dump(),
        "json_schema": FoodWebConfig.model_json_schema(),
    },
    "habitats": {
        "id": "habitats",
        "label": "Habitats",
        "category": "Core Engine & Backend",
        "backend_module": "habitats",
        "description": "Site, structure, life support, power, ecology, occupants & expansion (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": HabitatsConfig().model_dump(),
        "json_schema": HabitatsConfig.model_json_schema(),
    },
    "hazard_dose": {
        "id": "hazard_dose",
        "label": "Hazard Dose",
        "category": "Core Engine & Backend",
        "backend_module": "hazard_dose",
        "description": "Sources, dosimetry, thresholds, decay, protection, symptoms & decon (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": HazardDoseConfig().model_dump(),
        "json_schema": HazardDoseConfig.model_json_schema(),
    },
    "immunity": {
        "id": "immunity",
        "label": "Immunity",
        "category": "Core Engine & Backend",
        "backend_module": "immunity",
        "description": "Innate, acquired, antibodies, vaccination, medication & herd dynamics (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": ImmunityConfig().model_dump(),
        "json_schema": ImmunityConfig.model_json_schema(),
    },
    "live_ops": {
        "id": "live_ops",
        "label": "Live Ops",
        "category": "Core Engine & Backend",
        "backend_module": "live_ops",
        "description": "Events, seasons, remote config, telemetry, economy tuning, offers & hotfix (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": LiveOpsConfig().model_dump(),
        "json_schema": LiveOpsConfig.model_json_schema(),
    },
    "localization": {
        "id": "localization",
        "label": "Localization",
        "category": "Core Engine & Backend",
        "backend_module": "localization",
        "description": "Locales, catalogs, formatting, pluralization, bidi, fonts & subtitles (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": LocalizationConfig().model_dump(),
        "json_schema": LocalizationConfig.model_json_schema(),
    },
    "mods": {
        "id": "mods",
        "label": "Mods",
        "category": "Core Engine & Backend",
        "backend_module": "mods",
        "description": "Manifest, resolver, load order, sandbox, quotas, profiles & hooks (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": ModsConfig().model_dump(),
        "json_schema": ModsConfig.model_json_schema(),
    },
    "morale": {
        "id": "morale",
        "label": "Morale",
        "category": "Core Engine & Backend",
        "backend_module": "morale",
        "description": "Core, psychology, leadership, combat, needs, social, propagation & recovery (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": MoraleConfig().model_dump(),
        "json_schema": MoraleConfig.model_json_schema(),
    },
    "multiplayer": {
        "id": "multiplayer",
        "label": "Multiplayer",
        "category": "Core Engine & Backend",
        "backend_module": "multiplayer",
        "description": "Topology, replication, authority, transport, matchmaking, ratings & lobbies (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": MultiplayerConfig().model_dump(),
        "json_schema": MultiplayerConfig.model_json_schema(),
    },
    "npc_identity": {
        "id": "npc_identity",
        "label": "NPC Identity",
        "category": "Core Engine & Backend",
        "backend_module": "npc_identity",
        "description": "Core, appearance, personality, biography, social, occupation & memory (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": NpcIdentityConfig().model_dump(),
        "json_schema": NpcIdentityConfig.model_json_schema(),
    },
    "perf_budgets": {
        "id": "perf_budgets",
        "label": "Perf Budgets",
        "category": "Core Engine & Backend",
        "backend_module": "perf_budgets",
        "description": "Frame, GPU, CPU, memory, streaming, network, effects, audio & alerts (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": PerfBudgetsConfig().model_dump(),
        "json_schema": PerfBudgetsConfig.model_json_schema(),
    },
    "physics": {
        "id": "physics",
        "label": "Physics",
        "category": "Core Engine & Backend",
        "backend_module": "physics",
        "description": "Solver, gravity, collisions, rigid bodies, constraints, materials & fluids (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": PhysicsConfig().model_dump(),
        "json_schema": PhysicsConfig.model_json_schema(),
    },
    "repro": {
        "id": "repro",
        "label": "Repro",
        "category": "Core Engine & Backend",
        "backend_module": "repro",
        "description": "Seeds, determinism, capture, execution, comparison, serialization & reporting (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": ReproConfig().model_dump(),
        "json_schema": ReproConfig.model_json_schema(),
    },
    "save": {
        "id": "save",
        "label": "Save",
        "category": "Core Engine & Backend",
        "backend_module": "save",
        "description": "Slots, autosave, serialization, storage, cloud, encryption & migration (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": SaveConfig().model_dump(),
        "json_schema": SaveConfig.model_json_schema(),
    },
    "scene": {
        "id": "scene",
        "label": "Scene",
        "category": "Core Engine & Backend",
        "backend_module": "scene",
        "description": "Graph, hierarchy, transforms, streaming, lighting, volumes & instancing (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": SceneConfig().model_dump(),
        "json_schema": SceneConfig.model_json_schema(),
    },
    "ui": {
        "id": "ui",
        "label": "UI",
        "category": "Core Engine & Backend",
        "backend_module": "ui",
        "description": "Theme, HUD, screens, layout, typography, animation, accessibility & cutscenes (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": UiConfig().model_dump(),
        "json_schema": UiConfig.model_json_schema(),
    },
    "vfx": {
        "id": "vfx",
        "label": "VFX",
        "category": "Core Engine & Backend",
        "backend_module": "vfx",
        "description": "Emitters, particles, explosions, fire, water, barrel chains & trauma (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": VfxConfig().model_dump(),
        "json_schema": VfxConfig.model_json_schema(),
    },
    "water_quality": {
        "id": "water_quality",
        "label": "Water Quality",
        "category": "Core Engine & Backend",
        "backend_module": "water_quality",
        "description": "Sources, chemistry, pathogens, contamination, filtration & disinfection (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": WaterQualityConfig().model_dump(),
        "json_schema": WaterQualityConfig.model_json_schema(),
    },
    "world_dynamics": {
        "id": "world_dynamics",
        "label": "World Dynamics",
        "category": "World & Systems",
        "backend_module": "world_dynamics",
        "description": "Tectonics, hydrology, climate, biomes, hazards, resources, seasons & erosion (10 groups × 15 knobs = 150 controls).",
        "schema_version": 1,
        "default_config_json": WorldDynamicsConfig().model_dump(),
        "json_schema": WorldDynamicsConfig.model_json_schema(),
    },
}

_INSTANCES: dict[str, dict[str, Any]] = {
    rec["id"]: rec
    for rec in [
        *list_all_presets(),
        *list_cosmos_space_presets(),
        *list_detective_presets(),
        *list_law_presets(),
        *list_survival_presets(),
        *list_medical_presets(),
        *list_combat_presets(),
        *list_stealth_presets(),
        *list_economy_presets(),
        *list_factions_presets(),
        *list_quests_presets(),
        *list_crafting_presets(),
        *list_inventory_presets(),
        *list_magic_presets(),
        *list_vehicles_presets(),
        *list_sailing_presets(),
        *list_farming_presets(),
        *list_settlement_presets(),
        *list_time_presets(),
        *list_environment_presets(),
        *list_social_presets(),
        *list_nemesis_presets(),
        *list_llm_dialogue_presets(),
        *list_mining_presets(),
        *list_destruction_presets(),
        *list_security_presets(),
        *list_psych_presets(),
        *list_infection_presets(),
        *list_hunting_presets(),
        *list_crowd_presets(),
        *list_equipment_presets(),
        *list_loot_presets(),
        *list_ai_agents_presets(),
        *list_sensors_presets(),
        *list_logistics_presets(),
        *list_rpg_presets(),
        *list_builds_presets(),
        *list_traversal_presets(),
        *list_minigames_presets(),
        *list_animation_presets(),
        *list_assets_presets(),
        *list_camera_presets(),
        *list_capability_presets(),
        *list_character_presets(),
        *list_chronic_presets(),
        *list_collaboration_presets(),
        *list_cosmetics_presets(),
        *list_creatures_presets(),
        *list_debug_tooling_presets(),
        *list_disease_presets(),
        *list_dishonored_presets(),
        *list_ecs_presets(),
        *list_editor_presets(),
        *list_epidemic_presets(),
        *list_equipment_slots_presets(),
        *list_events_presets(),
        *list_exposure_presets(),
        *list_field_fabrication_presets(),
        *list_food_composition_presets(),
        *list_food_web_presets(),
        *list_habitats_presets(),
        *list_hazard_dose_presets(),
        *list_immunity_presets(),
        *list_live_ops_presets(),
        *list_localization_presets(),
        *list_mods_presets(),
        *list_morale_presets(),
        *list_multiplayer_presets(),
        *list_npc_identity_presets(),
        *list_perf_budgets_presets(),
        *list_physics_presets(),
        *list_repro_presets(),
        *list_save_presets(),
        *list_scene_presets(),
        *list_ui_presets(),
        *list_vfx_presets(),
        *list_water_quality_presets(),
        *list_world_dynamics_presets(),
    ]
}


class InstanceCreatePayload(BaseModel):
    blueprint_id: str = "world_host"
    name: str = Field(min_length=1, max_length=256)
    description: str = ""
    playstyle_tag: str = "custom"
    config_json: dict[str, Any] = Field(default_factory=dict)


class InstanceUpdatePayload(BaseModel):
    name: str | None = None
    description: str | None = None
    playstyle_tag: str | None = None
    config_json: dict[str, Any] | None = None


@router.get("/blueprints")
async def list_blueprints() -> dict[str, Any]:
    return {"blueprints": list(_BLUEPRINTS.values()), "total": len(_BLUEPRINTS)}


@router.get("/blueprints/{blueprint_id}")
async def get_blueprint(blueprint_id: str) -> dict[str, Any]:
    bp = _BLUEPRINTS.get(blueprint_id)
    if not bp:
        raise HTTPException(status_code=404, detail=f"Blueprint {blueprint_id} not found")
    return bp


@router.get("/instances")
async def list_instances(blueprint_id: str | None = Query(default=None)) -> dict[str, Any]:
    items = list(_INSTANCES.values())
    if blueprint_id:
        items = [i for i in items if i["blueprint_id"] == blueprint_id]
    return {"instances": items, "total": len(items)}


@router.post("/instances")
async def create_instance(payload: InstanceCreatePayload) -> dict[str, Any]:
    if payload.blueprint_id not in _BLUEPRINTS:
        raise HTTPException(status_code=404, detail=f"Blueprint {payload.blueprint_id} not found")
    schema_cls = _SCHEMA_CLASSES[payload.blueprint_id]
    validated_cfg = schema_cls.model_validate(payload.config_json).model_dump()
    prefix = payload.blueprint_id[:3]
    rec_id = f"{prefix}-{uuid4().hex[:8]}"
    record = {
        "id": rec_id,
        "blueprint_id": payload.blueprint_id,
        "name": payload.name,
        "description": payload.description,
        "playstyle_tag": payload.playstyle_tag,
        "is_active": False,
        "config_json": validated_cfg,
    }
    _INSTANCES[rec_id] = record
    return record


@router.put("/instances/{instance_id}")
async def update_instance(instance_id: str, payload: InstanceUpdatePayload) -> dict[str, Any]:
    rec = _INSTANCES.get(instance_id)
    if not rec:
        raise HTTPException(status_code=404, detail=f"Instance {instance_id} not found")
    if payload.name is not None:
        rec["name"] = payload.name
    if payload.description is not None:
        rec["description"] = payload.description
    if payload.playstyle_tag is not None:
        rec["playstyle_tag"] = payload.playstyle_tag
    if payload.config_json is not None:
        schema_cls = _SCHEMA_CLASSES.get(rec["blueprint_id"], WorldHostConfig)
        rec["config_json"] = schema_cls.model_validate(payload.config_json).model_dump()
    return rec


@router.post("/instances/{instance_id}/activate")
async def activate_instance(instance_id: str) -> dict[str, Any]:
    rec = _INSTANCES.get(instance_id)
    if not rec:
        raise HTTPException(status_code=404, detail=f"Instance {instance_id} not found")
    for item in _INSTANCES.values():
        if item["blueprint_id"] == rec["blueprint_id"]:
            item["is_active"] = item["id"] == instance_id
    return rec


@router.delete("/instances/{instance_id}")
async def delete_instance(instance_id: str) -> dict[str, Any]:
    if instance_id not in _INSTANCES:
        raise HTTPException(status_code=404, detail=f"Instance {instance_id} not found")
    del _INSTANCES[instance_id]
    return {"status": "deleted", "id": instance_id}


class SimulatePayload(BaseModel):
    config_json: dict[str, Any] = Field(default_factory=dict)
    scenario: str | None = None
    action: str | None = None
    action_payload: dict[str, Any] = Field(default_factory=dict)
    state: dict[str, Any] | None = None
    ticks: int = Field(default=1, ge=1, le=500)
    dt: float = Field(default=1.0, gt=0.0, le=86400.0)
    inputs: dict[str, Any] = Field(default_factory=dict)


@router.get("/blueprints/{blueprint_id}/scenarios")
async def list_blueprint_scenarios(blueprint_id: str) -> dict[str, Any]:
    engine_cls = _ENGINE_CLASSES.get(blueprint_id)
    if not engine_cls:
        raise HTTPException(
            status_code=404,
            detail=f"No standalone simulation engine registered for blueprint '{blueprint_id}'",
        )
    schema_cls = _SCHEMA_CLASSES[blueprint_id]
    engine = engine_cls(schema_cls())
    scenarios = engine.list_scenarios() if hasattr(engine, "list_scenarios") else []
    return {"blueprint_id": blueprint_id, "scenarios": scenarios, "total": len(scenarios)}


@router.post("/blueprints/{blueprint_id}/simulate")
async def simulate_blueprint(blueprint_id: str, payload: SimulatePayload) -> dict[str, Any]:
    engine_cls = _ENGINE_CLASSES.get(blueprint_id)
    if not engine_cls:
        raise HTTPException(
            status_code=404,
            detail=f"No standalone simulation engine registered for blueprint '{blueprint_id}'",
        )
    schema_cls = _SCHEMA_CLASSES[blueprint_id]
    cfg = schema_cls.model_validate(payload.config_json)
    engine = engine_cls(cfg)

    if payload.scenario:
        result = engine.run_scenario(payload.scenario)
        return {"blueprint_id": blueprint_id, "mode": "scenario", "scenario": payload.scenario, "result": result}

    state = payload.state if payload.state is not None else engine.initial_state()
    events: list[dict[str, Any]] = []
    metrics: dict[str, Any] = {}

    if payload.action:
        out = engine.apply_action(state, payload.action, payload.action_payload)
        state = out["state"]
        events.extend(out.get("events", []))
        metrics = out.get("metrics", {})
    else:
        for _ in range(payload.ticks):
            out = engine.step(state, payload.dt, payload.inputs)
            state = out["state"]
            events.extend(out.get("events", []))
            metrics = out.get("metrics", {})

    return {
        "blueprint_id": blueprint_id,
        "mode": "action" if payload.action else "step",
        "ticks_run": 0 if payload.action else payload.ticks,
        "state": state,
        "events": events,
        "metrics": metrics,
    }
