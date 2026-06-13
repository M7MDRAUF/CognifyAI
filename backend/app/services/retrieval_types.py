"""Shared retrieval value objects (FR-RET-003)."""

import uuid
from dataclasses import dataclass

from app.domain.enums import EvidenceSource

__all__ = ["EvidenceSource", "RetrievedChunk", "ScoredChunk"]


@dataclass(frozen=True)
class ScoredChunk:
    """A merged hybrid-retrieval candidate before hydration/reranking."""

    chunk_id: uuid.UUID
    semantic_score: float | None
    lexical_score: float | None
    hybrid_score: float
    source: EvidenceSource


@dataclass(frozen=True)
class RetrievedChunk:
    """A final, hydrated piece of evidence with text and citation metadata."""

    chunk_id: uuid.UUID
    document_id: uuid.UUID
    source_filename: str
    text: str
    page_number: int | None
    section_title: str | None
    semantic_score: float | None
    lexical_score: float | None
    hybrid_score: float
    rerank_score: float | None
    rank: int
    source: EvidenceSource
