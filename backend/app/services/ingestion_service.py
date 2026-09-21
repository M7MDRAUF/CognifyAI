"""Ingestion pipeline: extract → chunk → persist (FR-DOC-002/003).

Phase 3 extends this pipeline with embedding generation and Qdrant
indexing before the document is marked as indexed. Reprocessing is
idempotent: existing chunks are replaced, never duplicated, and a chunk
whose text is unchanged keeps the vector that was already paid for
instead of buying it again.
"""

import asyncio
import contextlib
import hashlib
import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from app.core.errors import (
    CognifyError,
    DocumentNotFoundError,
    ExtractionFailedError,
    QdrantOperationError,
)
from app.domain.enums import DocumentStatus
from app.domain.models import Chunk, Document
from app.integrations.parsers import extract_blocks
from app.integrations.qdrant.client import QdrantService
from app.integrations.qdrant.collections import ChunkPoint
from app.services.chunking_service import ChunkDraft, ChunkingService
from app.services.embedding_service import EmbeddingService
from app.services.interfaces import (
    ChunkRepositoryLike,
    DocumentRepositoryLike,
    SupportsCommit,
)
from app.utils.files import FileStorage
from app.utils.ids import new_uuid
from app.utils.time import utc_now

logger = logging.getLogger(__name__)

# Namespace for the derived ids below. Fixed and arbitrary: uuid5 needs one, and using our own
# keeps these ids from colliding with anything else derived from the same names.
_INGESTION_NAMESPACE = uuid.UUID("2f8a1f3c-5b0e-4f7a-9c3d-6d1b0a4e77c5")


def _derive_id(name: str) -> uuid.UUID:
    return uuid.uuid5(_INGESTION_NAMESPACE, name)


def _text_digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class IngestionChunkRepository(ChunkRepositoryLike, Protocol):
    """``ChunkRepositoryLike`` plus the one read only this pipeline performs.

    Kept here instead of widening ``ChunkRepositoryLike``: no other service needs a
    document's stored point ids, and the narrower protocol is what every other consumer of
    the chunk repository should keep being able to satisfy.
    """

    async def point_ids_by_document(self, document_id: uuid.UUID) -> set[uuid.UUID]: ...


@dataclass(frozen=True)
class _ChunkPlan:
    """What this run will store, split by what it still has to buy.

    ``rows`` is every chunk of the new document text; ``fresh`` is the subset with no usable
    vector yet, and is the only part that reaches the provider. ``stale_point_ids`` are the
    points the previous version of this document left behind that nothing now refers to.
    """

    rows: list[Chunk]
    fresh: list[Chunk]
    reused: int
    stale_point_ids: list[uuid.UUID]


