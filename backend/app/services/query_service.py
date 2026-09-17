"""Query lifecycle (FR-CHAT-001): create a QueryRun, expose results.

The orchestrator runs as a background task; this service only creates the
running QueryRun and reads results back. A query is rejected if the project
has no indexed content to retrieve from.
"""

import uuid

from app.core.errors import ConflictError, ProjectNotFoundError, QueryRunNotFoundError
from app.domain.enums import QueryRunStatus
from app.domain.models import QueryRun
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
from app.services.interfaces import SupportsCommit
from app.utils.ids import new_uuid
from app.utils.time import utc_now


class QueryService:
    def __init__(
        self,
        session: SupportsCommit,
        projects: ProjectRepository,
        queries: QueryRepository,
    ) -> None:
        self._session = session
        self._projects = projects
        self._queries = queries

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
        query_run = QueryRun(
            id=new_uuid(),
            project_id=project_id,
            question=data.question,
            normalized_question="",
            retrieval_mode=data.retrieval_mode,
            response_style=data.response_style,
            answer_model=data.answer_model,
            status=QueryRunStatus.RUNNING,
            latency_ms=0,
            created_at=utc_now(),
        )
        await self._queries.add(query_run)
        await self._session.commit()
        return query_run

    async def list_for_project(self, project_id: uuid.UUID) -> list[QueryRun]:
        if await self._projects.get(project_id) is None:
            raise ProjectNotFoundError(f"Project {project_id} does not exist.")
        return await self._queries.list_by_project(project_id)

    async def get_query_run(self, query_run_id: uuid.UUID) -> QueryRun:
        query_run = await self._queries.get(query_run_id)
        if query_run is None:
            raise QueryRunNotFoundError(f"Query run {query_run_id} does not exist.")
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
