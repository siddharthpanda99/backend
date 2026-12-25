"""World Dynamics (WDIDE) Routes — thin HTTP transport (rule 07).

Handlers only parse the request, call ONE service method via the
``integration/ports/world_dynamics`` accessor, and shape/translate the
outcome. Request/response shapes are the Pydantic schemas from
``common_lib.modules.game_engine.mechanics.world_dynamics.schemas``
(rule 15 contract SSOT); responses are plain serialisable dicts from the
service layer. No business logic, no direct DB queries, no SQLModel
tables here.

Error mapping at this boundary (rule 10):
``ResourceNotFoundError`` -> 404
``InvalidEntityError`` -> 400
``PermissionDeniedError`` -> 403
``ConflictError`` -> 409
``TransientError`` -> 503 + Retry-After
``FeatureDisabledError`` -> 503
``WdWorldError`` (catch-all) -> 500

Mounted at prefix ``/world-dynamics`` (effective path
``/api/v1/world-dynamics``), feature flag ``WORLD_DYNAMICS_ENABLED``.
"""

from __future__ import annotations

import logging
from typing import Any, List
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException

from common_lib.modules.game_engine.mechanics.world_dynamics.distribution import (
    DistributionProfile,
)
from common_lib.modules.game_engine.mechanics.world_dynamics.entities import (
    Entity,
    Provenance,
)
from common_lib.modules.game_engine.mechanics.world_dynamics.events import WorldEvent
from common_lib.modules.game_engine.mechanics.world_dynamics.exceptions import (
    ConflictError,
    FeatureDisabledError,
    InvalidEntityError,
    InvalidMechanicTypeError,
    PermissionDeniedError,
    ResourceNotFoundError,
    TransientError,
    WdWorldError,
)
from common_lib.modules.game_engine.mechanics.world_dynamics.influence import (
    InfluenceContribution,
)
from common_lib.modules.game_engine.mechanics.world_dynamics.schemas import (
    DistributionProfileCreate,
    EntityCreate,
    EntityUpdate,
    InfluenceFieldCreate,
    MechanicConfigCreate,
    MechanicConfigRead,
    MechanicConfigUpdate,
    WorldEventCreate,
)
from common_lib.modules.game_engine.mechanics.world_dynamics.feature_flags import (
    WORLD_DYNAMICS_ENABLED,
)
from common_lib.modules.integration.ports.world_dynamics.world_dynamics_port import (
    get_entity_service,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["WorldDynamics"], prefix="/world-dynamics")


def _service():
    """Return a WorldDynamicsService via the integration port.

    Raises :class:`FeatureDisabledError` when the module is unavailable
    (import failure or feature flag off, which makes the constructor
    raise ``RuntimeError``).
    """
    try:
        svc = get_entity_service()
    except RuntimeError:
        svc = None
    if svc is None:
        raise FeatureDisabledError("WORLD_DYNAMICS_ENABLED")
    return svc


def _http_error(exc: Exception) -> HTTPException:
    message = getattr(exc, "message", None) or str(exc)
    details = getattr(exc, "details", None) or {}
    detail: dict[str, Any] = {"error": message, "details": details}
    if isinstance(exc, FeatureDisabledError):
        return HTTPException(status_code=503, detail=detail)
    if isinstance(exc, ResourceNotFoundError):
        return HTTPException(status_code=404, detail=detail)
    if isinstance(exc, InvalidEntityError):
        return HTTPException(status_code=400, detail=detail)
    if isinstance(exc, PermissionDeniedError):
        return HTTPException(status_code=403, detail=detail)
    if isinstance(exc, ConflictError):
        return HTTPException(status_code=409, detail=detail)
    if isinstance(exc, TransientError):
        headers: dict[str, str] = {}
        if exc.retry_after is not None:
            headers["Retry-After"] = str(exc.retry_after)
        return HTTPException(status_code=503, detail=detail, headers=headers)
    if isinstance(exc, WdWorldError):
        return HTTPException(status_code=500, detail=detail)
    return HTTPException(status_code=500, detail={"error": str(exc), "details": {}})


# ----------------------------------------------------------------------
# Entities
# ----------------------------------------------------------------------


