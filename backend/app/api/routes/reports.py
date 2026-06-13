"""Report routes (SDD section 7.7). Handlers stay logic-free."""

import uuid

from fastapi import APIRouter
from fastapi.responses import PlainTextResponse

from app.api.deps import ReportServiceDep
from app.schemas.reports import ReportRead

router = APIRouter(tags=["reports"])


@router.post("/queries/{query_run_id}/reports", response_model=ReportRead, status_code=201)
async def create_report(query_run_id: uuid.UUID, service: ReportServiceDep) -> ReportRead:
    report = await service.generate(query_run_id)
    return ReportRead.model_validate(report)


@router.get("/reports/{report_id}", response_model=ReportRead)
async def get_report(report_id: uuid.UUID, service: ReportServiceDep) -> ReportRead:
    report = await service.get(report_id)
    return ReportRead.model_validate(report)


@router.get("/reports/{report_id}/download.md", response_class=PlainTextResponse)
async def download_report(report_id: uuid.UUID, service: ReportServiceDep) -> PlainTextResponse:
    report = await service.get(report_id)
    return PlainTextResponse(
        content=report.markdown_content,
        media_type="text/markdown",
        headers={"Content-Disposition": f'attachment; filename="report-{report_id}.md"'},
    )
