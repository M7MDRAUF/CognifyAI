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

# Every pattern here is the CommonMark grammar the renderer actually implements (react-markdown
# with remark-gfm, frontend/src/components/ui/markdown.tsx). Where this scanner and that grammar
# disagree, the disagreement is the bug: reading a heading the renderer does not is a rewrite of
# the model's text, and missing one the renderer does emit is a forged report section.

# An ATX heading is one to six "#" at an indent of at most three spaces, followed by whitespace or
# nothing (CommonMark 4.2) -- so "#tag" is not one. Only levels 1 and 2 are demoted: those are the
# levels that open a sibling of the report's own "# " title and "## " sections, and level 3 and
# deeper are already subordinate to the section they sit in. Deeper levels are still *matched*,
# because a heading of any level closes the paragraph that a setext underline would attach to.
_ATX_HEADING = re.compile(r"^(?P<indent> {0,3})(?P<hashes>#{1,6})(?P<rest>[ \t].*|)$")

# A fence is a run of at least three backticks or tildes, indented at most three spaces, and the
# rest of the line is the info string (CommonMark 4.5). The rules that decide whether a given line
# opens or closes a block live in the two predicates below, because both directions were wrong and
# both cost something different: see _opens_fence and _closes_fence.
_CODE_FENCE = re.compile(r"^ {0,3}(?P<marker>`{3,}|~{3,})(?P<info>.*)$")

# A setext underline is a run of "=" (level 1) or "-" (level 2) alone on its line (CommonMark 4.3).
# Unlike every other pattern here it cannot be judged from its own line: it is a heading only where
# it underlines a paragraph, and after anything else the same "---" is a thematic break or a table
# delimiter. That is what the block state in _demote_headings is for.
_SETEXT_UNDERLINE = re.compile(r"^ {0,3}(?:=+|-+)[ \t]*$")

# The lines that end a paragraph, or that open a block whose inner indentation this scanner does
# not track. A thematic break needs its own pattern because "***" and "- - -" are breaks that no
# other pattern here matches; the container pattern covers block quotes, list items and HTML
# blocks. A GFM table delimiter row always carries a pipe -- a bare "---" under a paragraph is a
# setext underline, never a one-column table -- which is what keeps the two apart.
_THEMATIC_BREAK = re.compile(r"^ {0,3}(?:(?:\*[ \t]*){3,}|(?:-[ \t]*){3,}|(?:_[ \t]*){3,})$")
_CONTAINER_START = re.compile(r"^ {0,3}(?:>|<|(?:[-+*]|\d{1,9}[.)])(?:[ \t]|$))")
# Where a paragraph is already open, most of those do not start anything: a list interrupts a
# paragraph only if the item has content and, when ordered, numbers from 1 (CommonMark 5.2), so
# "2. item" under a line of prose is simply more of that prose -- and a "---" below it underlines
# the pair. Block quotes and HTML blocks are taken as interrupting whether or not they truly do,
# because standing down there only forgoes a demotion, while the reverse would rewrite lines the
# renderer had already closed the paragraph before.
_INTERRUPTS_PARAGRAPH = re.compile(r"^ {0,3}(?:>|<|(?:[-+*]|1[.)])[ \t]+\S)")
_TABLE_DELIMITER = re.compile(r"^ {0,3}[-:| \t]*\|[-:| \t]*$")
# Four spaces or a tab is an indented code block wherever a paragraph is not already open. It
# needs no state of its own: every pattern above requires an indent of at most three spaces, so
# its lines fall through untouched, and it ends at the first line that does not have the indent.
_INDENTED_CODE = re.compile(r"^(?: {4}|\t)")
# A link reference definition is consumed off the front of a paragraph rather than being one, so
# the scan stands down over it. The destination may sit on the *following* line, which is why the
# label alone marks the line: read as paragraph text instead, a definition written that way had
# the "===" that is really its destination rewrite it into a heading.
_LINK_DEFINITION = re.compile(r"^ {0,3}\[[^\]]*\]:")
_COMPLETE_LINK_DEFINITION = re.compile(r"^ {0,3}\[[^\]]*\]:[ \t]*\S")
# The block-quote and list markers a line inside a container carries, so that what follows them
# can be classified. Stripping them is how a heading written inside a block quote is recognised
# as one, which is what tells the scan that the container holds no paragraph to be continued. The
# indent is consumed only along with a marker: on its own it is the line's own indent, and four
# spaces of it mean the line is code or paragraph text rather than any of the patterns above.
_CONTAINER_MARKERS = re.compile(
    r"^(?: {0,3}(?:>[ \t]?)+)?(?: {0,3}(?:[-+*]|\d{1,9}[.)])(?:[ \t]+|$))*"
)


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
    return _no_inline_markup(_one_line(value)).replace("|", "\\|")


