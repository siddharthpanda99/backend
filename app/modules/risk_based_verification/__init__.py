"""Risk Based Verification backend module (thin router layer).

All business logic lives in ``common_lib.modules.risk_based_verification``;
this package only exposes the FastAPI router.

Mounted at /api/v1/verification. Feature-gated by
risk_based_verification.enabled (OFF by default, rule 13).
"""