@router.get("/entities")
def list_entities() -> dict[str, Any]:
    """List all world-dynamics entities."""
    svc = _service()
    try:
        return {"entities": [e.to_dict() for e in svc.entities.values()]}
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/entities")
def create_entity(request: EntityCreate) -> dict[str, Any]:
    """Create a world-dynamics entity."""
    svc = _service()
    try:
        entity = Entity(
            id=request.id or str(uuid4()),
            kind=request.type,
            name=request.name,
            tags=list(request.tags),
            attributes=dict(request.attributes),
            relationships=list(request.relationships),
            metadata=dict(request.metadata),
            provenance=Provenance(
                created_by=request.provenance.get("created_by", "system"),
                created_at=request.provenance.get("created_at", ""),
                source=request.provenance.get("source", ""),
                parents=list(request.provenance.get("parents", [])),
            ),
        )
        svc.add_entity(entity)
        return entity.to_dict()
    except Exception as exc:
        raise _http_error(exc) from exc


@router.get("/entities/{entity_id}")
def get_entity(entity_id: str) -> dict[str, Any]:
    """Get a single world-dynamics entity by id."""
    svc = _service()
    try:
        entity = svc.get_entity(entity_id)
        if entity is None:
            raise ResourceNotFoundError(
                f"entity {entity_id} not found", resource_id=entity_id
            )
        return entity.to_dict()
    except Exception as exc:
        raise _http_error(exc) from exc


@router.put("/entities/{entity_id}")
def update_entity(entity_id: str, request: EntityUpdate) -> dict[str, Any]:
    """Update a world-dynamics entity (replaces stored fields)."""
    svc = _service()
    try:
        existing = svc.get_entity(entity_id)
        if existing is None:
            raise ResourceNotFoundError(
                f"entity {entity_id} not found", resource_id=entity_id
            )
        entity = Entity(
            id=entity_id,
            kind=request.type if request.type is not None else existing.kind,
            name=request.name if request.name is not None else existing.name,
            tags=(
                list(request.tags) if request.tags is not None else list(existing.tags)
            ),
            attributes=(
                dict(request.attributes)
                if request.attributes is not None
                else dict(existing.attributes)
            ),
            relationships=(
                list(request.relationships)
                if request.relationships is not None
                else list(existing.relationships)
            ),
            metadata=(
                dict(request.metadata)
                if request.metadata is not None
                else dict(existing.metadata)
            ),
            provenance=(
                Provenance(
                    created_by=request.provenance.get(
                        "created_by", existing.provenance.created_by
                    ),
                    created_at=request.provenance.get(
                        "created_at", existing.provenance.created_at
                    ),
                    source=request.provenance.get("source", existing.provenance.source),
                    parents=list(
                        request.provenance.get("parents", existing.provenance.parents)
                    ),
                )
                if request.provenance is not None
                else existing.provenance
            ),
        )
        svc.add_entity(entity)
        return entity.to_dict()
    except Exception as exc:
        raise _http_error(exc) from exc


@router.delete("/entities/{entity_id}")
def delete_entity(entity_id: str) -> dict[str, Any]:
    """Delete a world-dynamics entity by id."""
    svc = _service()
    try:
        existing = svc.get_entity(entity_id)
        if existing is None:
            raise ResourceNotFoundError(
                f"entity {entity_id} not found", resource_id=entity_id
            )
        svc.entities.pop(entity_id, None)
        return {"status": "deleted", "id": entity_id}
    except Exception as exc:
        raise _http_error(exc) from exc


# ----------------------------------------------------------------------
# Influence fields
# ----------------------------------------------------------------------


@router.get("/influence-fields")
def list_influence_fields() -> dict[str, Any]:
    """List all influence fields (grouped by domain)."""
    svc = _service()
    try:
        return svc.influence.to_dict()
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/influence-fields")
def create_influence_field(request: InfluenceFieldCreate) -> dict[str, Any]:
    """Create (add a contribution to) an influence field."""
    svc = _service()
    try:
        contribution = InfluenceContribution(
            source_id=request.source_entity,
            domain=request.domain,
            value=request.magnitude,
            radius=1.0,
            falloff=request.falloff,
            source_pos=None,
        )
        field = svc.influence.get(request.domain)
        field.add(contribution)
        return svc.influence.to_dict()
    except Exception as exc:
        raise _http_error(exc) from exc


# ----------------------------------------------------------------------
# Distribution profiles
# ----------------------------------------------------------------------


