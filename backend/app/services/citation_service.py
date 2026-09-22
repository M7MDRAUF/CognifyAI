"""Citation validation (FR-CITE-002).

A citation is kept only if it references a chunk that was actually retrieved
for this query. Snippets are repaired against the true chunk text so the
displayed quote always matches the source. Hallucinated citations are dropped.
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass

from app.schemas.agents import CitationDraft
from app.services.retrieval_types import RetrievedChunk

logger = logging.getLogger(__name__)

_MAX_SNIPPET = 300


def _normalize(text: str) -> str:
    return " ".join(text.split()).lower()


@dataclass(frozen=True)
class CitationReport:
    """What citation validation kept, and what it removed and why (L-1, L-2).

    Counts rather than a bare list, because the *rate* is the measurement: a run that dropped
    eleven of eleven citations and a run that dropped none both previously produced a list of
    valid citations and no way to tell them apart.
    """

    kept: int = 0
    dropped_unretrieved: int = 0
    dropped_unanchored: int = 0
    dropped_duplicate: int = 0

    @property
    def dropped(self) -> int:
        return self.dropped_unretrieved + self.dropped_unanchored + self.dropped_duplicate

    @property
    def anchor_rate(self) -> float:
        """Fraction of citations that were actually referenced by the answer text."""
        total = self.kept + self.dropped
        return 1.0 if total == 0 else self.kept / total


def validate_citations(
    drafts: Sequence[CitationDraft],
    evidence: Sequence[RetrievedChunk],
    answer_markdown: str | None = None,
) -> tuple[list[CitationDraft], CitationReport]:
    """Keep a citation only when it points at retrieved evidence **and** the answer cites it.

    Two rules, and the second is new (L-1). Chunk membership was already enforced; anchoring was
    not, so on one live run **none of eleven** citation keys appeared anywhere in
    `answer_markdown`. The citations panel listed eleven sources the answer never referred to,
    which reads to a user as eleven supporting references.

    ``answer_markdown=None`` skips the anchoring rule rather than dropping everything -- a caller
    that has no answer yet is not making the claim that nothing is cited.

    L-2 follows from the same rule without a separate mechanism: a raw chunk UUID used as a
    citation key is only rendered if the answer contains it, and an answer that quotes a UUID is
    a different (visible) defect rather than a silent one.
    """
    by_chunk = {item.chunk_id: item for item in evidence}
    valid: list[CitationDraft] = []
    seen: set[str] = set()
    unretrieved = unanchored = duplicate = 0
    haystack = _normalize(answer_markdown) if answer_markdown is not None else None

    for draft in drafts:
        chunk = by_chunk.get(draft.chunk_id)
        if chunk is None:
            logger.warning("Dropping citation to non-retrieved chunk %s", draft.chunk_id)
            unretrieved += 1
            continue
        if draft.citation_key in seen:
            duplicate += 1
            continue
        if haystack is not None and not _is_anchored(draft.citation_key, haystack):
            logger.warning(
                "Dropping citation %s: the answer never references it",
                draft.citation_key,
                extra={"event_type": "citation_not_anchored"},
            )
            unanchored += 1
            continue
        seen.add(draft.citation_key)
        snippet = draft.snippet.strip()
        if snippet == "" or _normalize(snippet) not in _normalize(chunk.text):
            # Replace an absent/altered quote with a real excerpt from the chunk.
            snippet = chunk.text[:_MAX_SNIPPET].strip()
        valid.append(draft.model_copy(update={"snippet": snippet}))

    report = CitationReport(
        kept=len(valid),
        dropped_unretrieved=unretrieved,
        dropped_unanchored=unanchored,
        dropped_duplicate=duplicate,
    )
    if report.dropped_unanchored:
        logger.warning(
            "Answer anchored %d of %d citations (%.0f%%)",
            report.kept,
            report.kept + report.dropped,
            report.anchor_rate * 100,
            extra={"event_type": "citation_anchor_rate"},
        )
    return valid, report


def _is_anchored(citation_key: str, normalized_answer: str) -> bool:
    """Whether the answer refers to this key.

    Matched against the normalized answer so whitespace and case differences do not decide it,
    and the bare key is accepted as well as the bracketed form: a model writing "see C1" has
    cited C1 as surely as one writing "[C1]", and dropping the first would silently discard a
    real reference.
    """
    key = _normalize(citation_key)
    if not key:
        return False
    return key in normalized_answer or f"[{key}]" in normalized_answer
