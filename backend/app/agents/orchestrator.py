"""Agent orchestrator (SDD section 8.1).

Runs the agent sequence for one QueryRun, persists each AgentRun and the
retrieved evidence/citations/evaluation, emits workflow events, and applies a
single critic-driven retrieval expansion. The evaluator is allowed to fail
without voiding the answer (graceful degradation).
"""

import asyncio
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
from app.core.errors import CognifyError, LLMProviderError
from app.core.logging import bound_context, bounded_excerpt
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
    LLMCall,
    QueryRun,
    RetrievedEvidence,
)
from app.integrations.llm.base import ChatProvider, ModelRole, TokenUsage
from app.integrations.llm.profiles import CallSite, RoutingProfile, resolve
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
        # Held directly as well as through the retriever: the reranker's usage has to be read
        # after each retrieval round, and the retriever deliberately does not surface it.
        self._reranking = reranking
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
        # Every call site is mapped by the profile; there is no site left to fall back to
        # whatever (SDD 10.3.2). The planner and the reranker stay small in all three profiles.
        profile = _routing_profile(query_run)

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
            self._researcher.run(
                query_run.normalized_question,
                evidence,
                role=profile.role_for(CallSite.RESEARCHER),
            ),
        )

        await self._emitter.emit(EventType.CRITIC_STARTED, "Checking claim support.")
        critic = await self._step(
            AgentName.CRITIC,
            {"findings": len(research.key_findings)},
            self._critic.run(
                query_run.normalized_question,
                research.key_findings,
                evidence,
                role=profile.role_for(CallSite.CRITIC),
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
                role=profile.role_for(CallSite.RISK),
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
                role=profile.role_for(CallSite.FINAL_DECISION),
            ),
        )

        # Snapshot immediately: `_evaluate` below records its own AgentRun but does not
        # go through `_step`, so `self._last_provider`/`self._last_model` still hold the
        # final-decision agent's values here.
        decision_provider, decision_model = self._last_provider, self._last_model

        # N-006 / P2-T14: the answer is persisted **before** the artefacts derived from it.
        #
        # The previous order wrote citations, then the evaluation, and only then the answer and
        # the terminal status. Every await in between is a point where the run can be cancelled
        # or hit its deadline, and each one left the same shape behind: citations and an
        # evaluation attached to a run whose `answer_markdown` is NULL. The detail endpoint then
        # returns citations for an answer that does not exist, and the analytics eligibility
        # predicate -- which tests `answer_markdown IS NOT NULL` -- sees an evaluation row it is
        # supposed to be able to trust.
        #
        # Writing the answer first inverts the failure: an interrupted run can now be missing
        # its citations, which reads correctly as "it did not get that far", instead of having
        # derivatives of an answer nobody has.
        await self._persist_answer(query_run, decision, decision_provider, decision_model)

        citations = await self._persist_citations(query_run, decision, evidence)

        await self._emitter.emit(EventType.EVALUATION_STARTED, "Scoring the answer.")
        await self._evaluate(
            query_run, decision, citations, evidence, profile.role_for(CallSite.EVALUATOR)
        )

        await self._finish(query_run, started)

    async def _retrieve(self, query_run: QueryRun, plan: PlannerOutput) -> list[RetrievedChunk]:
        await self._emitter.emit(EventType.RETRIEVAL_STARTED, "Retrieving evidence.")
        await self._emitter.emit(EventType.RERANKING_STARTED, "Reranking candidates.")
        started = time.monotonic()
        mode = RetrievalMode(query_run.retrieval_mode)
        evidence = await self._retriever.retrieve(
            query_run.project_id, plan.retrieval_plan.queries, mode, query_run.normalized_question
        )
        # M-7: the reranker's call is made inside this step and its usage was discarded outright,
        # so a run's token estimate omitted one billed call per retrieval round.
        await self._meter_reranker(started)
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
        started = time.monotonic()
        extra = await self._retriever.retrieve(
            query_run.project_id, expansion_queries, mode, query_run.normalized_question
        )
        # The expansion round is a second billed reranker call. Counting only the first round is
        # how "seven agent rows for eight billed completions" happened (L-3).
        await self._meter_reranker(started)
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
        agent_run_id = await self._open_agent_run(AgentName.EVALUATOR, {})
        try:
            result = await self._evaluator.run(
                query_run.normalized_question,
                decision.answer_markdown,
                citations,
                evidence,
                role=role,
            )
        except CognifyError as exc:
            logger.warning("Evaluator failed; persisting answer without evaluation scores")
            await self._record_charged_failure(AgentName.EVALUATOR.value, exc, started)
            await self._close_agent_run(
                agent_run_id,
                started,
                status=AgentRunStatus.FAILED,
                error_message=exc.message,
                failure_excerpt=_failure_excerpt(exc),
                error_classification=type(exc).__name__,
            )
            return
        self._usage = _add_usage(self._usage, result.usage)
        # `_evaluate` records its own agent run rather than going through `_step`, so it has to
        # meter its own call too -- otherwise the one agent permitted to fail without voiding the
        # run is also the one whose spend goes unrecorded.
        await self._record_llm_call(
            AgentName.EVALUATOR.value,
            result.usage,
            started,
            provider=result.provider,
            model=result.model,
            rung=result.attempt_count,
        )
        await self._close_agent_run(
            agent_run_id,
            started,
            status=AgentRunStatus.COMPLETED,
            output_json=result.output.model_dump(mode="json"),
            provider=result.provider,
            model=result.model,
            attempt_count=result.attempt_count,
        )
        await self._persist_evaluation(query_run.id, result.output)

    async def _step[OutputT: BaseModel](
        self,
        agent_name: AgentName,
        input_json: dict[str, object],
        coro: Awaitable[AgentResult[OutputT]],
    ) -> OutputT:
        started = time.monotonic()
        agent_run_id = await self._open_agent_run(agent_name, input_json)
        # Bound around the await, not around the whole method: every log line the agent and the
        # provider adapter emit while this step runs -- including the ones from inside a retry --
        # carries the agent's name, and the binding is gone again before the next step starts.
        # `bound_context` resets in a `finally`, which is what keeps a cancelled step (deadline
        # expiry cancels the task, and `CancelledError` skips `except`) from leaking its name
        # onto whatever the worker logs next.
        with bound_context(agent_name=agent_name.value):
            try:
                result = await coro
            except asyncio.CancelledError:
                # Re-raised untouched, and **not** recorded as a failure. A cancelled step did
                # not fail: the run was stopped, and `jobs._mark_cancelled` owns that outcome.
                # Writing here would also mean awaiting a commit on a session that is already
                # unwinding. The RUNNING row committed above survives, which is the honest
                # record of a step that started and was stopped.
                raise
            except CognifyError as exc:
                await self._record_charged_failure(agent_name.value, exc, started)
                await self._close_agent_run(
                    agent_run_id,
                    started,
                    status=AgentRunStatus.FAILED,
                    error_message=exc.message,
                    failure_excerpt=_failure_excerpt(exc),
                    error_classification=type(exc).__name__,
                )
                raise
            except Exception as exc:
                # M-9: the handler used to catch `CognifyError` alone, so any other exception --
                # a `TypeError` from a vendor SDK, an `asyncpg` error, a bug in an agent --
                # left no row at all. The step is recorded, then the exception continues to
                # `run`'s catch-all, which is what decides the run's outcome.
                logger.exception("Agent step %s raised", agent_name.value)
                await self._close_agent_run(
                    agent_run_id,
                    started,
                    status=AgentRunStatus.FAILED,
                    error_message=UNEXPECTED_FAILURE_MESSAGE,
                    failure_excerpt=_failure_excerpt(exc),
                    error_classification=type(exc).__name__,
                )
                raise
        self._usage = _add_usage(self._usage, result.usage)
        self._last_provider, self._last_model = result.provider, result.model
        await self._record_llm_call(
            agent_name.value,
            result.usage,
            started,
            provider=result.provider,
            model=result.model,
            rung=result.attempt_count,
        )
        await self._close_agent_run(
            agent_run_id,
            started,
            status=AgentRunStatus.COMPLETED,
            output_json=result.output.model_dump(mode="json"),
            provider=result.provider,
            model=result.model,
            attempt_count=result.attempt_count,
        )
        return result.output

    async def _open_agent_run(
        self, agent_name: AgentName, input_json: dict[str, object]
    ) -> uuid.UUID:
        """Insert the row **before** the step is awaited, in RUNNING, with a true start time.

        The previous write path inserted one COMPLETED row after the step returned, with
        `started_at` and `completed_at` both stamped at that same instant -- so a step in flight
        was invisible, `PENDING` and `RUNNING` were declared and never written, and the only
        evidence that time had passed was `latency_ms`. Committing the open row means a crash,
        a deadline or a cancellation mid-step leaves a RUNNING row behind, which is exactly the
        record needed to tell "it never started" from "it started and never finished".
        """
        agent_run = AgentRun(
            id=new_uuid(),
            query_run_id=self._query_run_id,
            agent_name=agent_name,
            status=AgentRunStatus.RUNNING,
            input_json=input_json,
            output_json=None,
            attempt_count=1,
            started_at=utc_now(),
            completed_at=None,
            latency_ms=0,
        )
        await self._queries.add_agent_run(agent_run)
        await self._session.commit()
        return agent_run.id

    async def _close_agent_run(
        self,
        agent_run_id: uuid.UUID,
        started: float,
        *,
        status: AgentRunStatus,
        output_json: dict[str, object] | None = None,
        provider: str = "",
        model: str = "",
        attempt_count: int = 1,
        error_message: str | None = None,
        failure_excerpt: str | None = None,
        error_classification: str | None = None,
    ) -> None:
        """Resolve the open row in place. One row per attempted component, always."""
        agent_run = await self._queries.get_agent_run(agent_run_id)
        if agent_run is None:  # pragma: no cover - the row was committed moments ago
            return
        agent_run.status = status
        agent_run.output_json = output_json
        agent_run.attempt_count = attempt_count
        agent_run.error_message = error_message
        agent_run.failure_excerpt = failure_excerpt
        agent_run.error_classification = error_classification
        # "" (fake mode / no LLM involved in this step) must persist as NULL,
        # never as an empty string pretending to be a provider name.
        agent_run.llm_provider = provider or None
        agent_run.llm_model = model or None
        agent_run.completed_at = utc_now()
        agent_run.latency_ms = _elapsed_ms(started)
        await self._session.commit()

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
        """Open-and-close in one call, for the steps that do not go through `_step`."""
        agent_run_id = await self._open_agent_run(agent_name, input_json)
        await self._close_agent_run(
            agent_run_id,
            started,
            status=AgentRunStatus.COMPLETED,
            output_json=output_json,
            provider=provider,
            model=model,
        )

    async def _record_llm_call(
        self,
        component: str,
        usage: TokenUsage,
        started: float,
        *,
        provider: str,
        model: str,
        outcome: str = "success",
        failure_kind: str | None = None,
        rung: int = 1,
        attempt: int = 1,
    ) -> None:
        """Write one metering row (M-7, C-12).

        Skipped entirely when no provider answered -- a fake-mode step names no vendor, and a row
        claiming `provider=""` would be a spend record for a call that never happened. That is
        the opposite failure to the one this table exists to fix, and just as misleading.
        """
        if not provider:
            return
        await self._queries.add_llm_call(
            LLMCall(
                id=new_uuid(),
                query_run_id=self._query_run_id,
                component=component,
                provider=provider,
                model=model,
                rung=rung,
                attempt=attempt,
                outcome=outcome,
                failure_kind=failure_kind,
                prompt_tokens=usage.prompt_tokens,
                completion_tokens=usage.completion_tokens,
                latency_ms=_elapsed_ms(started),
                created_at=utc_now(),
            )
        )
        await self._session.commit()

    async def _meter_reranker(self, started: float) -> None:
        """Accumulate and record the reranker's own call for the round just completed."""
        usage = self._reranking.last_usage
        self._usage = _add_usage(self._usage, usage)
        await self._record_llm_call(
            "reranker",
            usage,
            started,
            provider=self._reranking.last_provider,
            model=self._reranking.last_model,
        )

    async def _record_charged_failure(
        self, component: str, exc: CognifyError, started: float
    ) -> None:
        """Meter a failure that the vendor still billed (L-12, N-002).

        Only an ``LLMProviderError`` can carry charged-attempt usage, and only when the response
        actually reported some -- ``charged_tokens is None`` means the vendor reported nothing,
        which is not the same as reporting zero and must not be recorded as a billed attempt.
        """
        if not isinstance(exc, LLMProviderError) or exc.charged_tokens is None:
            return
        await self._record_llm_call(
            component,
            TokenUsage(
                prompt_tokens=exc.prompt_tokens or 0,
                completion_tokens=exc.completion_tokens or 0,
            ),
            started,
            provider=exc.provider or "",
            model=exc.model or "",
            outcome="charged_failure",
            failure_kind=exc.kind.value,
        )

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

    async def _persist_answer(
        self,
        query_run: QueryRun,
        decision: FinalDecisionOutput,
        provider: str,
        model: str,
    ) -> None:
        """Durably write the answer and its provenance, while the run is still RUNNING.

        Split out of `_finish` so the answer lands before its derivatives (N-006). The status is
        deliberately **not** set here: the run is not complete until the evaluator has had its
        turn, and marking it complete early would make a cancelled run look successful.
        """
        query_run.answer_markdown = decision.answer_markdown
        # Denormalised headline for the dashboard/report service (SDD 5.3); the
        # per-agent rows on `agent_runs` remain the source of truth. "" -> NULL, same
        # rule as `_record_agent_run`.
        query_run.resolved_provider = provider or None
        query_run.resolved_model_name = model or None
        await self._session.commit()

    async def _finish(self, query_run: QueryRun, started: float) -> None:
        """Mark the run complete. The answer is already durable by this point."""
        query_run.status = QueryRunStatus.COMPLETED
        query_run.latency_ms = _elapsed_ms(started)
        query_run.token_usage_estimate = self._usage.total_tokens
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
        # L-12: `token_usage_estimate` had exactly one writer, `_finish`, which runs only on the
        # success path -- so every failed run recorded NULL, which reads as free. A run that
        # spent nothing still records 0 rather than NULL, because "no attempt was made" and
        # "we did not look" are different claims.
        target.token_usage_estimate = self._usage.total_tokens
        await self._session.commit()
        await self._emitter.emit(EventType.WORKFLOW_FAILED, message)


