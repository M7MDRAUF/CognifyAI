"""Embedding generation (FR-DOC-004).

Batches texts to the provider, validates that every returned vector has the
configured dimension before anything reaches Qdrant, and surfaces provider
failures as ``EmbeddingFailedError``.
"""

import logging
from collections.abc import Sequence

from app.core.errors import EmbeddingFailedError, LLMProviderError
from app.integrations.llm.base import EmbeddingProvider

logger = logging.getLogger(__name__)

DEFAULT_BATCH_SIZE = 64


class EmbeddingService:
    def __init__(
        self,
        provider: EmbeddingProvider,
        dimension: int,
        batch_size: int = DEFAULT_BATCH_SIZE,
    ) -> None:
        self._provider = provider
        self._dimension = dimension
        self._batch_size = batch_size

    @property
    def batch_size(self) -> int:
        """How many texts a caller should hand over at a time.

        ``embed`` batches the provider call but still returns every vector it was asked
        for, so it bounds the provider payload and nothing else. A caller that wants only
        one batch of vectors resident has to stream at this size.
        """
        return self._batch_size

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        vectors: list[list[float]] = []
        for start in range(0, len(texts), self._batch_size):
            batch = texts[start : start + self._batch_size]
            vectors.extend(await self._embed_batch(batch))
        return vectors

    async def embed_query(self, text: str) -> list[float]:
        vectors = await self.embed([text])
        return vectors[0]

    async def _embed_batch(self, batch: Sequence[str]) -> list[list[float]]:
        try:
            vectors = await self._provider.embed_texts(batch)
        except LLMProviderError as exc:
            raise EmbeddingFailedError(
                "Failed to generate embeddings from the LLM provider."
            ) from exc
        if len(vectors) != len(batch):
            raise EmbeddingFailedError(
                f"Embedding provider returned {len(vectors)} vectors for {len(batch)} inputs."
            )
        for vector in vectors:
            if len(vector) != self._dimension:
                raise EmbeddingFailedError(
                    f"Embedding dimension mismatch: expected {self._dimension}, "
                    f"got {len(vector)}. Check LLM_EMBEDDING_DIMENSIONS and the model."
                )
        return vectors
