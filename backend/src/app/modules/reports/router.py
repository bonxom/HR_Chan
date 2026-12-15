"""HR-only HTTP endpoints for recruitment and probation reports and exports."""

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response

from app.core.security import HrPrincipal
from app.modules.reports.schemas import (
    AiScreeningReportOut,
    BreakdownGroupBy,
    ExportFormat,
    FunnelReportOut,
    ProbationReportOut,
    ReportFiltersOut,
    ReportType,
)
from app.modules.reports.service import ReportService

router = APIRouter(prefix="/reports", tags=["reports"])


def get_report_service(request: Request) -> ReportService:
    return ReportService(request.app.state.session_factory)


ReportServiceDep = Annotated[ReportService, Depends(get_report_service)]


@router.get("/filters", response_model=ReportFiltersOut)
async def get_report_filters(
    _principal: HrPrincipal,
    service: ReportServiceDep,
) -> ReportFiltersOut:
    return await service.get_filters()


@router.get("/ai-screening", response_model=AiScreeningReportOut)
async def get_ai_screening_report(
    _principal: HrPrincipal,
    service: ReportServiceDep,
    from_date: Annotated[date | None, Query()] = None,
    to_date: Annotated[date | None, Query()] = None,
    department_id: Annotated[int | None, Query(gt=0)] = None,
    job_id: Annotated[int | None, Query(gt=0)] = None,
    criteria_set_id: Annotated[int | None, Query(gt=0)] = None,
    group_by: Annotated[BreakdownGroupBy | None, Query()] = None,
) -> AiScreeningReportOut:
    return await service.get_ai_screening(
        from_date=from_date,
        to_date=to_date,
        department_id=department_id,
        job_id=job_id,
        criteria_set_id=criteria_set_id,
        group_by=group_by,
    )


@router.get("/funnel", response_model=FunnelReportOut)
async def get_funnel_report(
    _principal: HrPrincipal,
    service: ReportServiceDep,
    from_date: Annotated[date | None, Query()] = None,
    to_date: Annotated[date | None, Query()] = None,
    department_id: Annotated[int | None, Query(gt=0)] = None,
    job_id: Annotated[int | None, Query(gt=0)] = None,
) -> FunnelReportOut:
    return await service.get_funnel(
        from_date=from_date,
        to_date=to_date,
        department_id=department_id,
        job_id=job_id,
    )


@router.get("/probation", response_model=ProbationReportOut)
async def get_probation_report(
    _principal: HrPrincipal,
    service: ReportServiceDep,
    from_date: Annotated[date | None, Query()] = None,
    to_date: Annotated[date | None, Query()] = None,
    department_id: Annotated[int | None, Query(gt=0)] = None,
    job_id: Annotated[int | None, Query(gt=0)] = None,
) -> ProbationReportOut:
    return await service.get_probation(
        from_date=from_date,
        to_date=to_date,
        department_id=department_id,
        job_id=job_id,
    )


@router.get("/{report_type}/export")
async def export_report(
    report_type: ReportType,
    principal: HrPrincipal,
    service: ReportServiceDep,
    export_format: Annotated[ExportFormat, Query(alias="format")],
    from_date: Annotated[date | None, Query()] = None,
    to_date: Annotated[date | None, Query()] = None,
    department_id: Annotated[int | None, Query(gt=0)] = None,
    job_id: Annotated[int | None, Query(gt=0)] = None,
    criteria_set_id: Annotated[int | None, Query(gt=0)] = None,
    group_by: Annotated[BreakdownGroupBy | None, Query()] = None,
) -> Response:
    content, content_type, filename = await service.export_report(
        principal_id=principal.account_id,
        report_type=report_type,
        export_format=export_format,
        from_date=from_date,
        to_date=to_date,
        department_id=department_id,
        job_id=job_id,
        criteria_set_id=criteria_set_id,
        group_by=group_by,
    )
    disposition = f"attachment; filename=\"{filename}\"; filename*=UTF-8''{filename}"
    return Response(
        content=content,
        media_type=content_type,
        headers={
            "Content-Disposition": disposition,
            "Cache-Control": "private, no-store",
        },
    )
