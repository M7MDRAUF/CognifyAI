"""Query lifecycle (FR-CHAT-001): create a QueryRun, expose results.

The orchestrator runs as a background task; this service only creates the
running QueryRun and reads results back. A query is rejected if the project
has no indexed content to retrieve from.
"""

import uuid

from app.core.errors import (
    ConflictError,
    InvalidModelOptionError,
    ModelOptionUnavailableError,
    ProjectNotFoundError,
    QueryRunNotCancellableError,
    QueryRunNotFoundError,
)
from app.domain.enums import QueryRunStatus
from app.domain.models import QueryRun
from app.integrations.llm.router import LLMRouter
from app.repositories.project_repository import ProjectRepository
from app.repositories.query_repository import QueryRepository
from app.schemas.queries import (
    AgentRunRead,
    CitationRead,
    EvaluationRead,
    QueryCreate,
    QueryRunDetail,
    QueryRunRead,
)
from app.services import event_bus
from app.services.interfaces import SupportsCommit
from app.services.run_registry import RunRegistry
from app.utils.ids import new_uuid
from app.utils.time import utc_now

# Re-exported, not redefined. `event_bus` owns the one statement of "this run is over", because
# it is the module that has to map each terminal status to its terminal event; `jobs.py`,
# `orchestrator.py` and the SSE route already read it from there. A second frozenset here was
# equal to that one, which is precisely the failure mode worth removing -- a duplicate stays equal
# right up until someone adds a status to one of them, and then the divergence is silent.
TERMINAL_QUERY_RUN_STATUSES = event_bus.TERMINAL_QUERY_RUN_STATUSES


