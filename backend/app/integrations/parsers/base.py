"""Shared parser types."""

from dataclasses import dataclass


@dataclass(frozen=True)
class ExtractedBlock:
    text: str
    page_number: int | None = None
    section_title: str | None = None
