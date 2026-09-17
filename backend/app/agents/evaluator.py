"""Evaluator agent (FR-AGENT-006)."""

from collections.abc import Sequence

from app.agents.base import AgentResult, JsonAgentRunner
from app.agents.prompts import SAFETY_RULES, format_evidence
from app.integrations.llm.base import ModelRole
from app.schemas.agents import CitationDraft, EvaluatorOutput
from app.services.retrieval_types import RetrievedChunk

_SYSTEM = (
    "You are the evaluation agent. Score the answer from 0.0 to 1.0 on answer relevance, "
    "faithfulness to the evidence, citation correctness, and context sufficiency, and estimate "
    "hallucination risk (0..1). Give a brief explanation.\n" + SAFETY_RULES
)


class EvaluatorAgent:
    def __init__(self, runner: JsonAgentRunner) -> None:
        self._runner = runner

    async def run(
        self,
        normalized_question: str,
        answer_markdown: str,
        citations: Sequence[CitationDraft],
        evidence: Sequence[RetrievedChunk],
        *,
        role: ModelRole = ModelRole.STRONG,
    ) -> AgentResult[EvaluatorOutput]:
        citation_keys = ", ".join(citation.citation_key for citation in citations) or "(none)"
        user = (
            f"Question: {normalized_question}\n\nAnswer:\n{answer_markdown}\n\n"
            f"Citations present: {citation_keys}\n\n"
            f"Evidence:\n{format_evidence(evidence)}\n\n"
            'Return JSON: {"answer_relevance": float, "faithfulness": float, '
            '"citation_accuracy": float, "context_sufficiency": float, '
            '"hallucination_risk": float, "explanation": str}'
        )
        return await self._runner.run(_SYSTEM, user, EvaluatorOutput, role=role)
