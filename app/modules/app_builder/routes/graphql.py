"""GraphQL routes for ETRM module — migrated from common_lib/modules/app_builder/container_host/host.py per rule 07."""

from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import PlainTextResponse

from common_lib.modules.app_builder.integration.graphql_core import graphql_built_schema
from common_lib.modules.app_builder.entity_registry.graphql_sdl import (
    build_graphql_descriptor,
)
from common_lib.modules.app_builder.api_builder.graphql_ops import (
    build_api_graphql_surface,
)

router = APIRouter(prefix="/api/v1/graphql", tags=["GraphQL"])


@router.get("/sdl", tags=["GraphQL"], operation_id="packet_graphql_sdl")
async def graphql_sdl() -> Any:
    from common_lib.modules.app_builder.entity_registry.graphql_sdl import (
        build_graphql_descriptor,
    )
    from common_lib.modules.app_builder.api_builder.graphql_ops import (
        build_api_graphql_surface,
    )

    from common_lib.modules.app_builder.container_host.host import (
        get_graphql_built_schema,
    )

    graphql_built_schema = get_graphql_built_schema()
    if graphql_built_schema is None:
        raise HTTPException(
            status_code=503,
            detail="GraphQL live schema not built (see /health boot_errors)",
        )

    parts = [build_graphql_descriptor(d) for d in graphql_built_schema.values() if d]
    if api_definition is not None:
        from common_lib.modules.app_builder.api_builder.graphql_ops import (
            build_api_graphql_surface,
        )

        parts.append(
            build_api_graphql_surface(api_definition, entity_definitions_by_id)[
                "sdl_additions"
            ]
        )
    return PlainTextResponse("\n".join(parts))


@router.get("", tags=["GraphQL"], operation_id="graphql_descriptor")
async def graphql_descriptor() -> Any:
    _graphql_gate()
    from common_lib.modules.app_builder.entity_registry.graphql_sdl import (
        build_graphql_descriptor,
    )

    out: dict[str, Any] = {
        "entities": {
            eid: build_graphql_descriptor(d)
            for eid, d in entity_definitions_by_id.items()
            if eid
        }
    }
    if api_definition is not None:
        from common_lib.modules.app_builder.api_builder.graphql_ops import (
            build_api_graphql_surface,
        )

        out["api"] = build_api_graphql_surface(api_definition, entity_definitions_by_id)
    return out
