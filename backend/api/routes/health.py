"""
Health and root endpoints.
Single responsibility: liveness and API info.
"""
from fastapi import APIRouter

router = APIRouter(tags=["health"])


@router.get("/")
async def root():
    return {
        "name": "SDTM Generator API",
        "version": "2.0.0",
        "status": "running",
        "features": ["AI Pattern Learning", "Generic Discrepancy Injection"],
    }


@router.get("/health")
async def health():
    """Liveness/readiness for cloud and load balancers."""
    return {"status": "ok"}
