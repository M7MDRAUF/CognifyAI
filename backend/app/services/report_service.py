"""Markdown decision-report generation (PRD section 8.8).

Composes the persisted query result — answer, citations, evaluation, agent
trace, and the risk/contradiction detail from the agents' stored output — into
a single Markdown document with all ten required sections.
"""

import re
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
        "## Final Recommendation\n\n"
        + _demote_headings(query_run.answer_markdown or "_No answer was produced._"),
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


# --- containment -----------------------------------------------------------------------------
#
# Same invariant as _as_blockquote below, applied to the values that are not snippets: a report
# assembled out of document text must not let the documents it cites decide its structure. The
# interpolation site is the last point where that structure is still the code's decision, so the
# containment belongs there -- one helper per kind of place a value can land, and every one of
# them applied.

# An ATX heading at level 1 or 2 only: those are the levels that open a sibling of the report's
# own "# " title and "## " sections. Level 3 and deeper are already subordinate to the section
# they sit in, so they are left exactly as the model wrote them.
_ATX_HEADING = re.compile(r"^(?P<indent> {0,3})#{1,2}(?P<rest>[ \t].*|)$")
_CODE_FENCE = re.compile(r"^ {0,3}(?P<marker>`{3,}|~{3,})")


def _one_line(value: str) -> str:
    """Flatten an untrusted value so it cannot leave the line the report put it on.

    Every structural break in Markdown needs a line of its own: a heading, a thematic rule, the
    end of a table row, the end of a list. Collapsing whitespace runs to single spaces denies the
    value that line, which is the whole of the control for a value emitted inside running text.
    """
    return " ".join(value.split())


def _as_cell(value: str) -> str:
    r"""Contain an untrusted value inside one GFM table cell.

    Neither grammar break here is hypothetical. ``source_filename`` is the uploaded name exactly
    as the uploader typed it -- ``document_service.py`` stores the raw value and only the on-disk
    copy is sanitized -- and ``citation_key`` and ``mitigation`` are unconstrained model strings.

    A raw ``|`` re-cuts the row. GFM splits a row on unescaped pipes and discards the cells past
    the header's column count, so a filename carrying three pipes pushes the page number and
    relevance score the system computed off the end of the row and leaves the uploader's own
    numbers rendered in their place -- in the very table the report uses to evidence provenance.
    A raw newline is worse: it ends the row and the table, and everything after it is emitted as
    ordinary report body, which is how a ``## `` inside a cell opens a forged report section.

    Backslashes are doubled before pipes are escaped. Without that, ``a\|b`` would become
    ``a\\|b``, whose ``\\`` is a literal backslash and whose ``|`` still cuts the row.
    """
    return _one_line(value).replace("\\", "\\\\").replace("|", "\\|")


def _demote_headings(markdown: str) -> str:
    """Keep the answer body's own headings inside the section that holds them.

    ``answer_markdown`` is the one field intended to be Markdown, so it must not be blockquoted
    -- the model's formatting is the point of it. But left alone its headings land at column zero
    of the generated report, where a ``## `` opens a sibling of the report's own sections rather
    than a subsection of Final Recommendation. Demoting levels 1 and 2 to level 3 preserves the
    formatting and fixes the nesting; deeper headings are already subordinate and are untouched.

    Fenced code is skipped, so a ``# `` comment inside a code block stays a comment.
    """
    lines: list[str] = []
    fence: str | None = None
    # split("\n") rather than splitlines() so the join round-trips the text exactly.
    for line in markdown.split("\n"):
        fence_match = _CODE_FENCE.match(line)
        if fence_match is not None:
            marker = fence_match.group("marker")
            if fence is None:
                fence = marker
            elif marker[0] == fence[0] and len(marker) >= len(fence):
                fence = None
            lines.append(line)
            continue
        heading = _ATX_HEADING.match(line) if fence is None else None
        if heading is None:
            lines.append(line)
        else:
            lines.append(f"{heading.group('indent')}###{heading.group('rest')}")
    return "\n".join(lines)


def _evidence_table(citations: Sequence[Citation]) -> str:
    if not citations:
        return "_No supporting evidence was cited._"
    rows = ["| Key | Source | Page | Relevance |", "| --- | --- | --- | --- |"]
    for citation in citations:
        page = str(citation.page_number) if citation.page_number is not None else "—"
        rows.append(
            f"| {_as_cell(citation.citation_key)} | {_as_cell(citation.source_filename)} | {page} "
            f"| {citation.relevance_score:.2f} |"
        )
    return "\n".join(rows)


def _contradictions(agent_runs: Sequence[AgentRun]) -> str:
    decision = _validated(agent_runs, AgentName.FINAL_DECISION, FinalDecisionOutput)
    if decision is None or not decision.contradictory_evidence:
        return "_No contradictory evidence was identified._"
    return "\n".join(f"- {_one_line(item)}" for item in decision.contradictory_evidence)


def _risk_matrix(agent_runs: Sequence[AgentRun]) -> str:
    risk_output = _validated(agent_runs, AgentName.RISK, RiskOutput)
    if risk_output is None or not risk_output.risks:
        return "_No risks were identified._"
    rows = ["| Category | Severity | Likelihood | Mitigation |", "| --- | --- | --- | --- |"]
    for risk in risk_output.risks:
        rows.append(
            f"| {risk.category.value} | {risk.severity.value} "
            f"| {risk.likelihood.value} | {_as_cell(risk.mitigation)} |"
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
            # Free model prose, contained the way a cited snippet already is.
            _as_blockquote(evaluation.explanation),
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
        # Flattened rather than cell-escaped: this is a prose line, not a table row, so a pipe
        # here is harmless and escaping one would only leak a backslash into the appendix. The
        # newline is the break that matters, and flattening is what denies it.
        key = _one_line(citation.citation_key)
        filename = _one_line(citation.source_filename)
        blocks.append(f"**[{key}]** {filename}\n\n{quoted}")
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
