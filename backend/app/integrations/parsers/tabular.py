"""CSV/XLSX extraction: rows become structured text blocks with column names."""

import csv
import io
from collections.abc import Iterable

from openpyxl import load_workbook

from app.core.errors import ExtractionFailedError
from app.integrations.parsers.base import ExtractedBlock

ROWS_PER_BLOCK = 20

# Ceilings on the *expanded* document rather than on the bytes it arrived as. Upload validation
# bounds only the received representation; every expansion factor past it is chosen by the
# uploader, because a worksheet declares its own <dimension> and a single <row r="..."> makes
# openpyxl pad every absent row index up to it. Both numbers sit far above any document this
# product can usefully ingest -- at ROWS_PER_BLOCK=20 a 200,000-row document is already 10,000
# chunks to embed, store and rerank -- and the materialized grid at the cell ceiling is itself
# several hundred megabytes of Python objects, so these bound memory as much as work.
MAX_ROWS_PER_DOCUMENT = 200_000
MAX_CELLS_PER_DOCUMENT = 2_000_000


class _ExpansionBudget:
    """Rows and cells one document may still materialize, charged as its grid is built.

    Charged per row *before* the row is copied, and every row counts even when it is empty:
    openpyxl yields a zero-width padding row for each absent row index, so a budget that spent
    only on cells would never be spent at all by the cheapest amplification available.
    """

    def __init__(self) -> None:
        self._rows = MAX_ROWS_PER_DOCUMENT
        self._cells = MAX_CELLS_PER_DOCUMENT

    def charge(self, cells: int) -> None:
        self._rows -= 1
        self._cells -= cells
        if self._rows < 0:
            raise ExtractionFailedError(
                f"Document exceeds the supported row count of {MAX_ROWS_PER_DOCUMENT:,} rows."
            )
        if self._cells < 0:
            raise ExtractionFailedError(
                f"Document exceeds the supported cell count of {MAX_CELLS_PER_DOCUMENT:,} cells."
            )


def _stringify(value: object) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _rows_to_blocks(
    rows: Iterable[list[str]], *, section_title: str | None
) -> list[ExtractedBlock]:
    iterator = iter(rows)
    header = next(iterator, None)
    if header is None:
        return []
    columns = [name if name != "" else f"column_{i + 1}" for i, name in enumerate(header)]
    blocks: list[ExtractedBlock] = []
    pending: list[str] = []
    row_number = 1
    for row in iterator:
        row_number += 1
        cells = [
            f"{columns[i]}: {value}" for i, value in enumerate(row[: len(columns)]) if value != ""
        ]
        if cells:
            pending.append(f"Row {row_number} — " + "; ".join(cells))
        if len(pending) >= ROWS_PER_BLOCK:
            blocks.append(ExtractedBlock(text="\n".join(pending), section_title=section_title))
            pending = []
    if pending:
        blocks.append(ExtractedBlock(text="\n".join(pending), section_title=section_title))
    return blocks


def extract_csv(content: bytes) -> list[ExtractedBlock]:
    try:
        decoded = content.decode("utf-8-sig")
        reader = csv.reader(io.StringIO(decoded))
        budget = _ExpansionBudget()
        rows: list[list[str]] = []
        for row in reader:
            budget.charge(len(row))
            rows.append([_stringify(cell) for cell in row])
        return _rows_to_blocks(rows, section_title=None)
    except ExtractionFailedError:
        raise
    except Exception as exc:
        raise ExtractionFailedError(f"CSV text extraction failed: {exc}") from exc


def extract_xlsx(content: bytes) -> list[ExtractedBlock]:
    try:
        workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        blocks: list[ExtractedBlock] = []
        budget = _ExpansionBudget()
        for sheet in workbook.worksheets:
            # A read-only worksheet takes its iteration bounds from the uploaded file's own
            # <dimension ref=...> element and pads every row out to the declared column count,
            # so a 1.6 KB workbook declaring A1:XFD1048576 hands us 16,384 values per row.
            # reset_dimensions() is openpyxl's own API for a worksheet whose declared dimensions
            # are wrong: it drops both bounds, after which each row is sized from the cells
            # actually stored. It does not bound how *many* rows arrive -- a sparse <row r="...">
            # still makes openpyxl emit one padding row per absent index -- which is the budget's
            # job.
            sheet.reset_dimensions()
            rows: list[list[str]] = []
            for row in sheet.iter_rows(values_only=True):
                budget.charge(len(row))
                rows.append([_stringify(cell) for cell in row])
            blocks.extend(_rows_to_blocks(rows, section_title=sheet.title))
        workbook.close()
    except ExtractionFailedError:
        raise
    except Exception as exc:
        raise ExtractionFailedError(f"XLSX text extraction failed: {exc}") from exc
    return blocks
