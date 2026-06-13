"""Citation validation (FR-CITE-002).

A citation is kept only if it references a chunk that was actually retrieved
for this query. Snippets are repaired against the true chunk text so the
displayed quote always matches the source. Hallucinated citations are dropped.
"""

import logging
from collections.abc import Sequence

from app.schemas.agents import CitationDraft
from app.services.retrieval_types import RetrievedChunk

logger = logging.getLogger(__name__)

_MAX_SNIPPET = 300


def _normalize(text: str) -> str:
    return " ".join(text.split()).lower()


def validate_citations(
    drafts: Sequence[CitationDraft], evidence: Sequence[RetrievedChunk]
) -> list[CitationDraft]:
    by_chunk = {item.chunk_id: item for item in evidence}
    valid: list[CitationDraft] = []
    seen: set[str] = set()
    for draft in drafts:
        chunk = by_chunk.get(draft.chunk_id)
        if chunk is None:
            logger.warning("Dropping citation to non-retrieved chunk %s", draft.chunk_id)
            continue
        if draft.citation_key in seen:
            continue
        seen.add(draft.citation_key)
        snippet = draft.snippet.strip()
        if snippet == "" or _normalize(snippet) not in _normalize(chunk.text):
            # Replace an absent/altered quote with a real excerpt from the chunk.
            snippet = chunk.text[:_MAX_SNIPPET].strip()
        valid.append(draft.model_copy(update={"snippet": snippet}))
    return valid
