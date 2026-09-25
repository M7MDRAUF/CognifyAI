"""SQL access for chunks, including PostgreSQL full-text lexical search."""

import uuid
from collections.abc import Sequence

from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.models import Chunk, Document


class ChunkRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add_all(self, chunks: Sequence[Chunk]) -> None:
        self._session.add_all(list(chunks))
        await self._session.flush()

    async def delete_by_document(self, document_id: uuid.UUID) -> None:
        await self._session.execute(delete(Chunk).where(Chunk.document_id == document_id))

    async def count_by_document(self, document_id: uuid.UUID) -> int:
        count = await self._session.scalar(
            select(func.count()).select_from(Chunk).where(Chunk.document_id == document_id)
        )
        return count or 0

    async def list_by_document(self, document_id: uuid.UUID) -> list[Chunk]:
        result = await self._session.scalars(
            select(Chunk).where(Chunk.document_id == document_id).order_by(Chunk.chunk_index)
        )
        return list(result.all())

    async def point_ids_by_document(self, document_id: uuid.UUID) -> set[uuid.UUID]:
        """The Qdrant point ids this document's chunks currently hold.

        Deliberately a scalar select rather than ``list_by_document``: the ingestion pipeline
        derives a chunk's primary key from its text, so a reprocess deletes and re-inserts the
        *same* ids inside one transaction. Loading the old rows as ORM entities would put those
        identities in the session's identity map and make the re-insert collide with them, so
        this read must not produce entities.
        """
        result = await self._session.scalars(
            select(Chunk.qdrant_point_id)
            .where(Chunk.document_id == document_id)
            .where(Chunk.qdrant_point_id.is_not(None))
        )
        return {point_id for point_id in result.all() if point_id is not None}

    async def get_many(self, chunk_ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, Chunk]:
        if not chunk_ids:
            return {}
        result = await self._session.scalars(select(Chunk).where(Chunk.id.in_(list(chunk_ids))))
        return {chunk.id: chunk for chunk in result.all()}

    async def get_many_with_filename(
        self, chunk_ids: Sequence[uuid.UUID]
    ) -> dict[uuid.UUID, tuple[Chunk, str]]:
        """Return chunks joined to their document's original filename (for citations)."""
        if not chunk_ids:
            return {}
        result = await self._session.execute(
            select(Chunk, Document.original_filename)
            .join(Document, Chunk.document_id == Document.id)
            .where(Chunk.id.in_(list(chunk_ids)))
        )
        return {chunk.id: (chunk, filename) for chunk, filename in result.all()}

    async def set_qdrant_point_ids(self, point_ids: dict[uuid.UUID, uuid.UUID]) -> None:
        for chunk_id, point_id in point_ids.items():
            chunk = await self._session.get(Chunk, chunk_id)
            if chunk is not None:
                chunk.qdrant_point_id = point_id
        await self._session.flush()

    async def lexical_search(
        self, project_id: uuid.UUID, query: str, limit: int
    ) -> list[tuple[uuid.UUID, float]]:
        """Rank project chunks by PostgreSQL full-text relevance (FR-RET-002).

        The tsquery is chosen in SQL from the bound text. A query using web-search syntax -- a
        double quote, a standalone ``or``, or a term starting with ``-`` -- keeps
        ``websearch_to_tsquery``'s meaning. Any other query matches **any** of its terms: the
        disjunction of ``plainto_tsquery``'s lexemes, rewritten from PostgreSQL's own output, so
        the text never leaves its bound parameter. ``websearch_to_tsquery`` joins plain terms with
        ``&``, so the planner's seven-to-ten-term queries had to find every term in one chunk and
        almost never did: the lexical half of hybrid retrieval matched nothing for 451 of 504 live
        planned queries (FR-001). ``ts_rank_cd`` still ranks, so a chunk holding more of the terms
        ranks higher.
        """
        statement = text(
            "SELECT id, ts_rank_cd(text_tsv, q.tsq) AS rank "
            "FROM chunks, (SELECT CASE WHEN :query ~* '(\"|(^|\\s)or(\\s|$)|(^|\\s)-\\S)' "
            "THEN websearch_to_tsquery('english', :query) "
            "ELSE replace(plainto_tsquery('english', :query)::text, ' & ', ' | ')::tsquery "
            "END AS tsq) AS q "
            "WHERE project_id = :project_id "
            "AND text_tsv @@ q.tsq "
            "ORDER BY rank DESC LIMIT :limit"
        )
        result = await self._session.execute(
            statement, {"query": query, "project_id": project_id, "limit": limit}
        )
        return [(row.id, float(row.rank)) for row in result]
