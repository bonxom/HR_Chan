"""Service layer for HR recruitment and probation reports, snapshots, audited exports."""

import asyncio
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import date, datetime

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core import clock
from app.core.exceptions import AppError
from app.modules.audit.models import AuditOutcome
from app.modules.audit.schemas import AuditAction, AuditEventInput
from app.modules.audit.service import record_event
from app.modules.reports import exporters, repository
from app.modules.reports.calculations import (
    build_ai_screening_report,
    build_funnel_report,
    default_date_bounds,
    resolve_date_window,
)
from app.modules.reports.exporters import ExportMetadata
from app.modules.reports.probation import build_probation_report, fetch_probation_cohort
from app.modules.reports.schemas import (
    AiScreeningFiltersOut,
    AiScreeningReportOut,
    BreakdownGroupBy,
    ExportFormat,
    FunnelFiltersOut,
    FunnelReportOut,
    ProbationFiltersOut,
    ProbationReportOut,
    ReportFiltersOut,
    ReportType,
)

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
PDF_MIME = "application/pdf"


class ReportService:
    """Owns dedicated REPEATABLE READ, READ ONLY report snapshots and export auditing."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self.session_factory = session_factory

    @asynccontextmanager
    async def _snapshot_session(self) -> AsyncIterator[tuple[AsyncSession, datetime]]:
        async with self.session_factory() as session:
            conn = await session.connection(
                execution_options={"isolation_level": "REPEATABLE READ"}
            )
            await conn.execute(text("SET TRANSACTION READ ONLY"))
            as_of = await repository.snapshot_timestamp(session)
            yield session, as_of

    async def get_filters(self) -> ReportFiltersOut:
        async with self._snapshot_session() as (session, as_of):
            departments, jobs = await repository.fetch_filter_options(session)
            default_from, default_to = default_date_bounds(as_of)
            return ReportFiltersOut(
                default_from_date=default_from,
                default_to_date=default_to,
                departments=departments,
                jobs=jobs,
            )

    async def _resolve_org_filters(
        self,
        session: AsyncSession,
        *,
        department_id: int | None,
        job_id: int | None,
        criteria_set_id: int | None = None,
    ) -> tuple[str | None, str | None, int | None]:
        department_name: str | None = None
        job_title: str | None = None
        criteria_version_no: int | None = None

        if department_id is not None:
            dept = await repository.fetch_department(session, department_id)
            if dept is None:
                raise AppError(
                    "Không tìm thấy phòng ban", status_code=404, code="department_not_found"
                )
            department_name = dept[1]

        if job_id is not None:
            job = await repository.fetch_job(session, job_id)
            if job is None:
                raise AppError(
                    "Không tìm thấy tin tuyển dụng", status_code=404, code="job_not_found"
                )
            _, job_title, job_dept_id, _ = job
            if department_id is not None and job_dept_id != department_id:
                raise AppError(
                    "Tin tuyển dụng không thuộc phòng ban đã chọn",
                    status_code=422,
                    code="filter_mismatch",
                )

        if criteria_set_id is not None:
            if job_id is None:
                raise AppError(
                    "Vui lòng chọn tin tuyển dụng trước khi lọc theo phiên bản tiêu chí",
                    status_code=422,
                    code="job_required_for_criteria_set",
                )
            cs = await repository.fetch_criteria_set(session, criteria_set_id)
            if cs is None:
                raise AppError(
                    "Không tìm thấy phiên bản tiêu chí",
                    status_code=404,
                    code="criteria_set_not_found",
                )
            _, cs_job_id, criteria_version_no = cs
            if cs_job_id != job_id:
                raise AppError(
                    "Phiên bản tiêu chí không thuộc tin tuyển dụng đã chọn",
                    status_code=422,
                    code="filter_mismatch",
                )

        return department_name, job_title, criteria_version_no

    def _resolve_group_by(
        self,
        *,
        job_id: int | None,
        group_by: BreakdownGroupBy | None,
    ) -> BreakdownGroupBy:
        if group_by == "criteria_version" and job_id is None:
            raise AppError(
                "Vui lòng chọn tin tuyển dụng để phân rã theo phiên bản tiêu chí",
                status_code=422,
                code="job_required_for_criteria_breakdown",
            )
        if group_by is not None:
            return group_by
        return "criteria_version" if job_id is not None else "job"

    async def _build_ai_screening_in_snapshot(
        self,
        session: AsyncSession,
        as_of: datetime,
        *,
        from_date: date | None,
        to_date: date | None,
        department_id: int | None,
        job_id: int | None,
        criteria_set_id: int | None,
        group_by: BreakdownGroupBy | None,
    ) -> AiScreeningReportOut:
        resolved_from, resolved_to, start_utc, end_utc = resolve_date_window(
            from_date, to_date, as_of
        )
        resolved_group_by = self._resolve_group_by(job_id=job_id, group_by=group_by)
        department_name, job_title, criteria_version_no = await self._resolve_org_filters(
            session,
            department_id=department_id,
            job_id=job_id,
            criteria_set_id=criteria_set_id,
        )
        rows = await repository.fetch_cohort_applications(
            session,
            start_utc=start_utc,
            end_utc=end_utc,
            department_id=department_id,
            job_id=job_id,
            criteria_set_id=criteria_set_id,
        )
        filters = AiScreeningFiltersOut(
            from_date=resolved_from,
            to_date=resolved_to,
            department_id=department_id,
            department_name=department_name,
            job_id=job_id,
            job_title=job_title,
            criteria_set_id=criteria_set_id,
            criteria_version_no=criteria_version_no,
            group_by=resolved_group_by,
        )
        return build_ai_screening_report(rows, filters=filters, as_of=as_of)

    async def _build_funnel_in_snapshot(
        self,
        session: AsyncSession,
        as_of: datetime,
        *,
        from_date: date | None,
        to_date: date | None,
        department_id: int | None,
        job_id: int | None,
    ) -> FunnelReportOut:
        resolved_from, resolved_to, start_utc, end_utc = resolve_date_window(
            from_date, to_date, as_of
        )
        department_name, job_title, _ = await self._resolve_org_filters(
            session,
            department_id=department_id,
            job_id=job_id,
        )
        rows = await repository.fetch_cohort_applications(
            session,
            start_utc=start_utc,
            end_utc=end_utc,
            department_id=department_id,
            job_id=job_id,
            criteria_set_id=None,
        )
        filters = FunnelFiltersOut(
            from_date=resolved_from,
            to_date=resolved_to,
            department_id=department_id,
            department_name=department_name,
            job_id=job_id,
            job_title=job_title,
        )
        return build_funnel_report(rows, filters=filters, as_of=as_of)

    async def _build_probation_in_snapshot(
        self,
        session: AsyncSession,
        as_of: datetime,
        *,
        from_date: date | None,
        to_date: date | None,
        department_id: int | None,
        job_id: int | None,
    ) -> ProbationReportOut:
        resolved_from, resolved_to, _start_utc, _end_utc = resolve_date_window(
            from_date, to_date, as_of
        )
        department_name, job_title, _ = await self._resolve_org_filters(
            session, department_id=department_id, job_id=job_id
        )
        probations, tasks = await fetch_probation_cohort(
            session,
            from_date=resolved_from,
            to_date=resolved_to,
            department_id=department_id,
            job_id=job_id,
        )
        filters = ProbationFiltersOut(
            from_date=resolved_from,
            to_date=resolved_to,
            department_id=department_id,
            department_name=department_name,
            job_id=job_id,
            job_title=job_title,
        )
        return build_probation_report(probations, tasks, filters=filters, as_of=as_of)

    async def get_probation(
        self,
        *,
        from_date: date | None = None,
        to_date: date | None = None,
        department_id: int | None = None,
        job_id: int | None = None,
    ) -> ProbationReportOut:
        async with self._snapshot_session() as (session, as_of):
            return await self._build_probation_in_snapshot(
                session,
                as_of,
                from_date=from_date,
                to_date=to_date,
                department_id=department_id,
                job_id=job_id,
            )

    async def get_ai_screening(
        self,
        *,
        from_date: date | None = None,
        to_date: date | None = None,
        department_id: int | None = None,
        job_id: int | None = None,
        criteria_set_id: int | None = None,
        group_by: BreakdownGroupBy | None = None,
    ) -> AiScreeningReportOut:
        async with self._snapshot_session() as (session, as_of):
            return await self._build_ai_screening_in_snapshot(
                session,
                as_of,
                from_date=from_date,
                to_date=to_date,
                department_id=department_id,
                job_id=job_id,
                criteria_set_id=criteria_set_id,
                group_by=group_by,
            )

    async def get_funnel(
        self,
        *,
        from_date: date | None = None,
        to_date: date | None = None,
        department_id: int | None = None,
        job_id: int | None = None,
    ) -> FunnelReportOut:
        async with self._snapshot_session() as (session, as_of):
            return await self._build_funnel_in_snapshot(
                session,
                as_of,
                from_date=from_date,
                to_date=to_date,
                department_id=department_id,
                job_id=job_id,
            )

    async def export_report(
        self,
        *,
        principal_id: uuid.UUID,
        report_type: ReportType,
        export_format: ExportFormat,
        from_date: date | None = None,
        to_date: date | None = None,
        department_id: int | None = None,
        job_id: int | None = None,
        criteria_set_id: int | None = None,
        group_by: BreakdownGroupBy | None = None,
    ) -> tuple[bytes, str, str]:
        if report_type != "ai-screening" and (criteria_set_id is not None or group_by is not None):
            raise AppError(
                "Bộ lọc criteria_set_id hoặc group_by chỉ áp dụng cho báo cáo sàng lọc AI",
                status_code=422,
                code="invalid_filter_for_report",
            )

        # 1. Read complete report DTO and exporter display name inside one closed snapshot.
        async with self._snapshot_session() as (session, as_of):
            exporter_name = await repository.fetch_account_full_name(session, principal_id)
            report: AiScreeningReportOut | FunnelReportOut | ProbationReportOut
            if report_type == "ai-screening":
                report = await self._build_ai_screening_in_snapshot(
                    session,
                    as_of,
                    from_date=from_date,
                    to_date=to_date,
                    department_id=department_id,
                    job_id=job_id,
                    criteria_set_id=criteria_set_id,
                    group_by=group_by,
                )
            elif report_type == "funnel":
                report = await self._build_funnel_in_snapshot(
                    session,
                    as_of,
                    from_date=from_date,
                    to_date=to_date,
                    department_id=department_id,
                    job_id=job_id,
                )
            else:
                report = await self._build_probation_in_snapshot(
                    session,
                    as_of,
                    from_date=from_date,
                    to_date=to_date,
                    department_id=department_id,
                    job_id=job_id,
                )

        total = (
            report.summary.total_probations
            if isinstance(report, ProbationReportOut)
            else report.summary.total_applications
        )
        if total == 0:
            raise AppError(
                "Không có dữ liệu trong khoảng lọc để xuất báo cáo",
                status_code=409,
                code="report_empty",
            )

        # 2. Render binary file outside the DB transaction in a worker thread.
        meta = ExportMetadata(exporter_name=exporter_name, exported_at=clock.utcnow())
        if report_type == "ai-screening":
            assert isinstance(report, AiScreeningReportOut)
            if export_format == "xlsx":
                content = await asyncio.to_thread(exporters.render_ai_screening_xlsx, report, meta)
                content_type = XLSX_MIME
            else:
                content = await asyncio.to_thread(exporters.render_ai_screening_pdf, report, meta)
                content_type = PDF_MIME
        elif report_type == "funnel":
            assert isinstance(report, FunnelReportOut)
            if export_format == "xlsx":
                content = await asyncio.to_thread(exporters.render_funnel_xlsx, report, meta)
                content_type = XLSX_MIME
            else:
                content = await asyncio.to_thread(exporters.render_funnel_pdf, report, meta)
                content_type = PDF_MIME
        else:
            assert isinstance(report, ProbationReportOut)
            if export_format == "xlsx":
                content = await asyncio.to_thread(exporters.render_probation_xlsx, report, meta)
                content_type = XLSX_MIME
            else:
                content = await asyncio.to_thread(exporters.render_probation_pdf, report, meta)
                content_type = PDF_MIME

        # 3. Record audit event in a separate short read-write transaction ONLY after success.
        resolved_from = report.filters.from_date
        resolved_to = report.filters.to_date
        audit_metadata: dict[str, object] = {
            "report_type": report_type,
            "export_format": export_format,
            "from_date": resolved_from.isoformat(),
            "to_date": resolved_to.isoformat(),
            "department_id": department_id,
            "job_id": job_id,
            "criteria_set_id": criteria_set_id if report_type == "ai-screening" else None,
        }
        async with self.session_factory() as audit_session:
            await record_event(
                audit_session,
                AuditEventInput(
                    action=AuditAction.REPORT_EXPORTED,
                    outcome=AuditOutcome.SUCCESS,
                    actor_id=principal_id,
                    target_type="report",
                    target_id=report_type,
                    metadata=audit_metadata,
                ),
            )
            await audit_session.commit()

        filename = (
            f"bao-cao-{report_type}-{resolved_from.isoformat()}-den-{resolved_to.isoformat()}"
            f".{export_format}"
        )
        return content, content_type, filename
