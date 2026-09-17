"""Agent orchestrator (SDD section 8.1).

Runs the agent sequence for one QueryRun, persists each AgentRun and the
retrieved evidence/citations/evaluation, emits workflow events, and applies a
single critic-driven retrieval expansion. The evaluator is allowed to fail
without voiding the answer (graceful degradation).
"""

import logging
import time
import uuid
from collections.abc import Awaitable, Sequence

from pydantic import BaseModel

from app.agents.base import AgentResult, JsonAgentRunner
from app.agents.critic import CriticAgent
from app.agents.evaluator import EvaluatorAgent
from app.agents.final_decision import FinalDecisionAgent
from app.agents.planner import PlannerAgent
from app.agents.researcher import ResearchAgent
from app.agents.retriever import RetrieverAgent
from app.agents.risk import RiskAgent
from app.core.errors import CognifyError
from app.domain.enums import (
    AgentName,
    AgentRunStatus,
    AnswerModel,
    EventType,
    QueryRunStatus,
    ResponseStyle,
    RetrievalMode,
)
from app.domain.models import (
    AgentRun,
    Citation,
    EvaluationResult,
    QueryRun,
    RetrievedEvidence,
)
from app.integrations.llm.base import ChatProvider, ModelRole, TokenUsage
from app.repositories.query_repository import QueryRepository
from app.schemas.agents import (
    CitationDraft,
    EvaluatorOutput,
    FinalDecisionOutput,
    PlannerOutput,
)
from app.services.citation_service import validate_citations
from app.services.event_bus import TERMINAL_QUERY_RUN_STATUSES
from app.services.event_emitter import EventEmitter
from app.services.interfaces import SupportsCommit
from app.services.reranking_service import RerankingService
from app.services.retrieval_service import RetrievalService
from app.services.retrieval_types import RetrievedChunk
from app.utils.ids import new_uuid
from app.utils.time import utc_now

logger = logging.getLogger(__name__)

# Shared with `workers.jobs`, which writes the same outcome for a failure raised before
# `Orchestrator.run` is ever entered; one message, so the two paths are indistinguishable
# to a user who only ever sees the row.
UNEXPECTED_FAILURE_MESSAGE = "The analysis workflow failed unexpectedly."