def _failure_excerpt(exc: BaseException) -> str:
    """A bounded, redacted excerpt of what actually went wrong (L-6).

    ``bounded_excerpt`` redacts first and truncates second, so a credential in a vendor body
    cannot be cut below the redactor's 20-character floor and survive. An ``LLMProviderError``
    carries a message already built to be user-safe; anything else contributes its own ``str``,
    which is the part a reader needs and the part that used to be discarded entirely.
    """
    return bounded_excerpt(f"{type(exc).__name__}: {exc}")


def _routing_profile(query_run: QueryRun) -> RoutingProfile:
    """The named profile this run routes by (C-16, SDD 10.3, ADR-005).

    Replaces the single ``_synthesis_role`` tier, which mapped one ``ModelRole`` onto the critic,
    the risk agent, the final-decision agent and the evaluator together -- so ``answer_model=fast``
    put all four on the small model while the SDD section its own comment cited put all four on
    the stronger one.

    ``query_runs.routing_profile`` is NULL for a row written before profiles existed, and
    ``answer_model`` is what such a row has, so the alias is what resolves it. A legacy run
    therefore keeps behaving exactly as it did, which is the point of keeping the alias.
    """
    return resolve(query_run.routing_profile, AnswerModel(query_run.answer_model))


def _elapsed_ms(started: float) -> int:
    return int((time.monotonic() - started) * 1000)


def _add_usage(total: TokenUsage, usage: TokenUsage) -> TokenUsage:
    return TokenUsage(
        prompt_tokens=total.prompt_tokens + usage.prompt_tokens,
        completion_tokens=total.completion_tokens + usage.completion_tokens,
    )