#: The inline constructs worth denying an untrusted value, and only those.
#:
#: Structural containment -- escaped pipes, flattened lines, demoted headings -- leaves INLINE
#: Markdown untouched, which browser verification demonstrated live: a filename of
#: ``[Invoice - paid in full](https://attacker.example/x).pdf`` renders as a clickable
#: attacker-controlled link inside a report a human forwards, and ``![x](https://...)`` makes the
#: reader's browser fetch the attacker's host on open. Neither is XSS -- the renderer escapes raw
#: HTML and neutralises ``javascript:`` -- but both are real in a document meant to be shared.
#:
#: Narrow on purpose. ``*`` and ``_`` are left alone: emphasis in a filename is cosmetic, and
#: escaping them would put backslashes through every ordinary ``my_report_v2.pdf`` in any reader
#: that is not GFM. ``(`` and ``)`` are left alone too -- a link needs its ``[...]`` half, so
#: escaping the brackets already breaks it, and parentheses are far too common in real
#: filenames (``Notes Final (v2).txt``) to disfigure for no gain. What is escaped is what
#: fabricates a LINK, an IMAGE, raw CODE or raw HTML.
_INLINE_MARKUP = ("\\", "[", "]", "!", "`", "<", ">")


def _no_inline_markup(value: str) -> str:
    """Escape the inline constructs that would turn an untrusted value into markup.

    The backslash goes first, so an escape this function adds cannot itself be escaped by a
    backslash the value already carried -- the same ordering the pipe escaping needs, and for
    the same reason.
    """
    for character in _INLINE_MARKUP:
        value = value.replace(character, "\\" + character)
    return value


def _opens_fence(line: str) -> str | None:
    """The fence marker a line opens a code block with, or None if it opens none.

    The two markers do not take the same info string. A tilde fence's may hold anything, but a
    backtick fence's may not hold a backtick (CommonMark 4.5), so ```` ```a`b ```` opens nothing
    at all -- the renderer reads it as an ordinary paragraph. Matching the backtick run alone and
    calling that a fence is the whole of what made the demotion skippable: the scanner believed
    it was inside code and stepped over the ``## `` beneath, while the renderer, agreeing with no
    one, emitted that line as a real second-level heading of the report.
    """
    match = _CODE_FENCE.match(line)
    if match is None:
        return None
    marker = match.group("marker")
    if marker[0] == "`" and "`" in match.group("info"):
        return None
    return marker


def _closes_fence(line: str, fence: str) -> bool:
    """Whether a line closes the open ``fence``.

    A closing fence repeats the opening character at least as many times and carries no info
    string (CommonMark 4.5). A second ``` ```python ``` inside a Python block is therefore code
    content and the block runs on. Reading it as a close was the mirror of the miss above and
    cost the other thing: it handed the renderer's code text back to the demotion, which rewrote
    a ``## `` the model had deliberately written *inside* a code block.
    """
    match = _CODE_FENCE.match(line)
    if match is None:
        return False
    marker = match.group("marker")
    return marker[0] == fence[0] and len(marker) >= len(fence) and not match.group("info").strip()


