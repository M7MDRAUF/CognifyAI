"""Agent input/output schemas (SDD section 8, FR-AGENT-001..007).

Every agent returns JSON matching one of these models. Fields use explicit
nested models — never free-form dicts — so validation is meaningful and the
whole layer stays free of ``Any``.
"""

import uuid

from pydantic import BaseModel, Field

from app.domain.enums import RiskCategory, RiskLevel
from app.schemas.common import Score


# --- Planner (FR-AGENT-001) ---
class RetrievalPlan(BaseModel):
    # May be empty; the planner agent backfills the normalized question as a
    # fallback query so retrieval always has at least one query to run.
    #
    # Bounded like `PlannerOutput.sub_questions` below, and for a reason the sibling field does
    # not have: `RetrieverAgent.retrieve` iterates every entry, and each one costs a billed
    # embedding call plus a Qdrant search plus a hydration SELECT. Unbounded, the retrieval
    # fan-out of an accepted run is decided by model output rather than by anything in source.
    queries: list[str] = Field(default_factory=list[str], max_length=8)
    semantic_top_k: int = 30
    lexical_top_k: int = 30


class PlannerOutput(BaseModel):
    normalized_question: str
    sub_questions: list[str] = Field(default_factory=list[str], max_length=8)
    retrieval_plan: RetrievalPlan
    required_evidence: list[str] = Field(default_factory=list[str])
    risk_focus: list[str] = Field(default_factory=list[str])


# --- Researcher (FR-AGENT-003) ---
class Finding(BaseModel):
    statement: str
    theme: str = ""
    supporting_chunk_ids: list[uuid.UUID] = Field(default_factory=list[uuid.UUID])


class Contradiction(BaseModel):
    description: str
    chunk_ids: list[uuid.UUID] = Field(default_factory=list[uuid.UUID])


class ResearchOutput(BaseModel):
    key_findings: list[Finding] = Field(default_factory=list["Finding"])
    themes: list[str] = Field(default_factory=list[str])
    contradictions: list[Contradiction] = Field(default_factory=list["Contradiction"])


# --- Critic (FR-AGENT-004) ---
class ClaimCheck(BaseModel):
    claim: str
    chunk_ids: list[uuid.UUID] = Field(default_factory=list[uuid.UUID])


class CriticOutput(BaseModel):
    supported_claims: list[ClaimCheck] = Field(default_factory=list["ClaimCheck"])
    unsupported_claims: list[str] = Field(default_factory=list[str])
    hallucination_risk: Score = 0.0
    needs_more_retrieval: bool = False
    # Bounded for the same reason as `RetrievalPlan.queries`: these drive the second retrieval
    # round (`Orchestrator._expand`) through the same per-query embedding call.
    expansion_queries: list[str] = Field(default_factory=list[str], max_length=8)


# --- Risk (FR-AGENT-005) ---
class RiskItem(BaseModel):
    category: RiskCategory
    description: str
    severity: RiskLevel
    likelihood: RiskLevel
    mitigation: str = ""


class RiskOutput(BaseModel):
    risks: list[RiskItem] = Field(default_factory=list["RiskItem"])


# --- Final Decision (FR-AGENT-007) ---
class CitationDraft(BaseModel):
    citation_key: str
    chunk_id: uuid.UUID
    snippet: str = ""


class FinalDecisionOutput(BaseModel):
    recommendation: str
    answer_markdown: str
    citations: list[CitationDraft] = Field(default_factory=list["CitationDraft"])
    contradictory_evidence: list[str] = Field(default_factory=list[str])
    uncertainty: str = ""
    next_steps: list[str] = Field(default_factory=list[str])


# --- Evaluator (FR-AGENT-006) ---
class EvaluatorOutput(BaseModel):
    answer_relevance: Score
    faithfulness: Score
    citation_accuracy: Score
    context_sufficiency: Score
    hallucination_risk: Score
    explanation: str = ""
