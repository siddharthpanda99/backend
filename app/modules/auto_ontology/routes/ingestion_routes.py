"""Auto-Ontology Ingestion routes.

Thin router layer — delegates to common_lib.modules.knowledge_engine.auto_ontology.service.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status

from common_lib.modules.knowledge_engine.auto_ontology.config import AutoOntologySettings, get_settings
from common_lib.modules.knowledge_engine.auto_ontology.exceptions import (
    AutoOntologyError,
    FeatureDisabledError,
    InvalidArgumentError,
    ResourceNotFoundError,
)
from common_lib.modules.knowledge_engine.auto_ontology.feature_flags import is_ingestion_enabled
from common_lib.modules.knowledge_engine.auto_ontology.schemas import (
    CompilationJobRead,
    IngestionStatusRead,
    IngestionTriggerRequest,
)
from common_lib.modules.knowledge_engine.auto_ontology.service import AutoOntologyService

router = APIRouter(prefix="/ingestion", tags=["auto-ontology ingestion"])


def get_auto_ontology_service() -> AutoOntologyService:
    """Dependency that provides an AutoOntologyService instance."""
    settings: AutoOntologySettings = get_settings()
    return AutoOntologyService(db_url=settings.db_url, settings=settings)


def require_ingestion_flag() -> None:
    """Dependency that checks the ingestion feature flag."""
    if not is_ingestion_enabled():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Auto-ontology ingestion is disabled. Enable AUTO_ONTOLOGY_INGESTION flag.",
        )


@router.post(
    "",
    response_model=IngestionStatusRead,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(require_ingestion_flag)],
)
async def trigger_ingestion(
    payload: IngestionTriggerRequest,
    service: AutoOntologyService = Depends(get_auto_ontology_service),
) -> IngestionStatusResponse:
    """Start an ingestion run for a connection.

    Runs the full pipeline: catalog extraction, entity naming,
    relationship resolution, and semantic compilation.
    """
    try:
        result = service.trigger_ingestion(
            connection_id=payload.connection_id,
            stages=payload.stages,
            force=payload.force,
        )
        return IngestionStatusResponse(**result)
    except InvalidArgumentError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail=exc.message
        ) from exc
    except FeatureDisabledError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail=exc.message
        ) from exc
    except AutoOntologyError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=exc.message
        ) from exc


@router.get(
    "/{job_id}",
    response_model=CompilationJobRead,
    dependencies=[Depends(require_ingestion_flag)],
)
async def get_compilation_job(
    job_id: str,
    service: AutoOntologyService = Depends(get_auto_ontology_service),
) -> CompilationJobRead:
    """Retrieve the status and stats of a compilation job."""
    try:
        result = service.get_compilation_job(job_id)
        return CompilationJobRead(**result)
    except ResourceNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=exc.message
        ) from exc
    except AutoOntologyError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=exc.message
        ) from exc