class IngestionService:
    def __init__(
        self,
        session: SupportsCommit,
        documents: DocumentRepositoryLike,
        chunks: IngestionChunkRepository,
        storage: FileStorage,
        chunking: ChunkingService,
        embeddings: EmbeddingService,
        qdrant: QdrantService,
        embedding_identity: str | None = None,
    ) -> None:
        """``embedding_identity`` names the vector space ``embeddings`` produces into.

        It is what makes reuse safe rather than merely cheap: a stored vector may only be
        reused for text that is byte-identical *and* was embedded by the same model, at the
        same dimension, by the same vendor. That cannot be read back off a vector -- two
        models can share a dimension -- so the caller that configured the provider states it,
        and every derived point id is bound to it. ``None`` means the caller did not state
        one, and nothing is reused: an unknown vector space is treated as a different one.
        """
        self._session = session
        self._documents = documents
        self._chunks = chunks
        self._storage = storage
        self._chunking = chunking
        self._embeddings = embeddings
        self._qdrant = qdrant
        self._embedding_identity = embedding_identity

    async def ingest(self, document_id: uuid.UUID) -> None:
        """Process one document; failures are persisted, never raised past here."""
        document = await self._documents.get(document_id)
        if document is None:
            raise DocumentNotFoundError(f"Document {document_id} does not exist.")
        document.status = DocumentStatus.PROCESSING
        document.error_message = None
        document.updated_at = utc_now()
        await self._session.commit()
        try:
            await self._run_pipeline(document)
        except Exception as exc:
            await self._session.rollback()
            await self._mark_failed(document_id, exc)

    async def _run_pipeline(self, document: Document) -> None:
        content = self._storage.read(document.project_id, document.filename)
        extension = document.filename.rsplit(".", maxsplit=1)[-1].lower()

        # Parsing and chunking are synchronous and CPU-bound. Called inline they hold the
        # single uvicorn event loop for their whole duration -- ingestion runs as a
        # Starlette BackgroundTask on that loop -- so no route, SSE stream or healthcheck
        # is served meanwhile. The offload gives the loop a scheduling point either way.
        def parse_and_chunk() -> list[ChunkDraft]:
            blocks = extract_blocks(content, extension)
            return self._chunking.build_chunks(blocks)

        drafts = await asyncio.to_thread(parse_and_chunk)
        if not drafts:
            raise ExtractionFailedError("Document produced no usable text chunks.")

        now = utc_now()
        plan = await self._plan_chunks(document, drafts, now)

        # Idempotent reprocessing: drop existing rows and vectors first. The vectors are the
        # exception once anything is being reused, because a document-wide delete would throw
        # away exactly the points this run is not re-buying. In that case the points that are
        # genuinely gone are removed *after* the new ones are written instead, so a failure
        # part-way leaves the old index intact for the chunk rows the rollback restores.
        stale_point_ids: Sequence[uuid.UUID] = plan.stale_point_ids
        if plan.reused == 0:
            await self._qdrant.delete_by_document(document.project_id, document.id)
            stale_point_ids = ()
        await self._chunks.delete_by_document(document.id)
        await self._chunks.add_all(plan.rows)

        await self._index_chunks(document, plan.fresh, now, stale_point_ids)

        document.status = DocumentStatus.INDEXED
        document.updated_at = utc_now()
        await self._session.commit()
        logger.info(
            "Document ingested",
            extra={
                "event_type": "document_indexed",
                "latency_ms": 0,
                "chunks_embedded": len(plan.fresh),
                "chunks_reused": plan.reused,
            },
        )

    async def _plan_chunks(
        self, document: Document, drafts: Sequence[ChunkDraft], created_at: datetime
    ) -> _ChunkPlan:
        """Work out which drafts already have a vector that is still valid for them.

        The identity of a chunk's vector is the whole of what produced it: the vector space
        (``embedding_identity`` plus the collection the point lives in), the document, the
        exact text, and which occurrence of that text this is. Both derived ids below are
        ``uuid5`` over that tuple, so ``qdrant_point_id`` equality *is* the reuse test -- a
        changed model, a changed collection or a changed character all produce a different
        id and therefore a fresh embedding, with no extra column to keep in step. Rows
        written before ids were derived carry random ones, so they match nothing and are
        re-embedded exactly once.

        The occurrence ordinal is load-bearing, not a detail: a document can legitimately
        produce two identical chunks, and without it they would collapse onto one point and
        one chunk row, losing a chunk the un-derived pipeline stored.
        """
        if self._embedding_identity is None:
            unkeyed = [
                self._build_chunk(document, draft, created_at, new_uuid(), new_uuid())
                for draft in drafts
            ]
            return _ChunkPlan(rows=unkeyed, fresh=unkeyed, reused=0, stale_point_ids=[])

        stored = await self._chunks.point_ids_by_document(document.id)
        vector_space = f"{self._embedding_identity}|{self._qdrant.collection_name}"
        rows: list[Chunk] = []
        fresh: list[Chunk] = []
        reused: set[uuid.UUID] = set()
        occurrences: dict[str, int] = {}
        for draft in drafts:
            digest = _text_digest(draft.text)
            ordinal = occurrences.get(digest, 0)
            occurrences[digest] = ordinal + 1
            suffix = f"{document.id}|{digest}|{ordinal}"
            chunk_id = _derive_id(f"chunk|{suffix}")
            point_id = _derive_id(f"point|{vector_space}|{suffix}")
            row = self._build_chunk(document, draft, created_at, chunk_id, point_id)
            rows.append(row)
            if point_id in stored:
                reused.add(point_id)
            else:
                fresh.append(row)
        return _ChunkPlan(
            rows=rows,
            fresh=fresh,
            reused=len(reused),
            stale_point_ids=sorted(stored - reused),
        )

    async def _index_chunks(
        self,
        document: Document,
        rows: Sequence[Chunk],
        created_at: datetime,
        stale_point_ids: Sequence[uuid.UUID],
    ) -> None:
        """Embed one batch, write it, drop it, then take the next.

        Embedding the whole document first kept a vector for every chunk resident at once
        purely to build one proportional write. Streaming keeps one batch of vectors alive
        instead; the points, their ids and their payloads are unchanged, so what is stored
        is the same either way.

        ``rows`` is only the chunks that still need buying, so a reprocess of unchanged text
        runs this loop zero times and issues no provider request and no write at all.
        """
        batch_size = self._embeddings.batch_size
        written: list[uuid.UUID] = []
        try:
            for start in range(0, len(rows), batch_size):
                batch = rows[start : start + batch_size]
                vectors = await self._embeddings.embed([chunk.text for chunk in batch])
                points = [
                    self._build_point(document, chunk, vector, created_at)
                    for chunk, vector in zip(batch, vectors, strict=True)
                ]
                # Recorded before the write, not after: ``upsert_points`` batches internally
                # and can fail with part of this batch already stored.
                written.extend(point.point_id for point in points)
                await self._qdrant.upsert_points(points)
            await self._qdrant.delete_points(stale_point_ids)
        except Exception:
            # A batched write is not atomic, and the caller rolls the chunk rows back on
            # failure. Without this, a failure part-way would leave vectors behind that no
            # chunk row can hydrate -- state the single un-batched write never produced.
            # Only what this run wrote is removed: the points it reused still belong to the
            # rows the rollback restores.
            with contextlib.suppress(QdrantOperationError):
                await self._qdrant.delete_points(written)
            raise

    @staticmethod
    def _build_chunk(
        document: Document,
        draft: ChunkDraft,
        created_at: datetime,
        chunk_id: uuid.UUID,
        point_id: uuid.UUID,
    ) -> Chunk:
        return Chunk(
            id=chunk_id,
            project_id=document.project_id,
            document_id=document.id,
            chunk_index=draft.chunk_index,
            text=draft.text,
            char_start=draft.char_start,
            char_end=draft.char_end,
            page_number=draft.page_number,
            section_title=draft.section_title,
            token_estimate=draft.token_estimate,
            qdrant_point_id=point_id,
            created_at=created_at,
        )

    @staticmethod
    def _build_point(
        document: Document, chunk: Chunk, vector: list[float], created_at: datetime
    ) -> ChunkPoint:
        point_id = chunk.qdrant_point_id
        if point_id is None:  # pragma: no cover - set in _build_chunk
            point_id = new_uuid()
        return ChunkPoint(
            point_id=point_id,
            vector=vector,
            project_id=document.project_id,
            document_id=document.id,
            chunk_id=chunk.id,
            chunk_index=chunk.chunk_index,
            source_filename=document.original_filename,
            page_number=chunk.page_number,
            section_title=chunk.section_title,
            created_at=created_at.isoformat(),
        )

    async def _mark_failed(self, document_id: uuid.UUID, exc: Exception) -> None:
        logger.exception("Ingestion failed")
        message = (
            exc.message
            if isinstance(exc, CognifyError)
            else ("Unexpected error while processing the document.")
        )
        document = await self._documents.get(document_id)
        if document is None:  # pragma: no cover - deleted mid-flight
            return
        document.status = DocumentStatus.FAILED
        document.error_message = message
        document.updated_at = utc_now()
        await self._session.commit()
