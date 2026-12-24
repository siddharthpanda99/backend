"""Hospital graph query routes — typed reads over the imported knowledge graph."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query

from app.modules.hospital_management.routes._errors import error_response
from common_lib.modules.app_builder.usecases.apps.hospital_management.knowledge_graph.query import (
    HospitalGraphService,
)

router = APIRouter(tags=["Hospital Management"])
_service = HospitalGraphService()


@router.get(
    "/graph/neighbourhood/{node_id}",
    summary="Nodes and edges within N hops of one graph node",
)
def graph_neighbourhood(
    node_id: str,
    depth: int = Query(default=1, ge=0, le=3),
    direction: str = Query(default="both", pattern="^(both|out|in)$"),
    relation: str | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=1000),
) -> dict[str, Any]:
    try:
        return _service.neighbourhood(node_id, depth, direction, relation, limit)
    except Exception as exc:  # noqa: BLE001
        return error_response(exc)


@router.get("/graph/path", summary="Shortest path between two graph nodes")
def graph_path(
    source: str = Query(min_length=1),
    target: str = Query(min_length=1),
    max_depth: int = Query(default=6, ge=1, le=10),
    relation: str | None = Query(default=None),
) -> dict[str, Any]:
    try:
        return _service.path(source, target, max_depth, relation)
    except Exception as exc:  # noqa: BLE001
        return error_response(exc)


@router.get("/graph/subgraph", summary="Subgraph filtered by type, relation, or id")
def graph_subgraph(
    entity_type: list[str] | None = Query(default=None),
    relation: list[str] | None = Query(default=None),
    node_id: list[str] | None = Query(default=None),
    limit: int = Query(default=500, ge=1, le=2000),
) -> dict[str, Any]:
    try:
        return _service.subgraph(entity_type, relation, node_id, limit)
    except Exception as exc:  # noqa: BLE001
        return error_response(exc)
