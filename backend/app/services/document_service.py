"""Document use cases: upload, listing, deletion, reindex (FR-DOC-001)."""

import uuid
from collections.abc import Mapping, Sequence
from typing import Protocol

from app.core.config import Settings
from app.core.errors import (
    ConflictError,
    DocumentNotFoundError,
    FileTooLargeError,
    ProjectNotFoundError,
)
from app.core.security import sanitize_display_filename, validate_upload
from app.domain.enums import DocumentStatus
from app.domain.models import ControlledDocument, Document
from app.integrations.qdrant.client import QdrantService
from app.schemas.pharma import ControlledDocumentRead
from app.services.interfaces import (
    ChunkRepositoryLike,
    DocumentRepositoryLike,
    ProjectRepositoryLike,
    SupportsCommit,
)
from app.utils.files import FileStorage
from app.utils.ids import new_uuid
from app.utils.time import utc_now

_MAX_ORIGINAL_FILENAME_LENGTH = 255


class ControlledMetadataReader(Protocol):
    """Reads stored controlled-document rows (``PharmaRepository`` satisfies it)."""

    async def controlled_for_documents(
        self, document_ids: Sequence[uuid.UUID]
    ) -> Mapping[uuid.UUID, ControlledDocument]: ...


class DocumentService:
    def __init__(
        self,
        session: SupportsCommit,
        projects: ProjectRepositoryLike,
        documents: DocumentRepositoryLike,
        chunks: ChunkRepositoryLike,
        storage: FileStorage,
        settings: Settings,
        qdrant: QdrantService,
        controlled: ControlledMetadataReader | None = None,
    ) -> None:
        """``controlled`` reads pharmaceutical documents' controlled metadata; ``None`` (the
        default, and every construction that predates it) reads none, so every document's
        ``controlled_metadata`` is null."""
        self._session = session
        self._projects = projects
        self._documents = documents
        self._chunks = chunks
        self._storage = storage
        self._settings = settings
        self._qdrant = qdrant
        self._controlled = controlled

    async def upload(
        self,
        project_id: uuid.UUID,
        original_filename: str,
        declared_mime_type: str,
        content: bytes,
    ) -> Document:
        await self._require_project(project_id)
        validated = validate_upload(
            original_filename,
            declared_mime_type,
            content,
            max_file_size_bytes=self._settings.max_upload_size_bytes,
        )
        existing_bytes = await self._documents.total_size_bytes(project_id)
        if existing_bytes + len(content) > self._settings.max_project_size_bytes:
            raise FileTooLargeError(
                f"Project storage limit of {self._settings.max_project_size_mb} MB exceeded."
            )
        document_id = new_uuid()
        stored_filename = self._storage.build_stored_filename(
            document_id, validated.sanitized_filename
        )
        self._storage.save(project_id, stored_filename, content)
        now = utc_now()
        document = Document(
            id=document_id,
            project_id=project_id,
            filename=stored_filename,
            # The single write point for the copy every downstream consumer reads: the agent
            # prompts, the Qdrant payload, the report and the API schema. `validated`
            # above carries the sanitized *on-disk* name only, so this is where the
            # documented filename control has to hold for the displayed one.
            original_filename=sanitize_display_filename(
                original_filename, limit=_MAX_ORIGINAL_FILENAME_LENGTH
            ),
            mime_type=declared_mime_type.split(";", maxsplit=1)[0].strip().lower(),
            file_size_bytes=len(content),
            status=DocumentStatus.UPLOADED,
            created_at=now,
            updated_at=now,
        )
        await self._documents.add(document)
        await self._session.commit()
        return document

    async def list_for_project(self, project_id: uuid.UUID) -> list[Document]:
        await self._require_project(project_id)
        return await self._documents.list_by_project(project_id)

    async def get_document(self, document_id: uuid.UUID) -> Document:
        document = await self._documents.get(document_id)
        if document is None:
            raise DocumentNotFoundError(f"Document {document_id} does not exist.")
        return document

    async def get_detail(self, document_id: uuid.UUID) -> tuple[Document, int]:
        document = await self.get_document(document_id)
        chunk_count = await self._chunks.count_by_document(document_id)
        return document, chunk_count

    async def controlled_metadata(
        self, document_ids: Sequence[uuid.UUID]
    ) -> dict[uuid.UUID, ControlledDocumentRead]:
        """The controlled metadata of those documents that have it, read-only (REQ-DOC-08);
        attached by the list and detail reads. A document without a row is absent."""
        if self._controlled is None or not document_ids:
            return {}
        rows = await self._controlled.controlled_for_documents(document_ids)
        return {key: ControlledDocumentRead.model_validate(row) for key, row in rows.items()}

    async def delete(self, document_id: uuid.UUID) -> None:
        """Remove the row (chunks cascade), the Qdrant points, and the stored file."""
        document = await self.get_document(document_id)
        stored_filename = document.filename
        project_id = document.project_id
        await self._documents.delete(document)
        await self._session.commit()
        await self._qdrant.delete_by_document(project_id, document_id)
        self._storage.delete_file(project_id, stored_filename)

    async def prepare_reindex(self, document_id: uuid.UUID) -> Document:
        """Reset a document so the ingestion job can reprocess it idempotently."""
        document = await self.get_document(document_id)
        if document.status is DocumentStatus.PROCESSING:
            raise ConflictError(
                "Document is already being processed; wait for it to finish before reindexing."
            )
        document.status = DocumentStatus.UPLOADED
        document.error_message = None
        document.updated_at = utc_now()
        await self._session.commit()
        return document

    async def _require_project(self, project_id: uuid.UUID) -> None:
        if await self._projects.get(project_id) is None:
            raise ProjectNotFoundError(f"Project {project_id} does not exist.")
