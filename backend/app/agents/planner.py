"""Planner agent (FR-AGENT-001)."""

from app.agents.base import AgentResult, JsonAgentRunner
from app.agents.prompts import SAFETY_RULES
from app.integrations.llm.base import ModelRole
from app.schemas.agents import PlannerOutput

_SYSTEM = (
    "You are the planning agent for an evidence-based decision system. Given a user question, "
    "normalize it, break it into sub-questions, and produce a retrieval plan (search queries) "
    "and the kinds of evidence and risks to look for.\n" + SAFETY_RULES
)


class PlannerAgent:
    def __init__(self, runner: JsonAgentRunner) -> None:
        self._runner = runner

    async def run(self, question: str, domain: str, objective: str) -> AgentResult[PlannerOutput]:
        user = (
            f"Question: {question}\n"
            f"Project domain: {domain or '(unspecified)'}\n"
            f"Analysis objective: {objective or '(unspecified)'}\n\n"
            'Return JSON: {"normalized_question": str, "sub_questions": [str], '
            '"retrieval_plan": {"queries": [str], "semantic_top_k": int, "lexical_top_k": int}, '
            '"required_evidence": [str], "risk_focus": [str]}'
        )
        result = await self._runner.run(_SYSTEM, user, PlannerOutput, role=ModelRole.SMALL)
        if not result.output.retrieval_plan.queries:
            # Degenerate plan: fall back to the normalized question as the only query.
            result.output.retrieval_plan.queries = [result.output.normalized_question or question]
        return result
