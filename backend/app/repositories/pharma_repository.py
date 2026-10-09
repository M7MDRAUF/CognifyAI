"""SQL access for the pharmaceutical profile's controlled documents (REQ-DOC-08, REQ-PER-07)."""

import uuid
from collections.abc import Sequence

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.enums import DomainProfile
from app.domain.models import ControlledDocument, Project


class PharmaRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def project_profile(self, project_id: uuid.UUID) -> DomainProfile | None:
        """The project's profile, or ``None`` when the project does not exist."""
        profile: DomainProfile | None = await self._session.scalar(
            select(Project.domain_profile).where(Project.id == project_id)
        )
        return profile

    async def upsert_controlled_document(self, row: ControlledDocument) -> None:
        """Store ``row`` as the document's only controlled row (a reindex replaces it)."""
        await self._session.execute(
            delete(ControlledDocument).where(ControlledDocument.document_id == row.document_id)
        )
        self._session.add(row)
        await self._session.flush()

    async def get_controlled(self, document_id: uuid.UUID) -> ControlledDocument | None:
        return await self._session.get(ControlledDocument, document_id)

    async def controlled_for_documents(
        self, document_ids: Sequence[uuid.UUID]
    ) -> dict[uuid.UUID, ControlledDocument]:
        if not document_ids:
            return {}
        rows = await self._session.scalars(
            select(ControlledDocument).where(ControlledDocument.document_id.in_(document_ids))
        )
        return {row.document_id: row for row in rows.all()}

    async def controlled_for_project(self, project_id: uuid.UUID) -> list[ControlledDocument]:
        rows = await self._session.scalars(
            select(ControlledDocument)
            .where(ControlledDocument.project_id == project_id)
            .order_by(ControlledDocument.document_number, ControlledDocument.revision)
        )
        return list(rows.all())
