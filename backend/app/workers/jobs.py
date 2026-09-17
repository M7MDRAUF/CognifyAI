"""Background jobs. Each job owns a fresh session so request lifecycles
and job lifecycles never share transactional state. The Qdrant service and
LLM provider are shared/stateless and passed in from application resources."""

import logging
import uuid
from typing import cast

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agents.orchestrator import Orchestrator
from app.core.config import Settings
from app.integrations.llm.base import ChatProvider, EmbeddingProvider
from app.integrations.llm.router import LLMRouter
from app.integrations.qdrant.client import QdrantService
from app.repositories.chunk_repository import ChunkRepository
from app.repositories.document_repository import DocumentRepository
from app.repositories.event_repository import EventRepository
from app.repositories.project_repository import ProjectRepository
from app.repositories.query_repository import QueryRepository
from app.services.chunking_service import ChunkingService
from app.services.embedding_service import EmbeddingService
from app.services.event_bus import EventBus
from app.services.event_emitter import EventEmitter
from app.services.ingestion_service import IngestionService
from app.services.lexical_search_service import LexicalSearchService
from app.services.reranking_service import RerankingService
from app.services.retrieval_service import RetrievalService
from app.utils.files import FileStorage

logger = logging.getLogger(__name__)


def build_ingestion_service(
    session: AsyncSession,
    settings: Settings,
    qdrant: QdrantService,
    provider: EmbeddingProvider,
) -> IngestionService:
    return IngestionService(
        session=session,
        documents=DocumentRepository(session),
        chunks=ChunkRepository(session),
        storage=FileStorage(settings.upload_dir),
        chunking=ChunkingService(),
        embeddings=EmbeddingService(provider, settings.llm_embedding_dimensions),
        qdrant=qdrant,
    )


async def run_ingestion_job(
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    qdrant: QdrantService,
    provider: EmbeddingProvider,
    document_id: uuid.UUID,
) -> None:
    async with session_factory() as session:
        service = build_ingestion_service(session, settings, qdrant, provider)
        await service.ingest(document_id)


def build_orchestrator(
    session: AsyncSession,
    settings: Settings,
    qdrant: QdrantService,
    provider: EmbeddingProvider,
    bus: EventBus,
    query_run_id: uuid.UUID,
    *,
    chat: ChatProvider | None = None,
) -> Orchestrator:
    """``provider`` always drives retrieval's embeddings. ``chat`` — keyword-only, defaulting to
    ``provider`` — drives the agents' chat calls.

    Every existing (positional-only) caller passes one object — a ``FakeProvider`` in tests, an
    ``OpenAIProvider`` before the router existed — that is both an ``EmbeddingProvider`` and a
    ``ChatProvider``; the ``cast`` below documents that as the invariant those call sites rely on,
    rather than widening ``provider``'s declared type back to the full ``LLMProvider`` and losing
    the ability to pass a real embeddings-only client. ``run_query_job`` below is the one caller
    that does not rely on it: it always resolves and passes its own ``chat`` explicitly, so
    ``provider`` there can be — and is — the router's dedicated embedding client, while retrieval
    keeps using it and chat uses a different, independently-resolved provider.
    """
    chat_provider = chat if chat is not None else cast(ChatProvider, provider)
    chunks = ChunkRepository(session)
    retrieval = RetrievalService(
        qdrant=qdrant,
        embeddings=EmbeddingService(provider, settings.llm_embedding_dimensions),
        lexical=LexicalSearchService(chunks),
        chunks=chunks,
    )
    emitter = EventEmitter(session, EventRepository(session), bus, query_run_id)
    return Orchestrator(
        session=session,
        queries=QueryRepository(session),
        emitter=emitter,
        provider=chat_provider,
        retrieval=retrieval,
        reranking=RerankingService(chat_provider),
    )


async def run_query_job(
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    qdrant: QdrantService,
    router: LLMRouter,
    bus: EventBus,
    query_run_id: uuid.UUID,
) -> None:
    async with session_factory() as session:
        queries = QueryRepository(session)
        query_run = await queries.get(query_run_id)
        if query_run is None:  # pragma: no cover - created just before scheduling
            logger.error("Query run %s vanished before the workflow started", query_run_id)
            return
        project = await ProjectRepository(session).get(query_run.project_id)
        domain = project.domain if project is not None else ""
        objective = project.objective if project is not None else ""
        # `QueryService.create` already resolved and persisted `resolved_provider` for a
        # caller-selected model option; for a legacy request (no `model_option_id`) it is left
        # `NULL`, and `chat_for_provider` maps both `None` and an unrecognised value to the
        # router's default provider, so every row -- old or new -- keeps running.
        chat = router.chat_for_provider(query_run.resolved_provider)
        embeddings = router.embeddings()
        orchestrator = build_orchestrator(
            session, settings, qdrant, embeddings, bus, query_run_id, chat=chat
        )
        await orchestrator.run(query_run, domain, objective)