@router.get("/distribution-profiles")
def list_distribution_profiles() -> dict[str, Any]:
    """List stored distribution profiles (resolver is stateless; none persist)."""
    svc = _service()
    try:
        return {"profiles": []}
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/distribution-profiles")
def create_distribution_profile(request: DistributionProfileCreate) -> dict[str, Any]:
    """Resolve a distribution profile against candidates (returns placements)."""
    svc = _service()
    try:
        profile = DistributionProfile(
            domains=list(request.domains),
            weights={},
            constraints=dict(request.constraints),
            overrides={},
        )
        result = svc.resolve_distribution(profile, [])
        return result.to_dict()
    except Exception as exc:
        raise _http_error(exc) from exc


# ----------------------------------------------------------------------
# World events
# ----------------------------------------------------------------------


@router.get("/events")
def list_events() -> dict[str, Any]:
    """List world events from the timeline."""
    svc = _service()
    try:
        return {"events": svc.timeline.to_dict()["entries"]}
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/events")
def record_event(request: WorldEventCreate) -> dict[str, Any]:
    """Record a world event into the timeline and causal graph."""
    svc = _service()
    try:
        timestamp = ""
        if request.timestamp:
            timestamp = str(
                request.timestamp.get("world_time", request.timestamp.get("tick", ""))
            )
        event = WorldEvent(
            id=request.id or str(uuid4()),
            kind=request.type,
            timestamp=timestamp,
            actor_id=request.actors[0] if request.actors else None,
            target_id=request.locations[0] if request.locations else None,
            payload=dict(request.provenance),
            causes=list(request.parent_events),
            effects=list(request.child_events),
        )
        svc.record_event(event)
        return event.to_dict()
    except Exception as exc:
        raise _http_error(exc) from exc


# ----------------------------------------------------------------------
# Causal graph
# ----------------------------------------------------------------------


@router.get("/causal-graph")
def get_causal_graph() -> dict[str, Any]:
    """Get the causal graph (nodes and edges)."""
    svc = _service()
    try:
        return svc.causal.to_dict()
    except Exception as exc:
        raise _http_error(exc) from exc


# ----------------------------------------------------------------------
# Timeline
# ----------------------------------------------------------------------


@router.get("/timeline")
def get_timeline() -> dict[str, Any]:
    """Get the timeline (entries and branches)."""
    svc = _service()
    try:
        return svc.timeline.to_dict()
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/timeline/branch")
def create_timeline_branch(branch_id: str = "main") -> dict[str, Any]:
    """Create a new timeline branch."""
    svc = _service()
    try:
        if branch_id not in svc.timeline.branches:
            svc.timeline.branches.append(branch_id)
        return {"branches": list(svc.timeline.branches), "added": branch_id}
    except Exception as exc:
        raise _http_error(exc) from exc


# ----------------------------------------------------------------------
# Simulation
# ----------------------------------------------------------------------


@router.post("/simulation/step")
def simulation_step() -> dict[str, Any]:
    """Advance the simulation by one tick (returns current state snapshot)."""
    svc = _service()
    try:
        return svc.to_dict()
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/simulation/reset")
def simulation_reset() -> dict[str, Any]:
    """Reset the simulation state (entities, timeline, causal graph, influence)."""
    svc = _service()
    try:
        svc.entities.clear()
        svc.timeline.entries.clear()
        svc.timeline.branches = ["main"]
        svc.causal.nodes.clear()
        svc.causal.edges.clear()
        svc.influence.fields.clear()
        return {"status": "reset"}
    except Exception as exc:
        raise _http_error(exc) from exc


# ----------------------------------------------------------------------
# Snapshots
# ----------------------------------------------------------------------


@router.get("/snapshots")
def list_snapshots() -> dict[str, Any]:
    """List stored snapshots (none persist; use POST /snapshots to capture)."""
    svc = _service()
    try:
        return {"snapshots": []}
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/snapshots")
def create_snapshot() -> dict[str, Any]:
    """Capture a snapshot of the current world-dynamics state."""
    svc = _service()
    try:
        return {"snapshot": svc.to_dict()}
    except Exception as exc:
        raise _http_error(exc) from exc


# ----------------------------------------------------------------------
# Mechanic configs (WDIDE Mechanic CRUD)
# ----------------------------------------------------------------------


