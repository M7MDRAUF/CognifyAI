"""SQL access for query runs and their child rows (agent runs, evidence, citations)."""

import uuid
from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import QueryRunStatus
from app.domain.models import AgentRun, Citation, EvaluationResult, QueryRun, RetrievedEvidence


class QueryRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, query_run: QueryRun) -> None:
        self._session.add(query_run)
        await self._session.flush()

    async def get(self, query_run_id: uuid.UUID) -> QueryRun | None:
        return await self._session.get(QueryRun, query_run_id)

    async def list_by_project(self, project_id: uuid.UUID) -> list[QueryRun]:
        result = await self._session.scalars(
            select(QueryRun)
            .where(QueryRun.project_id == project_id)
            .order_by(QueryRun.created_at.desc())
        )
        return list(result.all())

    async def count_by_project_and_status(
        self,
        project_id: uuid.UUID,
        status: QueryRunStatus,
        *,
        created_after: datetime | None = None,
    ) -> int:
        """How many of the project's runs are in ``status``, optionally only recent ones.

        A COUNT rather than ``len(await list_by_project(...))``: the accept path calls this on
        every query creation to decide whether the project already has its maximum number of
        workflows in flight, and hydrating every historical row to count a handful of them would
        make that check grow with the project's history. ``ix_query_runs_project_id``
        (``domain/models.py``) already covers the predicate's leading column.

        ``created_after`` bounds the count to rows created at or after that instant. See
        ``QueryService._reject_if_at_capacity`` for why "in flight" has to mean *recent* and
        ``RUNNING`` rather than ``RUNNING`` alone.
        """
        statement = select(func.count()).select_from(QueryRun)
        statement = statement.where(QueryRun.project_id == project_id, QueryRun.status == status)
        if created_after is not None:
            statement = statement.where(QueryRun.created_at >= created_after)
        counted = await self._session.scalars(statement)
        return counted.one()

    async def add_agent_run(self, agent_run: AgentRun) -> None:
        self._session.add(agent_run)
        await self._session.flush()

    async def list_agent_runs(self, query_run_id: uuid.UUID) -> list[AgentRun]:
        result = await self._session.scalars(
            select(AgentRun)
            .where(AgentRun.query_run_id == query_run_id)
            .order_by(AgentRun.started_at)
        )
        return list(result.all())

    async def add_evidence(self, evidence: Sequence[RetrievedEvidence]) -> None:
        self._session.add_all(list(evidence))
        await self._session.flush()

    async def add_citations(self, citations: Sequence[Citation]) -> None:
        self._session.add_all(list(citations))
        await self._session.flush()

    async def list_citations(self, query_run_id: uuid.UUID) -> list[Citation]:
        result = await self._session.scalars(
            select(Citation)
            .where(Citation.query_run_id == query_run_id)
            .order_by(Citation.citation_key)
        )
        return list(result.all())

    async def add_evaluation(self, evaluation: EvaluationResult) -> None:
        self._session.add(evaluation)
        await self._session.flush()

    async def get_evaluation(self, query_run_id: uuid.UUID) -> EvaluationResult | None:
        result = await self._session.scalars(
            select(EvaluationResult).where(EvaluationResult.query_run_id == query_run_id)
        )
        return result.first()
