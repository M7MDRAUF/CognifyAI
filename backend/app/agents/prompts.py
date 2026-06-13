"""Shared prompt fragments. Every prompt enforces the SDD 10.4 safety rules."""

import json
from collections.abc import Sequence

from app.services.retrieval_types import RetrievedChunk

SAFETY_RULES = (
    "Rules you must follow:\n"
    "- Use ONLY the provided context. Do not use outside knowledge.\n"
    "- Cite evidence by its chunk id; never invent sources or chunk ids.\n"
    "- If the evidence is insufficient, say so explicitly and state the uncertainty.\n"
    "- Return ONLY a single valid JSON object matching the requested schema."
)


def format_evidence(evidence: Sequence[RetrievedChunk]) -> str:
    """Render evidence as an id-labelled block the agents can cite from."""
    if not evidence:
        return "(no evidence retrieved)"
    blocks: list[str] = []
    for item in evidence:
        location = f" p.{item.page_number}" if item.page_number is not None else ""
        snippet = item.text[:800].replace("\n", " ")
        blocks.append(
            f"chunk_id={item.chunk_id} source={item.source_filename}{location}\n{snippet}"
        )
    return "\n\n".join(blocks)


def compact_json(value: object) -> str:
    return json.dumps(value, default=str, ensure_ascii=False)
