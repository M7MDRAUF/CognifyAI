"""SQL access for query runs and their child rows (agent runs, evidence, citations)."""

import uuid
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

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