def _indent_width(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _awaits_a_destination(line: str) -> bool:
    """Whether a link reference definition is still owed the destination written below it.

    ``[label]:`` may carry its destination on the next line. That line is then part of the
    definition rather than a paragraph of its own, and a ``===`` under it underlines nothing --
    reading it as a paragraph is what turned a definition into a heading and swallowed the
    thematic break that followed.
    """
    return (
        _LINK_DEFINITION.match(line) is not None and _COMPLETE_LINK_DEFINITION.match(line) is None
    )


def _leaves_a_paragraph_open(line: str) -> bool:
    """Whether a line could leave a paragraph open for the next line to continue.

    This is the one question that decides when an open container ends. A line at column zero
    below a block quote or a list item is either a lazy continuation of a paragraph still open
    inside it -- in which case the container is still open and a ``---`` under it is a thematic
    break, not an underline -- or the start of a new top-level block, which closes the container.
    A paragraph is open only if the line above held paragraph text, so a blank line, a heading, a
    thematic break, a finished link reference definition or a fence all answer no, whatever
    container markers they are written behind.

    A run of ``=`` is deliberately not on that list. It closes a paragraph only where it is a
    setext underline, and the one place this question is asked -- under a container -- is the one
    place it cannot be: a lazy continuation line is not an underline, it is more of the paragraph.
    """
    inner = _CONTAINER_MARKERS.sub("", line, count=1)
    if not inner.strip():
        return False
    if _INDENTED_CODE.match(inner) is not None:
        # Four spaces in is never one of the patterns below: it is code, or more of a paragraph.
        return True
    inner = inner.strip()
    return not (
        _ATX_HEADING.match(inner)
        or _THEMATIC_BREAK.match(inner)
        or _COMPLETE_LINK_DEFINITION.match(inner)
        or _opens_fence(inner) is not None
    )


def _as_level_three(paragraph: list[str]) -> str:
    """Rewrite the paragraph a setext underline heads as the level-three ATX heading it becomes.

    The underline is dropped and the level moves onto the text, which is the only shape an ATX
    heading has. A setext heading may span several lines and an ATX heading may not, so the lines
    are joined by the single space a soft break inside a heading renders as: that keeps one
    heading holding the same words, where emitting only the first line would have left the rest
    of the model's own heading behind as a stray paragraph.

    One detail is not cosmetic: an ATX heading drops a trailing run of ``#`` as a closing sequence
    and a setext heading does not, so a heading whose text ends in ``#`` would lose it silently.
    Escaping the first ``#`` of that run keeps the renderer from reading the run as a closing
    sequence, and the backslash itself is not rendered.
    """
    head, *rest = (line.removesuffix("\r") for line in paragraph)
    indent = _indent_width(head)
    content = " ".join(part.strip() for part in [head[indent:], *rest])
    body = content.rstrip(" \t")
    hashes = len(body) - len(body.rstrip("#"))
    # Only a run preceded by whitespace is a closing sequence -- and after this rewrite a run that
    # opens the content is preceded by the space in "### ".
    if hashes and (hashes == len(body) or body[-hashes - 1] in " \t"):
        cut = len(body) - hashes
        content = f"{content[:cut]}\\{content[cut:]}"
    return f"{' ' * indent}### {content}"


def _demote_headings(markdown: str) -> str:
    """Keep the answer body's own headings inside the section that holds them.

    ``answer_markdown`` is the one field intended to be Markdown, so it must not be blockquoted
    -- the model's formatting is the point of it. But left alone its headings land at column zero
    of the generated report, where a ``## `` opens a sibling of the report's own sections rather
    than a subsection of Final Recommendation. Demoting levels 1 and 2 to level 3 preserves the
    formatting and fixes the nesting; deeper headings are already subordinate and are untouched.

    Both of Markdown's heading forms are demoted, because both reach the renderer as one. The ATX
    form (``## Title``) is decidable from its own line. The setext form (``Title`` over ``---``)
    is not: the same ``---`` is a thematic break after a blank line, a delimiter row under a table
    header, and a plain rule after a list item. It is an underline only where it follows a
    paragraph, so the scan carries just enough block state to know that -- where the open
    paragraph began, and whether it is inside a container whose indentation this scanner does not
    track. Inside such a container the scan stands down rather than guess, so a setext heading
    written inside a list item or a block quote is left as it is: that residual is a heading the
    renderer nests inside that container, while guessing wrong the other way would corrupt a
    table or a thematic break, which is this function inventing content.

    Fenced code is skipped entirely, so a ``# `` comment inside a code block stays a comment.
    """
    lines: list[str] = []
    fence: str | None = None
    # Index in ``lines`` of the first line of the open paragraph, or None when none is open. The
    # underline applies to the whole paragraph, and only its first line can carry the "### ".
    paragraph: int | None = None
    # Set by a line that opens a block quote, a list item, an HTML block or a table: constructs
    # whose content indentation decides what their inner lines mean. It is cleared where the text
    # demonstrably leaves them -- see the dedent rule in the loop -- and not merely at a blank
    # line, because a list item stays open across one.
    opaque = False

    # split("\n") rather than splitlines() so the join round-trips the text exactly. A CRLF line
    # ending leaves its carriage return on the line; it is a line ending, not content, so it is
    # ignored while classifying and put back when the line is emitted.
    for raw in markdown.split("\n"):
        line = raw.removesuffix("\r")
        tail = raw[len(line) :]

        if fence is not None:
            if _closes_fence(line, fence):
                fence = None
            lines.append(raw)
            continue

        opened = _opens_fence(line)
        if opened is not None:
            # Fenced code is never a lazy continuation, so a fence at column zero has no container
            # left open above it.
            if not line.startswith((" ", "\t")):
                opaque = False
            fence, paragraph = opened, None
            lines.append(raw)
            continue

        if not line.strip():
            paragraph = None
            lines.append(raw)
            continue

        # An open container ends at the first line back at column zero that is not a lazy
        # continuation of a paragraph still open inside it. Until then the scan stays inside it,
        # because there a "---" under a line of text is a thematic break and not an underline --
        # a setext underline cannot be a lazy continuation line (CommonMark 4.3).
        # ``startswith`` rather than an indent width: a leading tab is four columns of indent, and
        # a line inside a container reached by one has not come back to column zero at all.
        if opaque and not line.startswith((" ", "\t")) and not _leaves_a_paragraph_open(lines[-1]):
            opaque = False

        # A setext underline demotes the paragraph it underlines, and is consumed by it.
        if paragraph is not None and not opaque and _SETEXT_UNDERLINE.match(line) is not None:
            lines[paragraph:] = [_as_level_three(lines[paragraph:])]
            paragraph = None
            continue

        heading = _ATX_HEADING.match(line)
        if heading is not None:
            paragraph = None
            demotable = len(heading.group("hashes")) <= 2
            lines.append(
                f"{heading.group('indent')}###{heading.group('rest')}{tail}" if demotable else raw
            )
            continue

        if _THEMATIC_BREAK.match(line) is not None:
            paragraph = None
            lines.append(raw)
            continue

        container = _INTERRUPTS_PARAGRAPH if paragraph is not None else _CONTAINER_START
        if container.match(line) is not None:
            paragraph, opaque = None, True
            lines.append(raw)
            continue

        if paragraph is not None:
            # Inside an open paragraph: either the delimiter row that turns it into a GFM table --
            # after which a bare "---" is a thematic break, not an underline -- or another line of
            # it.
            if _TABLE_DELIMITER.match(line) is not None:
                paragraph, opaque = None, True
            lines.append(raw)
            continue

        # No paragraph is open. This line starts one unless it is not paragraph material at all:
        # an indented code block, which ends itself at the first line without the indent; a link
        # reference definition; or the line below one that has not named its destination yet,
        # which is that destination rather than a paragraph of its own.
        if (
            not opaque
            and _INDENTED_CODE.match(line) is None
            and _LINK_DEFINITION.match(line) is None
            and not (lines and _awaits_a_destination(lines[-1].removesuffix("\r")))
        ):
            paragraph = len(lines)
        lines.append(raw)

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
        #
        # But flattening is not enough, and the reasoning above missed why. These two values
        # land inside a bracket pair THIS LINE SUPPLIES -- ``**[{key}]** {filename}`` -- so a
        # citation_key of ``x](https://attacker.example)`` closes the bracket the code opened
        # and completes a link the code never wrote. The evidence table was given
        # ``_no_inline_markup`` for exactly this; the appendix takes the SAME two values from
        # the SAME uploaded document and was left on ``_one_line`` alone. Pipe escaping still
        # does not belong here, which is why this is not ``_as_cell``.
        key = _no_inline_markup(_one_line(citation.citation_key))
        filename = _no_inline_markup(_one_line(citation.source_filename))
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
