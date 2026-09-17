"""Background jobs. Each job owns a fresh session so request lifecycles
and job lifecycles never share transactional state. The Qdrant service and
LLM provider are shared/stateless and passed in from application resources.

``run_query_job`` (Phase 5) runs the actual workflow as an *inner* ``asyncio.Task`` registered
with a ``RunRegistry``, rather than running it inline. That inner task is what a
``POST /queries/{id}/cancel`` request cancels; ``run_query_job`` itself keeps being scheduled the
same way it always was (as a Starlette ``BackgroundTasks`` entry -- see ``routes/queries.py``), so
callers and the integration-test scheduling semantics they depend on see no difference. See
``_execute_workflow`` and ``_mark_cancelled`` below for the split.
"""

import asyncio
import logging
import time
import uuid
from typing import cast

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agents.orchestrator import UNEXPECTED_FAILURE_MESSAGE, Orchestrator
from app.core.config import Settings
from app.core.errors import CognifyError
from app.domain.enums import EventType, QueryRunStatus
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
from app.services.event_bus import TERMINAL_QUERY_RUN_STATUSES, EventBus
from app.services.event_emitter import EventEmitter
from app.services.ingestion_service import IngestionService
from app.services.lexical_search_service import LexicalSearchService
from app.services.reranking_service import RerankingService
from app.services.retrieval_service import RetrievalService
from app.services.run_registry import RunRegistry
from app.utils.files import FileStorage

logger = logging.getLogger(__name__)

# How long the orphan guard below keeps waiting for a cancelled workflow to unwind. Bounded so
# a wedged provider call cannot hold up process teardown indefinitely.
_DRAIN_TIMEOUT_SECONDS = 5.0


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
    registry: RunRegistry,
    query_run_id: uuid.UUID,
) -> None:
    """Scheduled exactly as before (see the module docstring); the only change is that the
    workflow itself now runs as an inner, independently-cancellable task.

    ``asyncio.wait([task])`` -- not a bare ``await task`` -- is deliberate: a bare await raises
    ``CancelledError`` identically whether *this* coroutine was cancelled (e.g. application
    shutdown, while Starlette is tearing down background tasks) or the *inner* task was
    cancelled by a ``/cancel`` request, so wrapping it in ``try/except CancelledError`` could not
    tell those apart -- and would risk swallowing a genuine shutdown cancellation. ``asyncio.wait``
    never raises or re-propagates the inner task's outcome, so that outcome is interrogated
    explicitly below via ``task.cancelled()``/``task.exception()`` once it is known to be this
    task's own outcome, and a cancellation of *this* coroutine (which does not resolve
    ``asyncio.wait``'s awaited task) instead propagates straight out of the ``try`` block, past
    the code below, exactly like any other cancellation would -- except that ``asyncio.wait``
    itself does *not* cancel the futures it was waiting on when it is the one cancelled, so a bare
    ``try/finally`` around it would orphan ``task``: still running, still billing, and now
    unreachable by any future cancel since the ``finally`` below is about to discard its registry
    entry. The nested ``except BaseException`` exists solely to close that gap: on the way out, it
    cancels ``task`` itself and waits for it to actually finish unwinding before letting this
    coroutine's own cancellation continue propagating -- see ``_drain`` for why that wait has to
    absorb further cancellations to actually hold.
    """
    started = time.monotonic()
    task: asyncio.Task[None] = asyncio.create_task(
        _execute_workflow(session_factory, settings, qdrant, router, bus, query_run_id)
    )
    registry.register(query_run_id, task)
    try:
        try:
            await asyncio.wait([task])
        except BaseException:
            task.cancel()
            await _drain(task, query_run_id)
            raise
    finally:
        registry.discard(query_run_id, task)

    # `consume_cancel_requested` must run (and its result be honoured) even when `task.cancelled()`
    # is `False`: a `CancelledError` that arrives while a DB statement is in flight can be
    # *replaced* by an ordinary exception raised while `AsyncSession.__aexit__` rolls back (see
    # `RunRegistry`'s docstring) -- at that point `task.cancelled()` reports `False` even though a
    # cancel genuinely was requested and delivered. Without tracking that separately, the run
    # would sit at `RUNNING` forever: no terminal event, and the SSE stream never closes for a
    # client this process already answered 202.
    cancel_requested = registry.consume_cancel_requested(query_run_id)
    if task.cancelled():
        await _mark_cancelled(session_factory, bus, query_run_id, started)
    else:
        exc = task.exception()
        if cancel_requested:
            await _mark_cancelled(session_factory, bus, query_run_id, started)
        elif exc is not None:
            # `Orchestrator.run` catches `CognifyError` and `Exception` internally and never
            # re-raises (it always resolves via `_fail`), so the only way `task` lands here, not
            # cancelled, with no cancel on record, and still holding an exception, is a failure
            # outside that try -- e.g. the session/repository calls at the top of
            # `_execute_workflow`, or a provider client that fails to resolve credentials.
            # Re-raising (rather than swallowing) keeps it visible the same way an uncaught
            # background-task exception always was before this refactor -- but on its own it
            # left the run at `RUNNING` forever, since no writer covers this path: no terminal
            # event, the SSE stream never closing for a client this process already answered
            # 202, and `POST /cancel` answering 409 so the user cannot even clear it. Record the
            # terminal outcome first, then re-raise.
            await _mark_failed(session_factory, bus, query_run_id, started, exc)
            raise exc


