"""CSV/XLSX extraction: rows become structured text blocks with column names."""

import csv
import io
from collections.abc import Iterable

from openpyxl import load_workbook

from app.core.errors import ExtractionFailedError
from app.integrations.parsers.base import ExtractedBlock

ROWS_PER_BLOCK = 20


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
        rows = [[_stringify(cell) for cell in row] for row in reader]
        return _rows_to_blocks(rows, section_title=None)
    except ExtractionFailedError:
        raise
    except Exception as exc:
        raise ExtractionFailedError(f"CSV text extraction failed: {exc}") from exc


def extract_xlsx(content: bytes) -> list[ExtractedBlock]:
    try:
        workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        blocks: list[ExtractedBlock] = []
        for sheet in workbook.worksheets:
            rows = [[_stringify(cell) for cell in row] for row in sheet.iter_rows(values_only=True)]
            blocks.extend(_rows_to_blocks(rows, section_title=sheet.title))
        workbook.close()
    except ExtractionFailedError:
        raise
    except Exception as exc:
        raise ExtractionFailedError(f"XLSX text extraction failed: {exc}") from exc
    return blocks
