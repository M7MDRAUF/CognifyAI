"""Chunking service (FR-DOC-003).

Slides a window across the document's concatenated text: target 900 tokens
with 120 tokens of overlap (4 chars/token heuristic, see utils.text).
Window ends prefer whitespace so words are not cut mid-token. Each chunk
carries char offsets into the concatenated text plus the page number and
section title of the block where the window starts.
"""

from bisect import bisect_right
from dataclasses import dataclass

from app.core.errors import ExtractionFailedError
from app.integrations.parsers.base import ExtractedBlock
from app.utils.text import CHARS_PER_TOKEN, estimate_tokens

BLOCK_SEPARATOR = "\n\n"

# One accepted upload must not turn a linear byte budget into an unbounded number of
# chunks. The 25 MB upload cap yields ~8.4k chunks at the default window advance, so
# this leaves ample headroom for any real document while bounding the loop below.
MAX_CHUNKS = 50_000


@dataclass(frozen=True)
class ChunkDraft:
    chunk_index: int
    text: str
    char_start: int
    char_end: int
    page_number: int | None
    section_title: str | None
    token_estimate: int


@dataclass(frozen=True)
class _Span:
    start: int
    end: int
    page_number: int | None
    section_title: str | None


class ChunkingService:
    def __init__(self, target_tokens: int = 900, overlap_tokens: int = 120) -> None:
        if target_tokens <= 0 or overlap_tokens < 0 or overlap_tokens >= target_tokens:
            msg = "target_tokens must be positive and overlap_tokens smaller than target."
            raise ValueError(msg)
        self._target_chars = target_tokens * CHARS_PER_TOKEN
        self._overlap_chars = overlap_tokens * CHARS_PER_TOKEN

    def build_chunks(self, blocks: list[ExtractedBlock]) -> list[ChunkDraft]:
        full_text, spans = self._assemble(blocks)
        if full_text.strip() == "":
            return []
        # _assemble emits spans in ascending start order, so their starts are searched
        # once per chunk instead of rescanned: a linear scan here cost O(blocks) per
        # chunk, i.e. O(chunks x blocks) for one upload, on the event-loop thread.
        span_starts = [span.start for span in spans]
        drafts: list[ChunkDraft] = []
        position = 0
        text_length = len(full_text)
        while position < text_length:
            if len(drafts) >= MAX_CHUNKS:
                msg = "Document produced too many chunks to index."
                raise ExtractionFailedError(msg)
            window_end = self._window_end(full_text, position, text_length)
            raw = full_text[position:window_end]
            stripped = raw.strip()
            if stripped != "":
                lead = len(raw) - len(raw.lstrip())
                char_start = position + lead
                span = self._span_at(spans, span_starts, char_start)
                drafts.append(
                    ChunkDraft(
                        chunk_index=len(drafts),
                        text=stripped,
                        char_start=char_start,
                        char_end=char_start + len(stripped),
                        page_number=span.page_number if span else None,
                        section_title=span.section_title if span else None,
                        token_estimate=estimate_tokens(stripped),
                    )
                )
            if window_end >= text_length:
                break
            position = self._next_start(full_text, window_end, position)
        return drafts

    def _next_start(self, full_text: str, window_end: int, previous_position: int) -> int:
        """Start the next window ~overlap before the end, aligned to a word boundary."""
        candidate = max(window_end - self._overlap_chars, previous_position + 1)
        while (
            0 < candidate < window_end
            and not full_text[candidate - 1].isspace()
            and not full_text[candidate].isspace()
        ):
            candidate += 1
        return candidate

    def _window_end(self, full_text: str, position: int, text_length: int) -> int:
        hard_end = min(position + self._target_chars, text_length)
        if hard_end >= text_length:
            return hard_end
        # Prefer breaking at whitespace, but never shrink below half a window.
        minimum = position + self._target_chars // 2
        for index in range(hard_end, minimum, -1):
            if full_text[index - 1].isspace():
                return index
        return hard_end

    @staticmethod
    def _assemble(blocks: list[ExtractedBlock]) -> tuple[str, list[_Span]]:
        parts: list[str] = []
        spans: list[_Span] = []
        offset = 0
        for block in blocks:
            text = block.text.strip()
            if text == "":
                continue
            if parts:
                offset += len(BLOCK_SEPARATOR)
            parts.append(text)
            spans.append(
                _Span(
                    start=offset,
                    end=offset + len(text),
                    page_number=block.page_number,
                    section_title=block.section_title,
                )
            )
            offset += len(text)
        return BLOCK_SEPARATOR.join(parts), spans

    @staticmethod
    def _span_at(spans: list[_Span], span_starts: list[int], position: int) -> _Span | None:
        """The span containing `position`, else the next one, else the last one.

        `span_starts` is the ascending list of `span.start` built by build_chunks.
        """
        if not spans:
            return None
        index = bisect_right(span_starts, position) - 1
        if index >= 0 and position < spans[index].end:
            return spans[index]
        # Position may fall on a separator; attribute it to the next block. Spans are
        # disjoint and ascending, so index + 1 is the first one starting after position.
        following = index + 1
        return spans[following] if following < len(spans) else spans[-1]
