"""Health endpoint reporting dependency readiness (SDD section 7.1)."""

from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from app.api.deps import HealthProbe, get_app_settings, get_postgres_probe, get_qdrant_probe
from app.core.config import Settings
from app.integrations.llm.router import LLMRouter
from app.schemas.health import DependencyStatus, HealthResponse

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
async def get_health(
    settings: Annotated[Settings, Depends(get_app_settings)],
    postgres_probe: Annotated[HealthProbe, Depends(get_postgres_probe)],
    qdrant_probe: Annotated[HealthProbe, Depends(get_qdrant_probe)],
) -> JSONResponse:
    postgres: DependencyStatus = "ok" if await postgres_probe() else "error"
    qdrant: DependencyStatus = "ok" if await qdrant_probe() else "error"
    # `LLMRouter(settings).is_live()` is a pure read over `settings` (no I/O, no cached client --
    # see `routes/llm.py`'s docstring), so building one here is free. Previously this checked only
    # the legacy `LLM_API_KEY` directly, which reported "unconfigured" while a per-provider key
    # still resolved and billed a vendor (see `registry.is_live`'s docstring).
    configured = LLMRouter(settings).is_live()
    body = HealthResponse(
        status="ok" if postgres == "ok" and qdrant == "ok" else "degraded",
        postgres=postgres,
        qdrant=qdrant,
        llm_provider="configured" if configured else "unconfigured",
    )
    status_code = 200 if body.status == "ok" else 503
    return JSONResponse(status_code=status_code, content=body.model_dump())
