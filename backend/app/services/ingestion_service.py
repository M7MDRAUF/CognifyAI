"""Ingestion pipeline: extract → chunk → persist (FR-DOC-002/003).

Phase 3 extends this pipeline with embedding generation and Qdrant
indexing before the document is marked as indexed. Reprocessing is
idempotent: existing chunks are replaced, never duplicated.
"""

import asyncio
import contextlib
import logging
import uuid
from collections.abc import Sequence
from datetime import datetime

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


class IngestionService:
    def __init__(
        self,
        session: SupportsCommit,
        documents: DocumentRepositoryLike,
        chunks: ChunkRepositoryLike,
        storage: FileStorage,
        chunking: ChunkingService,
        embeddings: EmbeddingService,
        qdrant: QdrantService,
    ) -> None:
        self._session = session
        self._documents = documents
        self._chunks = chunks
        self._storage = storage
        self._chunking = chunking
        self._embeddings = embeddings
        self._qdrant = qdrant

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

        # Idempotent reprocessing: drop existing rows and vectors first.
        await self._qdrant.delete_by_document(document.project_id, document.id)
        await self._chunks.delete_by_document(document.id)

        now = utc_now()
        rows = [self._build_chunk(document, draft, now) for draft in drafts]
        await self._chunks.add_all(rows)

        await self._index_chunks(document, rows, now)

        document.status = DocumentStatus.INDEXED
        document.updated_at = utc_now()
        await self._session.commit()
        logger.info(
            "Document ingested",
            extra={"event_type": "document_indexed", "latency_ms": 0},
        )

    async def _index_chunks(
        self, document: Document, rows: Sequence[Chunk], created_at: datetime
    ) -> None:
        """Embed one batch, write it, drop it, then take the next.

        Embedding the whole document first kept a vector for every chunk resident at once
        purely to build one proportional write. Streaming keeps one batch of vectors alive
        instead; the points, their ids and their payloads are unchanged, so what is stored
        is the same either way.
        """
        batch_size = self._embeddings.batch_size
        try:
            for start in range(0, len(rows), batch_size):
                batch = rows[start : start + batch_size]
                vectors = await self._embeddings.embed([chunk.text for chunk in batch])
                await self._qdrant.upsert_points(
                    [
                        self._build_point(document, chunk, vector, created_at)
                        for chunk, vector in zip(batch, vectors, strict=True)
                    ]
                )
        except Exception:
            # A batched write is not atomic, and the caller rolls the chunk rows back on
            # failure. Without this, a failure part-way would leave vectors behind that no
            # chunk row can hydrate -- state the single un-batched write never produced.
            with contextlib.suppress(QdrantOperationError):
                await self._qdrant.delete_by_document(document.project_id, document.id)
            raise

    @staticmethod
    def _build_chunk(document: Document, draft: ChunkDraft, created_at: datetime) -> Chunk:
        return Chunk(
            id=new_uuid(),
            project_id=document.project_id,
            document_id=document.id,
            chunk_index=draft.chunk_index,
            text=draft.text,
            char_start=draft.char_start,
            char_end=draft.char_end,
            page_number=draft.page_number,
            section_title=draft.section_title,
            token_estimate=draft.token_estimate,
            qdrant_point_id=new_uuid(),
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
