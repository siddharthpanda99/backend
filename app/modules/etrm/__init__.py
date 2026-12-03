"""ETRM — Backend transport module. Thin router layer only. Logic in `common_lib.modules.etrm`."""

from app.modules.etrm.routes import router

__all__ = ["router"]
