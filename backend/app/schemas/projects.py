"""Project API schemas (FR-PROJ-001/002)."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, field_validator

from app.schemas._text import is_visually_blank, reject_control_characters


class ProjectCreate(BaseModel):
    name: str
    description: str = ""
    domain: str = ""
    objective: str = ""

    @field_validator("name", "description", "domain", "objective")
    @classmethod
    def text_must_be_storable(cls, value: str) -> str:
        """Every stored free-text field, not just the name: a control character in
        any of them fails the same INSERT and surfaces as a 500."""
        return reject_control_characters(value, field="Project text")

    @field_validator("name")
    @classmethod
    def name_must_not_be_blank(cls, value: str) -> str:
        stripped = value.strip()
        if stripped == "" or is_visually_blank(stripped):
            msg = "Project name must not be empty."
            raise ValueError(msg)
        return stripped


class ProjectRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    description: str
    domain: str
    objective: str
    created_at: datetime
    updated_at: datetime


class ProjectStats(BaseModel):
    document_count: int = 0
    chunk_count: int = 0
    vector_count: int = 0
    last_query_at: datetime | None = None
    average_answer_quality: float | None = None
    average_citation_accuracy: float | None = None
    average_latency_ms: float | None = None


class ProjectDetail(ProjectRead):
    stats: ProjectStats
