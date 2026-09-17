"""Query API schemas (FR-CHAT-001/003)."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, field_validator

from app.domain.enums import (
    AgentName,
    AgentRunStatus,
    AnswerModel,
    QueryRunStatus,
    ResponseStyle,
    RetrievalMode,
)


class QueryCreate(BaseModel):
    question: str
    retrieval_mode: RetrievalMode = RetrievalMode.HYBRID
    response_style: ResponseStyle = ResponseStyle.DETAILED
    answer_model: AnswerModel = AnswerModel.POWERFUL

    @field_validator("question")
    @classmethod
    def question_must_not_be_blank(cls, value: str) -> str:
        stripped = value.strip()
        if stripped == "":
            msg = "Question must not be empty."
            raise ValueError(msg)
        return stripped


class QueryRunRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    project_id: uuid.UUID
    question: str
    normalized_question: str
    retrieval_mode: RetrievalMode
    response_style: ResponseStyle
    answer_model: AnswerModel
    status: QueryRunStatus
    answer_markdown: str | None
    error_message: str | None
    latency_ms: int
    resolved_provider: str | None = None
    resolved_model_name: str | None = None
    created_at: datetime


class CitationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    citation_key: str
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    source_filename: str
    snippet: str
    page_number: int | None
    relevance_score: float


class AgentRunRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    agent_name: AgentName
    status: AgentRunStatus
    latency_ms: int | None
    error_message: str | None
    llm_provider: str | None = None
    llm_model: str | None = None


class EvaluationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    answer_relevance: float
    faithfulness: float
    citation_accuracy: float
    context_sufficiency: float
    hallucination_risk: float
    explanation: str


class QueryRunDetail(QueryRunRead):
    citations: list[CitationRead] = []
    agent_runs: list[AgentRunRead] = []
    evaluation: EvaluationRead | None = None