class Orchestrator:
    def __init__(
        self,
        session: SupportsCommit,
        queries: QueryRepository,
        emitter: EventEmitter,
        provider: ChatProvider,
        retrieval: RetrievalService,
        reranking: RerankingService,
    ) -> None:
        self._session = session
        self._queries = queries
        self._emitter = emitter
        self._planner = PlannerAgent(JsonAgentRunner(provider, "planner"))
        self._retriever = RetrieverAgent(retrieval, reranking)
        self._researcher = ResearchAgent(JsonAgentRunner(provider, "researcher"))
        self._critic = CriticAgent(JsonAgentRunner(provider, "critic"))
        self._risk = RiskAgent(JsonAgentRunner(provider, "risk"))
        self._final = FinalDecisionAgent(JsonAgentRunner(provider, "final_decision"))
        self._evaluator = EvaluatorAgent(JsonAgentRunner(provider, "evaluator"))
        self._usage = TokenUsage()
        self._query_run_id = uuid.UUID(int=0)
        # Provider/model of the most recently completed `_step` rung. Snapshotted right
        # after the final-decision step (see `_run_workflow`) so `_finish` can copy the
        # decision agent's provenance onto `query_runs` without threading it through
        # `FinalDecisionOutput`.
        self._last_provider = ""
        self._last_model = ""

    async def run(self, query_run: QueryRun, domain: str, objective: str) -> None:
        self._query_run_id = query_run.id
        started = time.monotonic()
        try:
            await self._run_workflow(query_run, domain, objective, started)
        except CognifyError as exc:
            await self._fail(query_run, exc.message, started)
        except Exception:
            logger.exception("Workflow crashed")
            await self._fail(query_run, UNEXPECTED_FAILURE_MESSAGE, started)

    async def _run_workflow(
        self, query_run: QueryRun, domain: str, objective: str, started: float
    ) -> None:
        # The planner and reranker always stay on the small model; only the
        # synthesis agents honour the caller's per-query choice (SDD 10.3).
        synthesis_role = _synthesis_role(query_run)

        await self._emitter.emit(EventType.PLANNING_STARTED, "Planning the analysis.")
        plan = await self._step(
            AgentName.PLANNER,
            {"question": query_run.question},
            self._planner.run(query_run.question, domain, objective),
        )
        query_run.normalized_question = plan.normalized_question or query_run.question

        evidence = await self._retrieve(query_run, plan)

        await self._emitter.emit(EventType.RESEARCH_STARTED, "Synthesizing evidence.")
        research = await self._step(
            AgentName.RESEARCHER,
            {"normalized_question": query_run.normalized_question},
            self._researcher.run(query_run.normalized_question, evidence, role=synthesis_role),
        )

        await self._emitter.emit(EventType.CRITIC_STARTED, "Checking claim support.")
        critic = await self._step(
            AgentName.CRITIC,
            {"findings": len(research.key_findings)},
            self._critic.run(
                query_run.normalized_question,
                research.key_findings,
                evidence,
                role=synthesis_role,
            ),
        )

        if critic.needs_more_retrieval and critic.expansion_queries:
            evidence = await self._expand(query_run, critic.expansion_queries, evidence)

        await self._emitter.emit(EventType.RISK_STARTED, "Assessing risks.")
        risk = await self._step(
            AgentName.RISK,
            {"risk_focus": list(plan.risk_focus)},
            self._risk.run(
                query_run.normalized_question,
                research.key_findings,
                plan.risk_focus,
                role=synthesis_role,
            ),
        )

        await self._emitter.emit(EventType.ANSWER_STARTED, "Composing the decision.")
        response_style = ResponseStyle(query_run.response_style)
        decision = await self._step(
            AgentName.FINAL_DECISION,
            {"response_style": response_style.value, "answer_model": query_run.answer_model.value},
            self._final.run(
                query_run.normalized_question,
                response_style,
                research.key_findings,
                critic,
                risk,
                evidence,
                role=synthesis_role,
            ),
        )

        # Snapshot immediately: `_evaluate` below records its own AgentRun but does not
        # go through `_step`, so `self._last_provider`/`self._last_model` still hold the
        # final-decision agent's values here.
        decision_provider, decision_model = self._last_provider, self._last_model

        citations = await self._persist_citations(query_run, decision, evidence)

        await self._emitter.emit(EventType.EVALUATION_STARTED, "Scoring the answer.")
        await self._evaluate(query_run, decision, citations, evidence, synthesis_role)

        await self._finish(query_run, decision, started, decision_provider, decision_model)

    async def _retrieve(self, query_run: QueryRun, plan: PlannerOutput) -> list[RetrievedChunk]:
        await self._emitter.emit(EventType.RETRIEVAL_STARTED, "Retrieving evidence.")
        await self._emitter.emit(EventType.RERANKING_STARTED, "Reranking candidates.")
        started = time.monotonic()
        mode = RetrievalMode(query_run.retrieval_mode)
        evidence = await self._retriever.retrieve(
            query_run.project_id, plan.retrieval_plan.queries, mode, query_run.normalized_question
        )
        await self._record_agent_run(
            AgentName.RETRIEVER,
            {"queries": list(plan.retrieval_plan.queries)},
            {"retrieved": len(evidence)},
            started,
        )
        await self._persist_evidence(query_run.id, evidence)
        await self._emitter.emit(
            EventType.RETRIEVAL_COMPLETED, "Evidence selected.", payload={"count": len(evidence)}
        )
        return evidence

    async def _expand(
        self,
        query_run: QueryRun,
        expansion_queries: Sequence[str],
        evidence: Sequence[RetrievedChunk],
    ) -> list[RetrievedChunk]:
        await self._emitter.emit(
            EventType.RETRIEVAL_STARTED, "Expanding retrieval per critic feedback."
        )
        mode = RetrievalMode(query_run.retrieval_mode)
        extra = await self._retriever.retrieve(
            query_run.project_id, expansion_queries, mode, query_run.normalized_question
        )
        pooled: dict[uuid.UUID, RetrievedChunk] = {item.chunk_id: item for item in evidence}
        for item in extra:
            pooled.setdefault(item.chunk_id, item)
        await self._persist_evidence(query_run.id, extra)
        return list(pooled.values())

    async def _evaluate(
        self,
        query_run: QueryRun,
        decision: FinalDecisionOutput,
        citations: Sequence[CitationDraft],
        evidence: Sequence[RetrievedChunk],
        role: ModelRole,
    ) -> None:
        started = time.monotonic()
        try:
            result = await self._evaluator.run(
                query_run.normalized_question,
                decision.answer_markdown,
                citations,
                evidence,
                role=role,
            )
        except CognifyError:
            logger.warning("Evaluator failed; persisting answer without evaluation scores")
            await self._record_failed_agent_run(AgentName.EVALUATOR, started)
            return
        self._usage = _add_usage(self._usage, result.usage)
        await self._record_agent_run(
            AgentName.EVALUATOR,
            {},
            result.output.model_dump(mode="json"),
            started,
            provider=result.provider,
            model=result.model,
        )
        await self._persist_evaluation(query_run.id, result.output)

    async def _step[OutputT: BaseModel](
        self,
        agent_name: AgentName,
        input_json: dict[str, object],
        coro: Awaitable[AgentResult[OutputT]],
    ) -> OutputT:
        started = time.monotonic()
        try:
            result = await coro
        except CognifyError:
            await self._record_failed_agent_run(agent_name, started)
            raise
        self._usage = _add_usage(self._usage, result.usage)
        self._last_provider, self._last_model = result.provider, result.model
        await self._record_agent_run(
            agent_name,
            input_json,
            result.output.model_dump(mode="json"),
            started,
            provider=result.provider,
            model=result.model,
        )
        return result.output

    async def _record_agent_run(
        self,
        agent_name: AgentName,
        input_json: dict[str, object],
        output_json: dict[str, object],
        started: float,
        *,
        provider: str = "",
        model: str = "",
    ) -> None:
        now = utc_now()
        await self._queries.add_agent_run(
            AgentRun(
                id=new_uuid(),
                query_run_id=self._query_run_id,
                agent_name=agent_name,
                status=AgentRunStatus.COMPLETED,
                input_json=input_json,
                output_json=output_json,
                # "" (fake mode / no LLM involved in this step) must persist as NULL,
                # never as an empty string pretending to be a provider name.
                llm_provider=provider or None,
                llm_model=model or None,
                started_at=now,
                completed_at=now,
                latency_ms=_elapsed_ms(started),
            )
        )
        await self._session.commit()

    async def _record_failed_agent_run(self, agent_name: AgentName, started: float) -> None:
        now = utc_now()
        await self._queries.add_agent_run(
            AgentRun(
                id=new_uuid(),
                query_run_id=self._query_run_id,
                agent_name=agent_name,
                status=AgentRunStatus.FAILED,
                input_json={},
                output_json=None,
                error_message="Agent step failed.",
                started_at=now,
                completed_at=now,
                latency_ms=_elapsed_ms(started),
            )
        )
        await self._session.commit()

    async def _persist_evidence(
        self, query_run_id: uuid.UUID, evidence: Sequence[RetrievedChunk]
    ) -> None:
        now = utc_now()
        rows = [
            RetrievedEvidence(
                id=new_uuid(),
                query_run_id=query_run_id,
                chunk_id=item.chunk_id,
                source=item.source,
                semantic_score=item.semantic_score,
                lexical_score=item.lexical_score,
                hybrid_score=item.hybrid_score,
                rerank_score=item.rerank_score,
                rank=item.rank,
                selected_for_context=True,
                created_at=now,
            )
            for item in evidence
        ]
        await self._queries.add_evidence(rows)
        await self._session.commit()

    async def _persist_citations(
        self,
        query_run: QueryRun,
        decision: FinalDecisionOutput,
        evidence: Sequence[RetrievedChunk],
    ) -> list[CitationDraft]:
        valid = validate_citations(decision.citations, evidence)
        now = utc_now()
        by_chunk = {item.chunk_id: item for item in evidence}
        rows = [
            Citation(
                id=new_uuid(),
                query_run_id=query_run.id,
                chunk_id=draft.chunk_id,
                document_id=by_chunk[draft.chunk_id].document_id,
                citation_key=draft.citation_key,
                snippet=draft.snippet,
                source_filename=by_chunk[draft.chunk_id].source_filename,
                page_number=by_chunk[draft.chunk_id].page_number,
                relevance_score=(
                    by_chunk[draft.chunk_id].rerank_score or by_chunk[draft.chunk_id].hybrid_score
                ),
                created_at=now,
            )
            for draft in valid
        ]
        await self._queries.add_citations(rows)
        await self._session.commit()
        return valid

    async def _persist_evaluation(
        self, query_run_id: uuid.UUID, evaluation: EvaluatorOutput
    ) -> None:
        await self._queries.add_evaluation(
            EvaluationResult(
                id=new_uuid(),
                query_run_id=query_run_id,
                answer_relevance=evaluation.answer_relevance,
                faithfulness=evaluation.faithfulness,
                citation_accuracy=evaluation.citation_accuracy,
                context_sufficiency=evaluation.context_sufficiency,
                hallucination_risk=evaluation.hallucination_risk,
                explanation=evaluation.explanation,
                created_at=utc_now(),
            )
        )
        await self._session.commit()

    async def _finish(
        self,
        query_run: QueryRun,
        decision: FinalDecisionOutput,
        started: float,
        provider: str = "",
        model: str = "",
    ) -> None:
        query_run.answer_markdown = decision.answer_markdown
        query_run.status = QueryRunStatus.COMPLETED
        query_run.latency_ms = _elapsed_ms(started)
        query_run.token_usage_estimate = self._usage.total_tokens
        # Denormalised headline for the dashboard/report service (SDD phase 3.5); the
        # per-agent rows on `agent_runs` remain the source of truth. "" -> NULL, same
        # rule as `_record_agent_run`.
        query_run.resolved_provider = provider or None
        query_run.resolved_model_name = model or None
        await self._session.commit()
        await self._emitter.emit(EventType.ANSWER_COMPLETED, "Analysis complete.")

    async def _fail(self, query_run: QueryRun, message: str, started: float) -> None:
        await self._session.rollback()
        refreshed = await self._queries.get(query_run.id)
        target = refreshed if refreshed is not None else query_run
        if target.status in TERMINAL_QUERY_RUN_STATUSES:
            # A committed terminal status is final, for every writer -- not just for
            # `jobs._mark_cancelled`, which is where this guard first landed. `_finish` commits
            # `COMPLETED` and only *then* awaits `emit(ANSWER_COMPLETED)`; an ordinary exception
            # on that trailing INSERT (or a `CancelledError` replaced by a rollback error while
            # it unwinds) arrives here with the run already durably completed. Relabelling it
            # would falsify the audit trail and hide an answer that is already persisted behind
            # the UI's error alert.
            logger.warning(
                "Not marking query run %s failed: already %s", target.id, target.status.value
            )
            return
        target.status = QueryRunStatus.FAILED
        target.error_message = message
        target.latency_ms = _elapsed_ms(started)
        await self._session.commit()
        await self._emitter.emit(EventType.WORKFLOW_FAILED, message)


def _synthesis_role(query_run: QueryRun) -> ModelRole:
    """Map the per-query answer model choice onto a provider model role."""
    if AnswerModel(query_run.answer_model) is AnswerModel.FAST:
        return ModelRole.SMALL
    return ModelRole.STRONG


def _elapsed_ms(started: float) -> int:
    return int((time.monotonic() - started) * 1000)


def _add_usage(total: TokenUsage, usage: TokenUsage) -> TokenUsage:
    return TokenUsage(
        prompt_tokens=total.prompt_tokens + usage.prompt_tokens,
        completion_tokens=total.completion_tokens + usage.completion_tokens,
    )
