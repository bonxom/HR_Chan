"""Append-only audit writer and Admin listing. Callers own transactions."""

import asyncio
import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.core import clock
from app.core.exceptions import Failure, failure
from app.core.interview_scheduler import COMPANY_TZ
from app.core.pagination import CursorError, decode_cursor, encode_cursor
from app.modules.accounts.models import Account
from app.modules.audit import exporters as audit_exporters
from app.modules.audit.exporters import AuditExportContext
from app.modules.audit.models import AuditEvent, AuditOutcome
from app.modules.audit.repository import add_event
from app.modules.audit.repository import all_events as all_events_query
from app.modules.audit.repository import count_events as count_events_query
from app.modules.audit.repository import list_events as list_events_query
from app.modules.audit.schemas import (
    AuditAction,
    AuditEventInput,
    AuditEventRead,
    sanitize_metadata,
)


async def record_event(session: AsyncSession, event: AuditEventInput) -> None:
    """Flush one allowlisted event; a later rollback also discards the event."""
    row = AuditEvent(
        actor_id=event.actor_id,
        action=event.action.value,
        outcome=event.outcome,
        target_type=event.target_type,
        target_id=event.target_id,
        event_metadata=sanitize_metadata(event.metadata),
    )
    await add_event(session, row)


@dataclass(frozen=True)
class AuditPage:
    items: list[AuditEvent]
    next_cursor: str | None


async def list_events(
    session: AsyncSession,
    *,
    cursor: str | None = None,
    limit: int = 25,
    actor_id: uuid.UUID | None = None,
    action: str | None = None,
    target_type: str | None = None,
    target_id: str | None = None,
    from_ts: datetime | None = None,
    to_ts: datetime | None = None,
) -> AuditPage | Failure:
    if not 1 <= limit <= 100:
        return failure(400, "invalid_cursor", "Page size must be 1-100")
    try:
        decoded = decode_cursor(cursor) if cursor else None
    except CursorError as exc:
        return failure(400, "invalid_cursor", str(exc))

    rows, has_more = await list_events_query(
        session,
        limit=limit,
        cursor=decoded,
        actor_id=actor_id,
        action=action,
        target_type=target_type,
        target_id=target_id,
        from_ts=from_ts,
        to_ts=to_ts,
    )
    next_cursor = encode_cursor(rows[-1].timestamp, rows[-1].id) if has_more and rows else None
    return AuditPage(items=rows, next_cursor=next_cursor)


# Xuất nhật ký (UC5.11): quá giới hạn thì yêu cầu thu hẹp bộ lọc.
EXPORT_MAX_ROWS = 50_000
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
PDF_MIME = "application/pdf"


@dataclass(frozen=True)
class AuditExport:
    content: bytes
    content_type: str
    filename: str


async def export_events(
    session: AsyncSession,
    *,
    actor: uuid.UUID,
    export_format: str,
    actor_id: uuid.UUID | None = None,
    action: str | None = None,
    target_type: str | None = None,
    target_id: str | None = None,
    from_ts: datetime | None = None,
    to_ts: datetime | None = None,
) -> AuditExport | Failure:
    filters = {
        "actor_id": actor_id,
        "action": action,
        "target_type": target_type,
        "target_id": target_id,
        "from_ts": from_ts,
        "to_ts": to_ts,
    }
    total = await count_events_query(session, **filters)
    if total == 0:
        return failure(404, "no_audit_events", "Không có bản ghi nhật ký nào khớp bộ lọc")
    if total > EXPORT_MAX_ROWS:
        return failure(
            422,
            "audit_export_too_large",
            f"Có {total} bản ghi, vượt giới hạn {EXPORT_MAX_ROWS}; hãy thu hẹp bộ lọc",
        )
    events = [AuditEventRead.from_event(e) for e in await all_events_query(session, **filters)]
    exporter = await session.get(Account, actor)
    context = AuditExportContext(
        exporter_name=exporter.full_name if exporter else str(actor),
        exported_at=clock.utcnow(),
        filters=[
            (label, value.isoformat() if isinstance(value, datetime) else str(value))
            for label, value in (
                ("Người thực hiện", actor_id),
                ("Hành động", action),
                ("Loại đối tượng", target_type),
                ("Mã đối tượng", target_id),
                ("Từ", from_ts),
                ("Đến", to_ts),
            )
            if value is not None
        ],
    )
    await session.rollback()  # kết thúc giao dịch đọc trước khi dựng tệp
    render = (
        audit_exporters.render_audit_xlsx
        if export_format == "xlsx"
        else (audit_exporters.render_audit_pdf)
    )
    content = await asyncio.to_thread(render, events, context)

    metadata: dict[str, object] = {"export_format": export_format, "result_count": total}
    if from_ts is not None:
        metadata["from_date"] = from_ts.isoformat()
    if to_ts is not None:
        metadata["to_date"] = to_ts.isoformat()
    await record_event(
        session,
        AuditEventInput(
            action=AuditAction.AUDIT_EXPORTED,
            outcome=AuditOutcome.SUCCESS,
            actor_id=actor,
            target_type="audit_log",
            metadata=metadata,
        ),
    )
    await session.commit()
    stamp = context.exported_at.astimezone(COMPANY_TZ).strftime("%Y%m%d-%H%M")
    return AuditExport(
        content=content,
        content_type=XLSX_MIME if export_format == "xlsx" else PDF_MIME,
        filename=f"nhat-ky-hoat-dong-{stamp}.{export_format}",
    )
