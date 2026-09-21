"""Markdown decision-report generation (PRD section 8.8).

Composes the persisted query result — answer, citations, evaluation, agent
trace, and the risk/contradiction detail from the agents' stored output — into
a single Markdown document with all ten required sections.
"""

import uuid
from collections.abc import Sequence

from pydantic import BaseModel, ValidationError

from app.core.errors import ConflictError, QueryRunNotFoundError, ReportNotFoundError
from app.domain.enums import AgentName, QueryRunStatus
from app.domain.models import AgentRun, Citation, EvaluationResult, QueryRun, Report
from app.repositories.query_repository import QueryRepository
from app.repositories.report_repository import ReportRepository
from app.schemas.agents import FinalDecisionOutput, RiskOutput
from app.services.interfaces import SupportsCommit
from app.utils.ids import new_uuid
from app.utils.time import utc_now


class ReportService:
    def __init__(
        self,
        session: SupportsCommit,
        queries: QueryRepository,
        reports: ReportRepository,
    ) -> None:
        self._session = session
        self._queries = queries
        self._reports = reports

    async def generate(self, query_run_id: uuid.UUID) -> Report:
        query_run = await self._queries.get(query_run_id)
        if query_run is None:
            raise QueryRunNotFoundError(f"Query run {query_run_id} does not exist.")
        if query_run.status is not QueryRunStatus.COMPLETED:
            raise ConflictError("A report can only be generated for a completed query.")
        citations = await self._queries.list_citations(query_run_id)
        agent_runs = await self._queries.list_agent_runs(query_run_id)
        evaluation = await self._queries.get_evaluation(query_run_id)
        markdown = render_report_markdown(query_run, citations, agent_runs, evaluation)
        report = Report(
            id=new_uuid(),
            query_run_id=query_run_id,
            title=_title(query_run),
            markdown_content=markdown,
            created_at=utc_now(),
        )
        await self._reports.add(report)
        await self._session.commit()
        return report

    async def get(self, report_id: uuid.UUID) -> Report:
        report = await self._reports.get(report_id)
        if report is None:
            raise ReportNotFoundError(f"Report {report_id} does not exist.")
        return report


def _title(query_run: QueryRun) -> str:
    question = query_run.normalized_question or query_run.question
    return f"Decision Report: {question[:120]}"


def render_report_markdown(
    query_run: QueryRun,
    citations: Sequence[Citation],
    agent_runs: Sequence[AgentRun],
    evaluation: EvaluationResult | None,
) -> str:
    sections: list[str] = [
        f"# {_title(query_run)}",
        "## User Question\n\n" + query_run.question,
        "## Executive Summary\n\n" + _executive_summary(query_run, evaluation),
        "## Final Recommendation\n\n" + (query_run.answer_markdown or "_No answer was produced._"),
        "## Evidence Table\n\n" + _evidence_table(citations),
        "## Contradictory Evidence\n\n" + _contradictions(agent_runs),
        "## Risk Matrix\n\n" + _risk_matrix(agent_runs),
        "## Evaluation Metrics\n\n" + _evaluation_metrics(evaluation),
        "## Agent Trace Summary\n\n" + _agent_trace(agent_runs),
        "## Appendix: Citations\n\n" + _citation_appendix(citations),
    ]
    return "\n\n".join(sections) + "\n"


def _executive_summary(query_run: QueryRun, evaluation: EvaluationResult | None) -> str:
    parts = [f"Latency: {query_run.latency_ms} ms."]
    if evaluation is not None:
        parts.append(f"Faithfulness: {evaluation.faithfulness:.2f}.")
        parts.append(f"Citation accuracy: {evaluation.citation_accuracy:.2f}.")
    return " ".join(parts)