async def _drain(task: asyncio.Task[None], query_run_id: uuid.UUID) -> None:
    """Waits for an already-cancelled ``task`` to finish unwinding, absorbing cancellations
    delivered to *this* coroutine while it waits.

    A plain ``await asyncio.wait([task])`` is not enough, because this runs precisely when the
    current task is being cancelled. ``app.main`` installs ``BaseHTTPMiddleware``, so every
    ``BackgroundTasks`` entry runs inside an anyio cancel scope, and anyio re-delivers its
    cancellation on every loop iteration until the task leaves the scope -- so the *second*
    delivery aborts the wait and ``run_query_job`` returns with the workflow still mid-unwind:
    an ``AsyncSession.__aexit__`` rollback racing the lifespan's ``engine.dispose()`` and the
    router's closed HTTP pools, its registry entry already discarded. Absorbing the extra
    deliveries is safe because the caller re-raises its own cancellation the moment this
    returns; the deadline keeps a wedged provider call from blocking teardown forever.
    """
    deadline = time.monotonic() + _DRAIN_TIMEOUT_SECONDS
    while not task.done():
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            logger.warning(
                "Workflow task for query run %s did not unwind within %ss; abandoning it",
                query_run_id,
                _DRAIN_TIMEOUT_SECONDS,
            )
            return
        try:
            await asyncio.wait([task], timeout=remaining)
        except asyncio.CancelledError:
            continue


async def _execute_workflow(
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    qdrant: QdrantService,
    router: LLMRouter,
    bus: EventBus,
    query_run_id: uuid.UUID,
) -> None:
    """The workflow body that used to be ``run_query_job`` itself. Unchanged in substance --
    only pulled out so ``run_query_job`` can run it as a task it can cancel independently."""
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


async def _mark_cancelled(
    session_factory: async_sessionmaker[AsyncSession],
    bus: EventBus,
    query_run_id: uuid.UUID,
    started: float,
) -> None:
    """Writes the cancelled outcome from a fresh session.

    The inner task's own session was interrupted by ``CancelledError`` at whatever ``await`` was
    in flight -- possibly mid-transaction -- so it may be left unusable; reusing it here would
    risk operating on a broken connection. A new session from the factory has none of that
    history.

    The re-read below applies the same terminal-state guard every other writer uses
    (``TERMINAL_QUERY_RUN_STATUSES``): ``Orchestrator._finish`` commits ``status=COMPLETED`` and
    only *then* awaits ``emit(ANSWER_COMPLETED)`` -- another real INSERT plus COMMIT -- and
    ``_fail`` has the same shape for ``FAILED``. For that whole window ``task.done()`` is still
    ``False``, so a ``/cancel`` request racing in right then still succeeds and a
    ``CancelledError`` can land on that trailing emit, *after* the terminal status is already
    durably committed. Without this guard, this function would overwrite that committed
    outcome -- answer, citations, evaluation, provenance all already persisted -- with
    ``CANCELLED``, clobbering ``latency_ms`` and leaving two terminal events in the run's
    history. (A run left terminal-but-eventless by that race still ends the SSE stream: the
    stream reads the run's status too -- see ``app.api.routes.events``.)
    """
    async with session_factory() as session:
        queries = QueryRepository(session)
        query_run = await queries.get(query_run_id)
        if query_run is None:  # pragma: no cover - vanished mid-flight
            return
        if query_run.status in TERMINAL_QUERY_RUN_STATUSES:
            return
        query_run.status = QueryRunStatus.CANCELLED
        query_run.latency_ms = int((time.monotonic() - started) * 1000)
        await session.commit()
        emitter = EventEmitter(session, EventRepository(session), bus, query_run_id)
        await emitter.emit(EventType.WORKFLOW_CANCELLED, "The run was cancelled.")


async def _mark_failed(
    session_factory: async_sessionmaker[AsyncSession],
    bus: EventBus,
    query_run_id: uuid.UUID,
    started: float,
    exc: BaseException,
) -> None:
    """Writes the failed outcome for an exception raised *outside* ``Orchestrator.run``.

    Same shape as ``_mark_cancelled`` above, for the same reasons: a fresh session, because the
    inner task's own one may be unusable, and the shared terminal-state guard, because the row
    may already have been resolved by a writer that did get a turn.

    Never raises. The exception being recorded here is the one the caller is about to re-raise,
    and the likeliest cause of a failure *in* this function -- an unreachable database -- is
    also a likely cause of ``exc`` itself; losing the original to a secondary error would trade
    a visible failure for a confusing one.
    """
    message = exc.message if isinstance(exc, CognifyError) else UNEXPECTED_FAILURE_MESSAGE
    try:
        async with session_factory() as session:
            queries = QueryRepository(session)
            query_run = await queries.get(query_run_id)
            if query_run is None:
                return
            if query_run.status in TERMINAL_QUERY_RUN_STATUSES:
                return
            query_run.status = QueryRunStatus.FAILED
            query_run.error_message = message
            query_run.latency_ms = int((time.monotonic() - started) * 1000)
            await session.commit()
            emitter = EventEmitter(session, EventRepository(session), bus, query_run_id)
            await emitter.emit(EventType.WORKFLOW_FAILED, message)
    except Exception:
        logger.exception(
            "Could not record the failed outcome for query run %s; re-raising the original "
            "failure regardless",
            query_run_id,
        )
