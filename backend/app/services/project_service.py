"""Project use cases (FR-PROJ-001/002/003)."""

import uuid

from app.core.errors import ProjectNotFoundError
from app.domain.models import Project
from app.integrations.qdrant.client import QdrantService
from app.schemas.projects import ProjectCreate, ProjectStats
from app.services.interfaces import ProjectRepositoryLike, SupportsCommit
from app.utils.files import FileStorage
from app.utils.ids import new_uuid
from app.utils.time import utc_now


class ProjectService:
    def __init__(
        self,
        session: SupportsCommit,
        projects: ProjectRepositoryLike,
        storage: FileStorage,
        qdrant: QdrantService,
    ) -> None:
        self._session = session
        self._projects = projects
        self._storage = storage
        self._qdrant = qdrant

    async def create(self, data: ProjectCreate) -> Project:
        now = utc_now()
        project = Project(
            id=new_uuid(),
            name=data.name,
            description=data.description,
            domain=data.domain,
            objective=data.objective,
            created_at=now,
            updated_at=now,
        )
        await self._projects.add(project)
        await self._session.commit()
        return project

    async def list_projects(self) -> list[Project]:
        return await self._projects.list_all()

    async def get_project(self, project_id: uuid.UUID) -> Project:
        project = await self._projects.get(project_id)
        if project is None:
            raise ProjectNotFoundError(f"Project {project_id} does not exist.")
        return project

    async def get_detail(self, project_id: uuid.UUID) -> tuple[Project, ProjectStats]:
        project = await self.get_project(project_id)
        stats = await self._projects.stats(project_id)
        return project, stats

    async def delete_project(self, project_id: uuid.UUID) -> None:
        """Cascade-delete documents, chunks, stored files, and Qdrant points."""
        project = await self.get_project(project_id)
        await self._projects.delete(project)
        await self._session.commit()
        await self._qdrant.delete_by_project(project_id)
        self._storage.delete_project_dir(project_id)
