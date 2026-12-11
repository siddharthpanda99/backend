from fastapi import APIRouter
from .observability_routes import router as main_router
from .admin import router as admin_router
from .logs_routes import router as logs_router

router = APIRouter()
router.include_router(main_router)
router.include_router(admin_router)
router.include_router(logs_router)

__all__ = ["router"]
