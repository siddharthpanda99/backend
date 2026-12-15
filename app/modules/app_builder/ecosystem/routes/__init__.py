"""
App Ecosystem — Aggregated Router

Batch 4: free-apis is included BEFORE the apps router (it was shadowed
by ``/apps/{app_id}``), and the ported schema-stack surfaces
(marketplace, categories, guides, forums, fan pages, blog/review
by-id ops) are mounted here under the canonical ecosystem prefix.
"""

from fastapi import APIRouter

from app.modules.app_builder.ecosystem.routes.apps import router as apps_router
from app.modules.app_builder.ecosystem.routes.blogs import blog_by_id_router
from app.modules.app_builder.ecosystem.routes.blogs import router as blogs_router
from app.modules.app_builder.ecosystem.routes.categories import (
    router as categories_router,
)
from app.modules.app_builder.ecosystem.routes.data import router as data_router
from app.modules.app_builder.ecosystem.routes.fan_pages import (
    router as fan_pages_router,
)
from app.modules.app_builder.ecosystem.routes.forums import router as forums_router
from app.modules.app_builder.ecosystem.routes.free_apis import (
    router as free_apis_router,
)
from app.modules.app_builder.ecosystem.routes.guides import router as guides_router
from app.modules.app_builder.ecosystem.routes.marketplace import (
    router as marketplace_router,
)
from app.modules.app_builder.ecosystem.routes.reviews import (
    reviews_by_id_router,
)
from app.modules.app_builder.ecosystem.routes.reviews import (
    router as reviews_router,
)
from app.modules.app_builder.ecosystem.routes.settings import router as settings_router
from app.modules.app_builder.ecosystem.routes.social import router as social_router
from app.modules.app_builder.ecosystem.routes.usecases import (
    router as usecases_router,
)
from app.modules.app_builder.ecosystem.routes.walkthroughs import (
    router as walkthroughs_router,
)

router = APIRouter()
router.include_router(free_apis_router)  # /apps/free-apis (BEFORE /apps/{app_id})
router.include_router(apps_router)  # /apps
router.include_router(social_router)  # /apps/{app_id}/social
router.include_router(blogs_router)  # /apps/{app_id}/blogs
router.include_router(blog_by_id_router)  # /blogs/{slug|id}... (ported)
router.include_router(reviews_router)  # /apps/{app_id}/reviews
router.include_router(reviews_by_id_router)  # /reviews/{id}/... (ported)
router.include_router(walkthroughs_router)  # /apps/{app_id}/walkthroughs
router.include_router(data_router)  # /apps/{app_id}/data
router.include_router(settings_router)  # /apps/{app_id}/settings
router.include_router(usecases_router)  # /usecases (FLOWVERIF registry)
router.include_router(marketplace_router)  # /marketplace/... (ported)
router.include_router(categories_router)  # /marketplace/categories (ported)
router.include_router(guides_router)  # /apps/{app_id}/guides, /guides/... (ported)
router.include_router(forums_router)  # /apps/{app_id}/threads, /threads/... (ported)
router.include_router(
    fan_pages_router
)  # /apps/{app_id}/fan-page|activity|follow (ported)

__all__ = ["router"]
