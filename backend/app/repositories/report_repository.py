"""SQL access for generated reports."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.models import Report


class ReportRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, report: Report) -> None:
        self._session.add(report)
        await self._session.flush()

    async def get(self, report_id: uuid.UUID) -> Report | None:
        return await self._session.get(Report, report_id)
