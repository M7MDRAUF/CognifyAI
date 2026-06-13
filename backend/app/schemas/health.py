"""Health endpoint response schema (SDD section 7.1)."""

from typing import Literal

from pydantic import BaseModel

DependencyStatus = Literal["ok", "error"]


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    postgres: DependencyStatus
    qdrant: DependencyStatus
    llm_provider: Literal["configured", "unconfigured"]
