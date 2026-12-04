"""Formula and Molecule routes for Agent Factory."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from common_lib.modules.agent_factory.exceptions import (
    AgentFactoryError,
    FeatureDisabledError,
    InvalidArgumentError,
    ResourceNotFoundError,
    StateTransitionError,
    ValidationError,
    ConflictError,
)
from common_lib.modules.agent_factory.feature_flags import (
    AGENT_FACTORY_FORMULAS_ENABLED,
)
from common_lib.modules.agent_factory.formulas.models import (
    FormulaCreate,
    FormulaUpdate,
    MoleculeCreate,
    MoleculeExecuteRequest,
    MoleculeUpdate,
)
from common_lib.modules.agent_factory.db import get_agent_factory_engine
from common_lib.modules.agent_factory.formulas.service import (
    FormulaService,
    MoleculeService,
)

router = APIRouter()

_formula_service = FormulaService(engine=get_agent_factory_engine())
_molecule_service = MoleculeService(engine=get_agent_factory_engine())


def _check_enabled(tenant_id: str = "default") -> None:
    if not AGENT_FACTORY_FORMULAS_ENABLED.is_enabled(tenant_id):
        raise HTTPException(status_code=403, detail="Formula management is disabled")


# =============================================================================
# Request/Response Models
# =============================================================================


class FormulaCreateRequest(BaseModel):
    name: str
    description: str | None = None
    inputs: list[dict[str, Any]] | None = None
    stages: list[dict[str, Any]] | None = None
    completion: dict[str, Any] | None = None
    permissions: dict[str, Any] | None = None
    tenant_id: str = "default"


class FormulaUpdateRequest(BaseModel):
    name: str | None = None
    description: str | None = None
    inputs: list[dict[str, Any]] | None = None
    stages: list[dict[str, Any]] | None = None
    completion: dict[str, Any] | None = None
    permissions: dict[str, Any] | None = None


class TransitionRequest(BaseModel):
    new_status: str


class MoleculeCreateRequest(BaseModel):
    formula_id: str
    mission_id: str | None = None
    convoy_id: str | None = None
    inputs: dict[str, Any] | None = None
    execution_context: dict[str, Any] | None = None
    tenant_id: str = "default"


class MoleculeUpdateRequest(BaseModel):
    stage_instances: list[dict[str, Any]] | None = None
    status: str | None = None
    progress: dict[str, Any] | None = None
    execution_context: dict[str, Any] | None = None


class AddStageRequest(BaseModel):
    stage_definition: dict[str, Any]


# =============================================================================
# Formula Routes
# =============================================================================


@router.post("", response_model=dict)
async def create_formula(req: FormulaCreateRequest) -> dict[str, Any]:
    """Create a new formula (DRAFT status)."""
    try:
        _check_enabled(req.tenant_id)
        formula_data = FormulaCreate(
            name=req.name,
            description=req.description,
            inputs=req.inputs or [],
            stages=req.stages or [],
            completion=req.completion or {},
            permissions=req.permissions or {},
            tenant_id=req.tenant_id,
        )
        formula = _formula_service.create_formula(formula_data, req.tenant_id)
        return formula.model_dump(mode="json")
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/{formula_id}", response_model=dict)
async def get_formula(
    formula_id: str, tenant_id: str = "default", version: int | None = None
) -> dict[str, Any]:
    """Get formula by ID (and optional version)."""
    try:
        _check_enabled(tenant_id)
        formula = _formula_service.get_formula(UUID(formula_id), tenant_id, version)
        return formula.model_dump(mode="json")
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("", response_model=dict)
async def list_formulas(
    tenant_id: str = "default",
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """List formulas with optional filtering."""
    try:
        _check_enabled(tenant_id)
        formulas = _formula_service.list_formulas(tenant_id, status, limit, offset)
        return {"formulas": [f.model_dump(mode="json") for f in formulas]}
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/{formula_id}/versions", response_model=dict)
async def list_formula_versions(
    formula_id: str, tenant_id: str = "default"
) -> dict[str, Any]:
    """List all versions of a formula."""
    try:
        _check_enabled(tenant_id)
        versions = _formula_service.list_formula_versions(UUID(formula_id), tenant_id)
        return {"versions": [v.model_dump(mode="json") for v in versions]}
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.patch("/{formula_id}", response_model=dict)
async def update_formula(formula_id: str, req: FormulaUpdateRequest) -> dict[str, Any]:
    """Update formula (only in DRAFT status)."""
    try:
        tenant_id = (
            getattr(req, "tenant_id", "default")
            if hasattr(req, "tenant_id")
            else "default"
        )
        _check_enabled(tenant_id)

        update_data = FormulaUpdate(
            name=req.name,
            description=req.description,
            inputs=req.inputs,
            stages=req.stages,
            completion=req.completion,
            permissions=req.permissions,
        )
        formula = _formula_service.update_formula(
            UUID(formula_id), update_data, tenant_id
        )
        return formula.model_dump(mode="json")
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/{formula_id}/status", response_model=dict)
async def transition_formula_status(
    formula_id: str, req: TransitionRequest, tenant_id: str = "default"
) -> dict[str, Any]:
    """Transition formula status."""
    try:
        _check_enabled(tenant_id)
        formula = _formula_service.transition_status(
            UUID(formula_id), req.new_status, tenant_id
        )
        return formula.model_dump(mode="json")
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/{formula_id}/validate", response_model=dict)
async def validate_formula(
    formula_id: str, tenant_id: str = "default", version: int | None = None
) -> dict[str, Any]:
    """Validate a formula's schema and graph."""
    try:
        _check_enabled(tenant_id)
        result = _formula_service.validate_formula(UUID(formula_id), tenant_id, version)
        return result
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.delete("/{formula_id}", response_model=dict)
async def delete_formula(formula_id: str, tenant_id: str = "default") -> dict[str, Any]:
    """Delete a formula (only in DRAFT or ARCHIVED status)."""
    try:
        _check_enabled(tenant_id)
        result = _formula_service.delete_formula(UUID(formula_id), tenant_id)
        return {"success": result}
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