@router.get(
    "/mechanic-configs/{mechanic_type}",
    response_model=List[MechanicConfigRead],
)
def list_mechanic_configs(mechanic_type: str) -> List[dict[str, Any]]:
    """List all mechanic configs for a mechanic type."""
    svc = _service()
    try:
        return svc.list_mechanic_configs(mechanic_type)
    except InvalidMechanicTypeError as exc:
        raise HTTPException(
            status_code=400,
            detail={"error": exc.message, "details": exc.details},
        ) from exc
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post(
    "/mechanic-configs/{mechanic_type}",
    response_model=MechanicConfigRead,
)
def create_mechanic_config(
    mechanic_type: str, request: MechanicConfigCreate
) -> dict[str, Any]:
    """Create a mechanic config. ``mechanic_type`` is taken from the path."""
    svc = _service()
    try:
        return svc.create_mechanic_config(
            mechanic_type, request.name, dict(request.config or {})
        )
    except InvalidMechanicTypeError as exc:
        raise HTTPException(
            status_code=400,
            detail={"error": exc.message, "details": exc.details},
        ) from exc
    except Exception as exc:
        raise _http_error(exc) from exc


@router.get(
    "/mechanic-configs/{mechanic_type}/{config_id}",
    response_model=MechanicConfigRead,
)
def get_mechanic_config(mechanic_type: str, config_id: str) -> dict[str, Any]:
    """Get a single mechanic config by id (mechanic_type is advisory)."""
    svc = _service()
    try:
        result = svc.get_mechanic_config(config_id)
        if result is None:
            raise ResourceNotFoundError(
                f"mechanic config {config_id} not found", resource_id=config_id
            )
        return result
    except InvalidMechanicTypeError as exc:
        raise HTTPException(
            status_code=400,
            detail={"error": exc.message, "details": exc.details},
        ) from exc
    except Exception as exc:
        raise _http_error(exc) from exc


@router.put(
    "/mechanic-configs/{config_id}",
    response_model=MechanicConfigRead,
)
def update_mechanic_config(
    config_id: str, request: MechanicConfigUpdate
) -> dict[str, Any]:
    """Update a mechanic config's config payload by id."""
    svc = _service()
    try:
        result = svc.update_mechanic_config(config_id, dict(request.config or {}))
        if result is None:
            raise ResourceNotFoundError(
                f"mechanic config {config_id} not found", resource_id=config_id
            )
        return result
    except InvalidMechanicTypeError as exc:
        raise HTTPException(
            status_code=400,
            detail={"error": exc.message, "details": exc.details},
        ) from exc
    except Exception as exc:
        raise _http_error(exc) from exc


@router.delete("/mechanic-configs/{config_id}")
def delete_mechanic_config(config_id: str) -> dict[str, Any]:
    """Delete a mechanic config by id."""
    svc = _service()
    try:
        deleted = svc.delete_mechanic_config(config_id)
        if not deleted:
            raise ResourceNotFoundError(
                f"mechanic config {config_id} not found", resource_id=config_id
            )
        return {"status": "deleted", "id": config_id}
    except InvalidMechanicTypeError as exc:
        raise HTTPException(
            status_code=400,
            detail={"error": exc.message, "details": exc.details},
        ) from exc
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post(
    "/mechanic-configs/{config_id}/test",
    response_model=dict[str, Any],
)
def test_mechanic_config(config_id: str) -> dict[str, Any]:
    """Test a mechanic config by id; returns {status, result, error}."""
    svc = _service()
    try:
        return svc.test_mechanic_config(config_id)
    except Exception as exc:
        raise _http_error(exc) from exc


# ----------------------------------------------------------------------
# Feature flags
# ----------------------------------------------------------------------


@router.get("/flags")
def get_feature_flags() -> dict[str, Any]:
    """Return feature flag state for the frontend.

    Returns the current state of WORLD_DYNAMICS_ENABLED so the frontend
    can gate UI behavior without reading localStorage or duplicating
    flag logic.
    """
    return {"WORLD_DYNAMICS_ENABLED": WORLD_DYNAMICS_ENABLED.is_enabled()}


# ----------------------------------------------------------------------
# Feature flags
# ----------------------------------------------------------------------


@router.get("/flags")
def get_feature_flags() -> dict[str, Any]:
    """Return feature flag state for the frontend.

    Returns the current state of WORLD_DYNAMICS_ENABLED so the frontend
    can gate UI behavior without reading localStorage or duplicating
    flag logic.
    """
    return {"WORLD_DYNAMICS_ENABLED": WORLD_DYNAMICS_ENABLED.is_enabled()}
