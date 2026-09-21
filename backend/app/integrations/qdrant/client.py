"""Typed wrapper around the Qdrant client.

Application code never touches the raw client: every operation goes
through ``QdrantService`` so failures surface as ``QdrantOperationError``
and every search is forced to carry a project filter.
"""

import uuid
from collections.abc import Sequence
from typing import Protocol, cast

from qdrant_client import AsyncQdrantClient
from qdrant_client.http.models import QueryResponse, ScoredPoint
from qdrant_client.models import (
    CollectionInfo,
    Distance,
    FieldCondition,
    Filter,
    MatchValue,
    PayloadSchemaType,
    PointIdsList,
    PointStruct,
    UpdateResult,
    VectorParams,
)

from app.core.errors import QdrantOperationError
from app.integrations.qdrant.collections import (
    PAYLOAD_INDEXES,
    VECTOR_NAME,
    ChunkPoint,
    SemanticHit,
)

# The request body must never grow with the size of the uploaded document. qdrant-client
# serialises an upsert into one JSON ``str`` and httpx then encodes that into one ``bytes``,
# both live at the same time, and neither library caps a request body -- so an un-batched
# write turned a document into a proportional body plus two full copies of it. 64 matches
# the embedding batch size, so the streaming pipeline issues one write per embedded batch,
# and it is what the client's own ``upload_points`` helper defaults to.
UPSERT_BATCH_SIZE = 64


class QdrantClientLike(Protocol):
    """Subset of the async Qdrant client used by the application."""

    async def get_collections(self) -> object: ...

    async def collection_exists(self, collection_name: str) -> bool: ...

    async def get_collection(self, collection_name: str) -> CollectionInfo: ...

    async def create_collection(
        self, collection_name: str, vectors_config: dict[str, VectorParams]
    ) -> bool: ...

    async def create_payload_index(
        self, collection_name: str, field_name: str, field_schema: PayloadSchemaType
    ) -> object: ...

    async def upsert(self, collection_name: str, points: Sequence[PointStruct]) -> UpdateResult: ...

    async def query_points(
        self,
        collection_name: str,
        query: list[float],
        using: str,
        query_filter: Filter,
        limit: int,
        with_payload: bool,
    ) -> QueryResponse: ...

    async def delete(
        self, collection_name: str, points_selector: Filter | PointIdsList
    ) -> UpdateResult: ...

    async def close(self) -> None: ...


def build_qdrant_client(url: str) -> QdrantClientLike:
    """Build the Qdrant client from ``QDRANT_URL``.

    Supports an embedded in-process store for local development without a Qdrant
    server (no Docker required): ``:memory:`` for an ephemeral store, or
    ``local:<path>`` for a persistent on-disk store. Any other value is treated
    as an HTTP URL. The cast is the single typed boundary around the SDK, whose
    signatures are broader than the narrow surface the app uses.
    """
    stripped = url.strip()
    if stripped in {":memory:", "memory", "embedded"}:
        return cast(QdrantClientLike, AsyncQdrantClient(location=":memory:"))
    if stripped.startswith("local:"):
        return cast(QdrantClientLike, AsyncQdrantClient(path=stripped.removeprefix("local:")))
    return cast(QdrantClientLike, AsyncQdrantClient(url=stripped))


def _project_filter(project_id: uuid.UUID, document_id: uuid.UUID | None = None) -> Filter:
    conditions = [
        FieldCondition(key="project_id", match=MatchValue(value=str(project_id))),
    ]
    if document_id is not None:
        conditions.append(
            FieldCondition(key="document_id", match=MatchValue(value=str(document_id)))
        )
    return Filter(must=list(conditions))


