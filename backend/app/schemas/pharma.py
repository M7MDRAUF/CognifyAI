"""Pydantic contracts of the pharmaceutical manufacturing profile (PDP3-T02).

The **agent outputs** (``PharmaPlannerOutput`` to ``PharmaDecisionOutput``) follow
``app.schemas.agents``: unknown keys are ignored and over-long model text is clamped rather than
rejected, because a rejection spends repair calls. Chunk ids appear only in list fields, never in
prose (AUD-03, AUD-05).

The API inputs and the read models are defined in ``app.schemas.pharma_api``, which imports no
agent schema so that ``app.schemas.queries`` can use them (DV-PH-14, DV-PH-16), and re-exported
here unchanged; importers of either kind may keep importing from this module.
"""

import logging
import uuid
from typing import cast

from pydantic import BaseModel, Field, field_validator

from app.domain.enums import RiskLevel
from app.pharma.enums import PharmaRiskCategory
from app.schemas.agents import MAX_AGENT_LIST_ITEMS, CitationDraft
from app.schemas.pharma_api import (
    EQUIPMENT_ID_PATTERN,
    MAX_EXCERPT_LENGTH,
    MAX_FILTER_VALUE_LENGTH,
    MAX_FILTER_VALUES,
    MAX_INCIDENT_FIELD_LENGTH,
    MAX_INCIDENT_LABEL_LENGTH,
    MAX_INCIDENT_SUMMARY_LENGTH,
    RESPONSE_SECTION_FIELDS,
    UNKNOWN,
    ConflictRead,
    ConflictsSection,
    ControlledDocumentRead,
    EscalationReason,
    EvidenceAnchor,
    EvidenceItem,
    ExcludedEvidenceRead,
    HumanEscalationRead,
    IncidentInput,
    PharmaFilters,
    PharmaQueryInput,
    PharmaResponse,
    PharmaRunRead,
    PolicyNotice,
    RelevantProcedure,
    RiskFlag,
)

logger = logging.getLogger(__name__)

__all__ = [
    "EQUIPMENT_ID_PATTERN",
    "MAX_EXCERPT_LENGTH",
    "MAX_FILTER_VALUES",
    "MAX_FILTER_VALUE_LENGTH",
    "MAX_INCIDENT_FIELD_LENGTH",
    "MAX_INCIDENT_LABEL_LENGTH",
    "MAX_INCIDENT_SUMMARY_LENGTH",
    "MAX_PHARMA_AGENT_TEXT",
    "RESPONSE_SECTION_FIELDS",
    "UNKNOWN",
    "ConflictRead",
    "ConflictsSection",
    "ControlledDocumentRead",
    "EscalationReason",
    "EvidenceAnchor",
    "EvidenceItem",
    "ExcludedEvidenceRead",
    "HumanEscalationRead",
    "IncidentInput",
    "PharmaCriticOutput",
    "PharmaDecisionOutput",
    "PharmaFilters",
    "PharmaPlannerOutput",
    "PharmaQueryInput",
    "PharmaResponse",
    "PharmaRiskFlagDraft",
    "PharmaRiskOutput",
    "PharmaRunRead",
    "PolicyNotice",
    "RelevantProcedure",
    "RiskFlag",
]

# Agent text items are sentences, not documents; the same reasoning as MAX_FINDING_STATEMENT_LENGTH.
MAX_PHARMA_AGENT_TEXT = 2_000


# --- Agent outputs ------------------------------------------------------------------------------


def _clamp_text(value: object, limit: int, field: str) -> object:
    """Truncate an over-long model string instead of rejecting it, for the reason
    ``app.schemas.agents`` gives: a rejection spends a repair call and a strict retry, then fails
    the run. Kept here rather than imported, so that module's private helpers stay private."""
    if not isinstance(value, str) or len(value) <= limit:
        return value
    logger.warning(
        "Clamped agent output field %r from %d to %d characters", field, len(value), limit
    )
    return value[:limit]


def _clamp_items(value: object, limit: int, field: str) -> object:
    if not isinstance(value, list):
        return value
    items = cast("list[object]", value)
    if len(items) <= limit:
        return items
    logger.warning("Clamped agent output field %r from %d to %d items", field, len(items), limit)
    return items[:limit]


def _clamp_text_items(value: object, field: str) -> object:
    clamped = _clamp_items(value, MAX_AGENT_LIST_ITEMS, field)
    if isinstance(clamped, list):
        items = cast("list[object]", clamped)
        return [_clamp_text(item, MAX_PHARMA_AGENT_TEXT, field) for item in items]
    return clamped


