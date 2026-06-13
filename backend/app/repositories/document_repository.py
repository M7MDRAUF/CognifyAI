"""SQL access for documents."""

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.models import Document


class DocumentRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, document: Document) -> None:
        self._session.add(document)
        await self._session.flush()

    async def get(self, document_id: uuid.UUID) -> Document | None:
        return await self._session.get(Document, document_id)

    async def list_by_project(self, project_id: uuid.UUID) -> list[Document]:
        result = await self._session.scalars(
            select(Document)
            .where(Document.project_id == project_id)
            .order_by(Document.created_at.desc())
        )
        return list(result.all())

    async def delete(self, document: Document) -> None:
        await self._session.delete(document)
        await self._session.flush()

    async def total_size_bytes(self, project_id: uuid.UUID) -> int:
        total = await self._session.scalar(
            select(func.coalesce(func.sum(Document.file_size_bytes), 0)).where(
                Document.project_id == project_id
            )
        )
        return total or 0