def _evidence_table(citations: Sequence[Citation]) -> str:
    if not citations:
        return "_No supporting evidence was cited._"
    rows = ["| Key | Source | Page | Relevance |", "| --- | --- | --- | --- |"]
    for citation in citations:
        page = str(citation.page_number) if citation.page_number is not None else "—"
        rows.append(
            f"| {citation.citation_key} | {citation.source_filename} | {page} "
            f"| {citation.relevance_score:.2f} |"
        )
    return "\n".join(rows)


def _contradictions(agent_runs: Sequence[AgentRun]) -> str:
    decision = _validated(agent_runs, AgentName.FINAL_DECISION, FinalDecisionOutput)
    if decision is None or not decision.contradictory_evidence:
        return "_No contradictory evidence was identified._"
    return "\n".join(f"- {item}" for item in decision.contradictory_evidence)


def _risk_matrix(agent_runs: Sequence[AgentRun]) -> str:
    risk_output = _validated(agent_runs, AgentName.RISK, RiskOutput)
    if risk_output is None or not risk_output.risks:
        return "_No risks were identified._"
    rows = ["| Category | Severity | Likelihood | Mitigation |", "| --- | --- | --- | --- |"]
    for risk in risk_output.risks:
        rows.append(
            f"| {risk.category.value} | {risk.severity.value} "
            f"| {risk.likelihood.value} | {risk.mitigation} |"
        )
    return "\n".join(rows)


def _evaluation_metrics(evaluation: EvaluationResult | None) -> str:
    if evaluation is None:
        return "_Evaluation was not available for this query._"
    return "\n".join(
        [
            f"- Answer relevance: {evaluation.answer_relevance:.2f}",
            f"- Faithfulness: {evaluation.faithfulness:.2f}",
            f"- Citation accuracy: {evaluation.citation_accuracy:.2f}",
            f"- Context sufficiency: {evaluation.context_sufficiency:.2f}",
            f"- Hallucination risk: {evaluation.hallucination_risk:.2f}",
            "",
            evaluation.explanation,
        ]
    )


def _agent_trace(agent_runs: Sequence[AgentRun]) -> str:
    if not agent_runs:
        return "_No agent activity was recorded._"
    rows = ["| Agent | Status | Latency (ms) |", "| --- | --- | --- |"]
    for run in agent_runs:
        latency = str(run.latency_ms) if run.latency_ms is not None else "—"
        rows.append(f"| {run.agent_name.value} | {run.status.value} | {latency} |")
    return "\n".join(rows)


def _as_blockquote(snippet: str) -> str:
    """Quote every line of a snippet, not just the first.

    A snippet is an arbitrary slice of a chunk, so it routinely contains blank lines and partial
    Markdown -- a table cut below its header row, a list cut mid-item. Prefixing only the first
    line meant the first blank line inside the snippet *ended* the blockquote, and everything
    after it leaked into the report as ordinary body text: that is why a cited table fragment
    reached the appendix as a run of bare pipes rather than as quoted evidence.

    Quoting every line also contains the snippet's own Markdown. An excerpt beginning "## " or
    "---" would otherwise restructure the generated document -- a report assembled out of
    document text must not let the documents it cites decide its structure. A blank line becomes
    a bare ">" so the quote survives it.
    """
    return "\n".join(f"> {line}" if line else ">" for line in snippet.splitlines())


def _citation_appendix(citations: Sequence[Citation]) -> str:
    if not citations:
        return "_No citations._"
    blocks: list[str] = []
    for citation in citations:
        quoted = _as_blockquote(citation.snippet)
        blocks.append(f"**[{citation.citation_key}]** {citation.source_filename}\n\n{quoted}")
    return "\n\n".join(blocks)


def _validated[ModelT: BaseModel](
    agent_runs: Sequence[AgentRun], agent_name: AgentName, model: type[ModelT]
) -> ModelT | None:
    for run in agent_runs:
        if run.agent_name is agent_name and run.output_json is not None:
            try:
                return model.model_validate(run.output_json)
            except ValidationError:
                return None
    return None
