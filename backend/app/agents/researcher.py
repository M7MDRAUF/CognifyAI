"""Research agent (FR-AGENT-003)."""

from collections.abc import Sequence

from app.agents.base import AgentResult, JsonAgentRunner
from app.agents.prompts import SAFETY_RULES, format_evidence, format_question
from app.integrations.llm.base import ModelRole
from app.schemas.agents import Finding, ResearchOutput
from app.services.retrieval_types import RetrievedChunk

_SYSTEM = (
    "You are the research agent. Synthesize the retrieved evidence into key findings grouped by "
    "theme, and list any contradictions between sources. Reference supporting chunk ids.\n"
    + SAFETY_RULES
)


class ResearchAgent:
    def __init__(self, runner: JsonAgentRunner) -> None:
        self._runner = runner

    async def run(
        self,
        normalized_question: str,
        evidence: Sequence[RetrievedChunk],
        *,
        role: ModelRole = ModelRole.STRONG,
    ) -> AgentResult[ResearchOutput]:
        user = (
            f"Question: {format_question(normalized_question)}\n\n"
            f"Evidence:\n{format_evidence(evidence)}\n\n"
            'Return JSON: {"key_findings": [{"statement": str, "theme": str, '
            '"supporting_chunk_ids": [uuid]}], "themes": [str], '
            '"contradictions": [{"description": str, "chunk_ids": [uuid]}]}'
        )
        result = await self._runner.run(_SYSTEM, user, ResearchOutput, role=role)
        result.output.key_findings = _drop_unknown_refs(result.output.key_findings, evidence)
        return result


def _drop_unknown_refs(
    findings: list[Finding], evidence: Sequence[RetrievedChunk]
) -> list[Finding]:
    known = {item.chunk_id for item in evidence}
    return [
        finding.model_copy(
            update={
                "supporting_chunk_ids": [
                    chunk_id for chunk_id in finding.supporting_chunk_ids if chunk_id in known
                ]
            }
        )
        for finding in findings
    ]