class PharmaPlannerOutput(BaseModel):
    """REQ-AGT-01: the planner decomposes the question and lists missing facts and escalation
    considerations. It sees no evidence and gets no evidence rule (AUD-04)."""

    normalized_question: str = ""
    sub_questions: list[str] = Field(default_factory=list[str], max_length=MAX_AGENT_LIST_ITEMS)
    search_queries: list[str] = Field(default_factory=list[str], max_length=MAX_AGENT_LIST_ITEMS)
    missing_facts: list[str] = Field(default_factory=list[str], max_length=MAX_AGENT_LIST_ITEMS)
    escalation_considerations: list[str] = Field(
        default_factory=list[str], max_length=MAX_AGENT_LIST_ITEMS
    )

    @field_validator("normalized_question", mode="before")
    @classmethod
    def _clamp_question(cls, value: object) -> object:
        return _clamp_text(value, MAX_PHARMA_AGENT_TEXT, "PharmaPlannerOutput.normalized_question")

    @field_validator(
        "sub_questions",
        "search_queries",
        "missing_facts",
        "escalation_considerations",
        mode="before",
    )
    @classmethod
    def _clamp_lists(cls, value: object) -> object:
        return _clamp_text_items(value, "PharmaPlannerOutput list")


class PharmaCriticOutput(BaseModel):
    """REQ-AGT-03: unsupported claims, wrong-version use, missing prerequisites, citation errors."""

    unsupported_claims: list[str] = Field(
        default_factory=list[str], max_length=MAX_AGENT_LIST_ITEMS
    )
    wrong_version_use: list[str] = Field(default_factory=list[str], max_length=MAX_AGENT_LIST_ITEMS)
    missing_prerequisites: list[str] = Field(
        default_factory=list[str], max_length=MAX_AGENT_LIST_ITEMS
    )
    citation_errors: list[str] = Field(default_factory=list[str], max_length=MAX_AGENT_LIST_ITEMS)
    needs_more_retrieval: bool = False
    expansion_queries: list[str] = Field(default_factory=list[str], max_length=MAX_AGENT_LIST_ITEMS)

    @field_validator(
        "unsupported_claims",
        "wrong_version_use",
        "missing_prerequisites",
        "citation_errors",
        "expansion_queries",
        mode="before",
    )
    @classmethod
    def _clamp_lists(cls, value: object) -> object:
        return _clamp_text_items(value, "PharmaCriticOutput list")


class PharmaRiskFlagDraft(BaseModel):
    category: PharmaRiskCategory
    severity: RiskLevel
    description: str
    chunk_ids: list[uuid.UUID] = Field(default_factory=list[uuid.UUID], max_length=16)

    @field_validator("description", mode="before")
    @classmethod
    def _clamp_description(cls, value: object) -> object:
        return _clamp_text(value, MAX_PHARMA_AGENT_TEXT, "PharmaRiskFlagDraft.description")

    @field_validator("chunk_ids", mode="before")
    @classmethod
    def _clamp_refs(cls, value: object) -> object:
        return _clamp_items(value, 16, "PharmaRiskFlagDraft.chunk_ids")


class PharmaRiskOutput(BaseModel):
    """REQ-AGT-04: flags with a category, a severity and their supporting chunk ids in a field."""

    flags: list[PharmaRiskFlagDraft] = Field(default_factory=list[PharmaRiskFlagDraft])

    @field_validator("flags", mode="before")
    @classmethod
    def _clamp_flags(cls, value: object) -> object:
        return _clamp_items(value, MAX_AGENT_LIST_ITEMS, "PharmaRiskOutput.flags")


class PharmaDecisionOutput(BaseModel):
    """REQ-AGT-05: the response's model-written parts as structured fields. Prose cites passages by
    their citation key (``[E1]``); chunk ids appear only in ``citations``."""

    summary: str = ""
    procedure_points: list[str] = Field(default_factory=list[str], max_length=MAX_AGENT_LIST_ITEMS)
    missing_information: list[str] = Field(
        default_factory=list[str], max_length=MAX_AGENT_LIST_ITEMS
    )
    investigation_questions: list[str] = Field(
        default_factory=list[str], max_length=MAX_AGENT_LIST_ITEMS
    )
    uncertainty: list[str] = Field(default_factory=list[str], max_length=MAX_AGENT_LIST_ITEMS)
    citations: list[CitationDraft] = Field(default_factory=list[CitationDraft])

    @field_validator("summary", mode="before")
    @classmethod
    def _clamp_summary(cls, value: object) -> object:
        return _clamp_text(value, MAX_PHARMA_AGENT_TEXT, "PharmaDecisionOutput.summary")

    @field_validator(
        "procedure_points",
        "missing_information",
        "investigation_questions",
        "uncertainty",
        mode="before",
    )
    @classmethod
    def _clamp_lists(cls, value: object) -> object:
        return _clamp_text_items(value, "PharmaDecisionOutput list")
