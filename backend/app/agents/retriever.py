"""Retriever agent (FR-AGENT-002).

Executes hybrid retrieval for each planned query, pools and deduplicates the
candidates, then reranks to the final context. Uses the retrieval services
(SDD: agents never touch Qdrant directly).
"""

import uuid
from collections.abc import Sequence

from app.domain.enums import RetrievalMode
from app.services.reranking_service import RerankingService
from app.services.retrieval_service import RetrievalService
from app.services.retrieval_types import RetrievedChunk


class RetrieverAgent:
    def __init__(self, retrieval: RetrievalService, reranking: RerankingService) -> None:
        self._retrieval = retrieval
        self._reranking = reranking

    async def retrieve(
        self,
        project_id: uuid.UUID,
        queries: Sequence[str],
        mode: RetrievalMode,
        rerank_question: str,
    ) -> list[RetrievedChunk]:
        pooled: dict[str, RetrievedChunk] = {}
        for query in queries:
            for candidate in await self._retrieval.retrieve(project_id, query, mode):
                key = str(candidate.chunk_id)
                existing = pooled.get(key)
                if existing is None or candidate.hybrid_score > existing.hybrid_score:
                    pooled[key] = candidate
        merged = sorted(pooled.values(), key=lambda chunk: chunk.hybrid_score, reverse=True)
        return await self._reranking.rerank(rerank_question, merged)