class QdrantService:
    def __init__(self, client: QdrantClientLike, collection_name: str) -> None:
        self._client = client
        self.collection_name = collection_name

    async def check_ready(self) -> bool:
        try:
            await self._client.get_collections()
        except Exception:
            return False
        return True

    async def ensure_collection(self, dimension: int) -> None:
        """Create the collection if missing; fail fast on dimension mismatch."""
        try:
            exists = await self._client.collection_exists(self.collection_name)
            if not exists:
                await self._client.create_collection(
                    self.collection_name,
                    vectors_config={
                        VECTOR_NAME: VectorParams(size=dimension, distance=Distance.COSINE)
                    },
                )
                for field_name, field_schema in PAYLOAD_INDEXES:
                    await self._client.create_payload_index(
                        self.collection_name, field_name, field_schema
                    )
                return
            existing = await self._existing_dimension()
        except QdrantOperationError:
            raise
        except Exception as exc:
            raise QdrantOperationError(f"Qdrant collection setup failed: {exc}") from exc
        if existing != dimension:
            raise QdrantOperationError(
                f"Qdrant collection '{self.collection_name}' has vector dimension "
                f"{existing}, but LLM_EMBEDDING_DIMENSIONS is {dimension}. Refusing to "
                "start; reindex into a fresh collection or fix the configuration."
            )

    async def upsert_points(self, points: Sequence[ChunkPoint]) -> None:
        """Write points in fixed-size batches, in order.

        Batching is what keeps the request bounded; it is not a performance tweak. Points
        are written in their given order and nothing about a point changes, so the stored
        result is identical to a single write of the same sequence.
        """
        for start in range(0, len(points), UPSERT_BATCH_SIZE):
            structs = [
                PointStruct(
                    id=str(point.point_id),
                    vector={VECTOR_NAME: point.vector},
                    payload=point.payload(),
                )
                for point in points[start : start + UPSERT_BATCH_SIZE]
            ]
            try:
                await self._client.upsert(self.collection_name, structs)
            except Exception as exc:
                raise QdrantOperationError(f"Qdrant upsert failed: {exc}") from exc

    async def search(
        self,
        project_id: uuid.UUID,
        query_vector: list[float],
        limit: int,
        document_id: uuid.UUID | None = None,
    ) -> list[SemanticHit]:
        try:
            response = await self._client.query_points(
                collection_name=self.collection_name,
                query=query_vector,
                using=VECTOR_NAME,
                query_filter=_project_filter(project_id, document_id),
                limit=limit,
                with_payload=True,
            )
        except Exception as exc:
            raise QdrantOperationError(f"Qdrant search failed: {exc}") from exc
        return [_to_hit(point) for point in response.points]

    async def delete_by_project(self, project_id: uuid.UUID) -> None:
        await self._delete(_project_filter(project_id))

    async def delete_by_document(self, project_id: uuid.UUID, document_id: uuid.UUID) -> None:
        await self._delete(_project_filter(project_id, document_id))

    async def delete_points(self, point_ids: Sequence[uuid.UUID]) -> None:
        """Delete exactly these points, in bounded batches.

        The filter deletes above remove everything under a project or a document. This is the
        targeted counterpart the ingestion pipeline needs, because a reprocess that keeps a
        document's unchanged vectors must remove only the points whose text is gone -- a
        document-wide delete would throw away precisely what was not re-bought. Batched at
        ``UPSERT_BATCH_SIZE`` for the same reason writes are: the request body must not grow
        with the size of the document. Ids that no longer exist are ignored by Qdrant, which
        is what makes this safe to use as a compensating delete after a partial write.
        """
        for start in range(0, len(point_ids), UPSERT_BATCH_SIZE):
            batch = point_ids[start : start + UPSERT_BATCH_SIZE]
            selector = PointIdsList(points=[str(point_id) for point_id in batch])
            try:
                await self._client.delete(self.collection_name, selector)
            except Exception as exc:
                raise QdrantOperationError(f"Qdrant delete failed: {exc}") from exc

    async def _delete(self, points_selector: Filter) -> None:
        try:
            await self._client.delete(self.collection_name, points_selector)
        except Exception as exc:
            raise QdrantOperationError(f"Qdrant delete failed: {exc}") from exc

    async def _existing_dimension(self) -> int:
        info = await self._client.get_collection(self.collection_name)
        vectors = info.config.params.vectors
        if not isinstance(vectors, dict) or VECTOR_NAME not in vectors:
            raise QdrantOperationError(
                f"Qdrant collection '{self.collection_name}' is missing the named vector "
                f"'{VECTOR_NAME}'."
            )
        return vectors[VECTOR_NAME].size

    async def close(self) -> None:
        await self._client.close()


def _to_hit(point: ScoredPoint) -> SemanticHit:
    payload = point.payload or {}
    chunk_id_raw = payload.get("chunk_id")
    if not isinstance(chunk_id_raw, str):
        raise QdrantOperationError("Qdrant search result is missing a chunk_id payload field.")
    return SemanticHit(chunk_id=uuid.UUID(chunk_id_raw), score=point.score)
