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

router = APIRouter(prefix="/game-engine/mechanics/config", tags=["game_engine_mechanics_config"])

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
}

_INSTANCES: dict[str, dict[str, Any]] = {
    rec["id"]: rec for rec in [*list_all_presets(), *list_cosmos_space_presets()]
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
    validated_cfg = WorldHostConfig.model_validate(payload.config_json).model_dump()
    rec_id = f"wh-{uuid4().hex[:8]}"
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
        rec["config_json"] = WorldHostConfig.model_validate(payload.config_json).model_dump()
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