# =============================================================================
# Molecule Routes
# =============================================================================


@router.post("/molecules", response_model=dict)
async def create_molecule(req: MoleculeCreateRequest) -> dict[str, Any]:
    """Instantiate a formula (create molecule)."""
    try:
        _check_enabled(req.tenant_id)
        molecule_data = MoleculeCreate(
            formula_id=UUID(req.formula_id),
            mission_id=UUID(req.mission_id) if req.mission_id else None,
            convoy_id=UUID(req.convoy_id) if req.convoy_id else None,
            inputs=req.inputs or {},
            execution_context=req.execution_context or {},
            tenant_id=req.tenant_id,
        )
        molecule = _molecule_service.create_molecule(molecule_data, req.tenant_id)
        return molecule.model_dump(mode="json")
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/molecules/{molecule_id}", response_model=dict)
async def get_molecule(molecule_id: str, tenant_id: str = "default") -> dict[str, Any]:
    """Get molecule by ID."""
    try:
        _check_enabled(tenant_id)
        molecule = _molecule_service.get_molecule(UUID(molecule_id), tenant_id)
        return molecule.model_dump(mode="json")
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/molecules", response_model=dict)
async def list_molecules(
    tenant_id: str = "default",
    formula_id: str | None = None,
    mission_id: str | None = None,
    convoy_id: str | None = None,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """List molecules with optional filtering."""
    try:
        _check_enabled(tenant_id)
        molecules = _molecule_service.list_molecules(
            tenant_id=tenant_id,
            formula_id=UUID(formula_id) if formula_id else None,
            mission_id=UUID(mission_id) if mission_id else None,
            convoy_id=UUID(convoy_id) if convoy_id else None,
            status=status,
            limit=limit,
            offset=offset,
        )
        return {"molecules": [m.model_dump(mode="json") for m in molecules]}
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.patch("/molecules/{molecule_id}", response_model=dict)
async def update_molecule(
    molecule_id: str, req: MoleculeUpdateRequest
) -> dict[str, Any]:
    """Update molecule fields."""
    try:
        tenant_id = (
            getattr(req, "tenant_id", "default")
            if hasattr(req, "tenant_id")
            else "default"
        )
        _check_enabled(tenant_id)

        update_data = MoleculeUpdate(
            stage_instances=req.stage_instances,
            status=req.status,
            progress=req.progress,
            execution_context=req.execution_context,
        )
        molecule = _molecule_service.update_molecule(
            UUID(molecule_id), update_data, tenant_id
        )
        return molecule.model_dump(mode="json")
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/molecules/{molecule_id}/status", response_model=dict)
async def transition_molecule_status(
    molecule_id: str, req: TransitionRequest, tenant_id: str = "default"
) -> dict[str, Any]:
    """Transition molecule status."""
    try:
        _check_enabled(tenant_id)
        molecule = _molecule_service.transition_status(
            UUID(molecule_id), req.new_status, tenant_id
        )
        return molecule.model_dump(mode="json")
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/molecules/{molecule_id}/progress", response_model=dict)
async def get_molecule_progress(
    molecule_id: str, tenant_id: str = "default"
) -> dict[str, Any]:
    """Get detailed molecule progress."""
    try:
        _check_enabled(tenant_id)
        progress = _molecule_service.get_progress(UUID(molecule_id), tenant_id)
        return progress
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/molecules/{molecule_id}/stages", response_model=dict)
async def add_molecule_stage(
    molecule_id: str, req: AddStageRequest, tenant_id: str = "default"
) -> dict[str, Any]:
    """Dynamically add a stage to a molecule."""
    try:
        _check_enabled(tenant_id)
        molecule = _molecule_service.add_stage(
            UUID(molecule_id), req.stage_definition, tenant_id
        )
        return molecule.model_dump(mode="json")
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


# =============================================================================
# Execution (spec §11.2/§11.3 + transport requirement)
# =============================================================================


def _dispatch_service():
    """Dispatch service on the shared engine (thin transport; logic in common_lib)."""
    from common_lib.modules.agent_factory.dispatch.service import DispatchService

    return DispatchService(engine=get_agent_factory_engine())


@router.post("/{formula_id}/execute", response_model=dict)
async def execute_formula(
    formula_id: str, req: dict[str, Any] | None = None, tenant_id: str = "default"
) -> dict[str, Any]:
    """Instantiate a PUBLISHED formula as a molecule and execute it (canonical /execute)."""
    try:
        _check_enabled(tenant_id)
        inputs = ((req or {}).get("inputs", {}) or {})
        molecule = _molecule_service.create_molecule(
            MoleculeCreate(formula_id=UUID(formula_id), inputs=inputs, tenant_id=tenant_id),
            tenant_id,
        )
        result = _molecule_service.execute_molecule(
            molecule.id, tenant_id, dispatch_svc=_dispatch_service()
        )
        return {"molecule_id": str(molecule.id), **result}
    except AgentFactoryError as exc:
        raise HTTPException(status_code=exc.details.get("http_status", 500), detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/molecules/{molecule_id}/execute", response_model=dict)
async def execute_molecule_route(molecule_id: str, tenant_id: str = "default") -> dict[str, Any]:
    """Execute an existing molecule (molecule execution exposure)."""
    try:
        _check_enabled(tenant_id)
        return _molecule_service.execute_molecule(
            UUID(molecule_id), tenant_id, dispatch_svc=_dispatch_service()
        )
    except AgentFactoryError as exc:
        raise HTTPException(status_code=exc.details.get("http_status", 500), detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))
