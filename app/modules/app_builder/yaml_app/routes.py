"""
YAML App bundle routes (declarative app documents).

Mounted at /api/v1/app-builder (ROUTER_DEFINITIONS entry; this router
carries NO own prefix — single-layer pattern, cf. entity_registry).

GET /apps/{app_id}/yaml-bundle — stitched YamlAppDocument for an app.

Document sources, in order:
  (a) packet/template dir: ``TEMPLATES_ROOT/apps/{app_id}/app.yaml``
      (common_lib templates), stitched via ``YamlAppService.stitch``;
  (b) DB-stored definition — none exists today (api_builder stores API
      definitions, entity_registry stores entity-type definitions; neither
      stores a YamlAppDocument), so this source is intentionally absent
      rather than inventing a new table.

Unknown app -> typed 404 (``detail.code == "yaml_app.not_found"``); the
frontend runtime host's error state depends on a clear message here.
Stitch failures map to 422.

Thin transport only: resolve, delegate to common_lib, map typed errors.
"""

import logging

from fastapi import APIRouter, HTTPException

logger = logging.getLogger(__name__)

router = APIRouter(tags=["YAML App Bundles"])


def _not_found(app_id: str, hint: str) -> HTTPException:
    return HTTPException(
        status_code=404,
        detail={
            "code": "yaml_app.not_found",
            "message": f"No YAML app '{app_id}' found. {hint}",
            "app_id": app_id,
        },
    )


@router.get("/apps/{app_id}/yaml-bundle")
async def get_yaml_app_bundle(app_id: str):
    """Return the stitched YAML app document for ``app_id``."""
    from common_lib.modules.app_builder.yaml_app.errors import (
        YamlAppNotFoundError,
        YamlAppRefCycleError,
        YamlAppValidationError,
    )
    from common_lib.modules.app_builder.yaml_app.service import YamlAppService
    from common_lib.paths import TEMPLATES_ROOT

    # Single-segment guard: app ids are directory names under templates/apps/.
    if (
        not app_id
        or app_id in {".", ".."}
        or "/" in app_id
        or "\\" in app_id
        or "\x00" in app_id
    ):
        raise _not_found(app_id, "app_id must be a single template directory name.")

    app_yaml = TEMPLATES_ROOT / "apps" / app_id / "app.yaml"
    if not app_yaml.is_file():
        raise _not_found(
            app_id,
            f"Expected a template at templates/apps/{app_id}/app.yaml "
            f"(looked for {app_yaml}); no DB-stored YAML app definition exists.",
        )

    try:
        document = YamlAppService().stitch(app_yaml)
    except YamlAppNotFoundError as exc:
        raise _not_found(app_id, exc.message) from exc
    except (YamlAppValidationError, YamlAppRefCycleError) as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": exc.code, "message": exc.message, "app_id": app_id},
        ) from exc

    return document.model_dump(mode="json", by_alias=True)
