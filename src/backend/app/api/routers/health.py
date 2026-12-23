"""Health routes."""

from datetime import datetime, timezone

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.schemas.common import HealthResponse
from app.services.readiness import check_readiness


router = APIRouter()


@router.get("/health", response_model=HealthResponse)
async def health_check() -> HealthResponse:
    """Simple health check endpoint."""

    return HealthResponse(
        status="ok",
        service="helmos-agent-gateway",
        timestamp=datetime.now(timezone.utc),
    )


@router.get("/ready")
async def readiness_check(request: Request) -> JSONResponse:
    """Report readiness of the databases and selected completion transport."""

    checker = getattr(request.app.state, "readiness_checker", check_readiness)
    result = await checker(
        database=request.app.state.database,
        registry_database=request.app.state.registry_database,
        settings=request.app.state.settings,
    )
    return JSONResponse(result, status_code=200 if result["status"] == "ready" else 503)
