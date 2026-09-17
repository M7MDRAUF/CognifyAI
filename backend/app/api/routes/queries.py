"""Query routes (SDD section 7.4). Handlers stay logic-free."""

import uuid

from fastapi import APIRouter, BackgroundTasks

from app.api.deps import QueryRunnerDep, QueryServiceDep
from app.schemas.queries import QueryCreate, QueryRunDetail, QueryRunRead

router = APIRouter(tags=["queries"])


@router.post("/projects/{project_id}/queries", response_model=QueryRunRead, status_code=202)
async def create_query(
    project_id: uuid.UUID,
    payload: QueryCreate,
    background: BackgroundTasks,
    service: QueryServiceDep,
    runner: QueryRunnerDep,
) -> QueryRunRead:
    query_run = await service.create(project_id, payload)
    background.add_task(runner, query_run.id)
    return QueryRunRead.model_validate(query_run)


@router.get("/projects/{project_id}/queries", response_model=list[QueryRunRead])
async def list_queries(project_id: uuid.UUID, service: QueryServiceDep) -> list[QueryRunRead]:
    runs = await service.list_for_project(project_id)
    return [QueryRunRead.model_validate(run) for run in runs]


@router.get("/queries/{query_run_id}", response_model=QueryRunDetail)
async def get_query(query_run_id: uuid.UUID, service: QueryServiceDep) -> QueryRunDetail:
    return await service.get_detail(query_run_id)


@router.post("/queries/{query_run_id}/cancel", response_model=QueryRunRead, status_code=202)
async def cancel_query(query_run_id: uuid.UUID, service: QueryServiceDep) -> QueryRunRead:
    query_run = await service.cancel(query_run_id)
    return QueryRunRead.model_validate(query_run)
