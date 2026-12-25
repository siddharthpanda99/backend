"""app.modules.resource_management — thin router for the Resource Management module.

All business logic lives in
``common_lib.modules.resource_forecasting.service.ResourceForecastingService``.
This package contains only the FastAPI routers (per be-rules-boundary).

Endpoints are gated by the ``resource_forecasting.enabled`` master flag
(imported from ``common_lib.modules.resource_forecasting.feature_flags``),
fail-closed, OFF by default.
"""