class QueryService:
    def __init__(
        self,
        session: SupportsCommit,
        projects: ProjectRepository,
        queries: QueryRepository,
        llm: LLMRouter,
        registry: RunRegistry,
    ) -> None:
        self._session = session
        self._projects = projects
        self._queries = queries
        self._llm = llm
        self._registry = registry

    async def create(self, project_id: uuid.UUID, data: QueryCreate) -> QueryRun:
        project = await self._projects.get(project_id)
        if project is None:
            raise ProjectNotFoundError(f"Project {project_id} does not exist.")
        stats = await self._projects.stats(project_id)
        if stats.chunk_count == 0:
            raise ConflictError(
                "This project has no indexed documents yet. Upload and index documents "
                "before asking a question."
            )

        # `resolved_provider`/`resolved_model_name` hold the *selected* model from creation
        # (set here, from `model_option_id`) and the *actual* model from completion (set by
        # the orchestrator's `_finish`); for a completed run the two agree. A legacy request
        # with no `model_option_id` leaves both `None` here, exactly as before this feature.
        answer_model = data.answer_model
        resolved_provider: str | None = None
        resolved_model_name: str | None = None
        if data.model_option_id is not None:
            entry = self._llm.find_model(data.model_option_id)
            if entry is None:
                if self._provider_prefix_is_unavailable(data.model_option_id):
                    raise ModelOptionUnavailableError(
                        f"Model option {data.model_option_id!r} is not currently available."
                    )
                raise InvalidModelOptionError(f"Unknown model option {data.model_option_id!r}.")
            answer_model = entry.tier
            resolved_provider = entry.provider.value
            resolved_model_name = entry.model
        elif not self._llm.available_models():
            # A request that names no model runs on whatever the deployment provides. When the
            # catalogue is empty there is nothing to run it on, and accepting it anyway is how a
            # query used to be created, queued, dispatched to a background worker and only then
            # fail -- after the worker had resolved a live client and billed the vendor the API
            # was simultaneously reporting as unavailable. Reject it here, where there is still
            # a caller to tell.
            #
            # The test is `available_models()`, not `is_live()`: `is_live()` is deliberately
            # False in fake/offline mode (no *real* provider will be called), but fake mode is a
            # working configuration that answers queries, and its two synthetic entries keep the
            # catalogue non-empty. This rejects exactly the case where nothing at all can serve
            # the request.
            #
            # `ModelOptionUnavailableError` (409 `model_option_unavailable`) rather than a new
            # code: it is the same condition the branch above already returns for a *named*
            # option whose provider is unavailable, so a client that handles "the model you
            # asked for is not available right now" needs no new case, and the alternative --
            # 400 `invalid_model_option` -- would be a lie, since nothing about the request is
            # malformed.
            raise ModelOptionUnavailableError(
                "No language model is currently available to answer this question. The server "
                "has no provider configured, or every configured provider is disabled."
            )

        query_run = QueryRun(
            id=new_uuid(),
            project_id=project_id,
            question=data.question,
            normalized_question="",
            retrieval_mode=data.retrieval_mode,
            response_style=data.response_style,
            answer_model=answer_model,
            status=QueryRunStatus.RUNNING,
            latency_ms=0,
            resolved_provider=resolved_provider,
            resolved_model_name=resolved_model_name,
            created_at=utc_now(),
        )
        await self._queries.add(query_run)
        await self._session.commit()
        return query_run

    def _provider_prefix_is_unavailable(self, option_id: str) -> bool:
        """True when ``option_id`` names a real, currently-unavailable provider.

        Distinguishes "known but unavailable" (409) from "unknown" (400): only the provider
        prefix has to name a real ``LLMProviderName`` that is missing credentials or disabled
        -- the model suffix is not re-validated here, since an unavailable provider's model
        catalogue cannot be resolved without credentials anyway.
        """
        provider_prefix, _, _ = option_id.partition(":")
        return any(
            availability.provider.value == provider_prefix and not availability.available
            for availability in self._llm.provider_availability()
        )

    async def list_for_project(self, project_id: uuid.UUID) -> list[QueryRun]:
        if await self._projects.get(project_id) is None:
            raise ProjectNotFoundError(f"Project {project_id} does not exist.")
        return await self._queries.list_by_project(project_id)

    async def get_query_run(self, query_run_id: uuid.UUID) -> QueryRun:
        query_run = await self._queries.get(query_run_id)
        if query_run is None:
            raise QueryRunNotFoundError(f"Query run {query_run_id} does not exist.")
        return query_run

    async def cancel(self, query_run_id: uuid.UUID) -> QueryRun:
        """Requests cancellation of a running query.

        404s via ``get_query_run`` when the id is unknown. 409s (``QueryRunNotCancellableError``)
        when the run is already in a terminal state, or when it exists and is ``RUNNING`` but this
        process has no matching task in its ``RunRegistry`` -- either it finished between the
        status check and the registry check, or it is running on a different worker process (see
        ``RunRegistry``'s docstring). The actual status transition to ``CANCELLED`` happens later,
        asynchronously, once the cancelled task unwinds -- see ``app.workers.jobs``.
        """
        query_run = await self.get_query_run(query_run_id)
        if query_run.status in TERMINAL_QUERY_RUN_STATUSES:
            raise QueryRunNotCancellableError(
                f"Query run {query_run_id} is already {query_run.status.value} "
                "and cannot be cancelled."
            )
        if not self._registry.cancel(query_run_id):
            raise QueryRunNotCancellableError(
                f"Query run {query_run_id} is not currently running in this process."
            )
        return query_run

    async def get_detail(self, query_run_id: uuid.UUID) -> QueryRunDetail:
        query_run = await self.get_query_run(query_run_id)
        citations = await self._queries.list_citations(query_run_id)
        agent_runs = await self._queries.list_agent_runs(query_run_id)
        evaluation = await self._queries.get_evaluation(query_run_id)
        return QueryRunDetail(
            **QueryRunRead.model_validate(query_run).model_dump(),
            citations=[CitationRead.model_validate(citation) for citation in citations],
            agent_runs=[AgentRunRead.model_validate(run) for run in agent_runs],
            evaluation=(
                EvaluationRead.model_validate(evaluation) if evaluation is not None else None
            ),
        )

    async def get_evaluation(self, query_run_id: uuid.UUID) -> EvaluationRead:
        await self.get_query_run(query_run_id)
        evaluation = await self._queries.get_evaluation(query_run_id)
        if evaluation is None:
            raise QueryRunNotFoundError(f"No evaluation is available for query run {query_run_id}.")
        return EvaluationRead.model_validate(evaluation)
