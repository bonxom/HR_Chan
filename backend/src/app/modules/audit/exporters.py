"""Excel/PDF cho Xuất nhật ký (UC5.11); dùng lại định dạng ô và phông của báo cáo HR."""

import json
from dataclasses import dataclass
from datetime import datetime
from io import BytesIO

import openpyxl
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.core.interview_scheduler import COMPANY_TZ
from app.modules.audit.schemas import AuditEventRead
from app.modules.reports.exporters import (
    _FONT_BOLD,
    _FONT_REGULAR,
    _autofit_columns,
    _ensure_pdf_fonts,
    _p,
    _pdf_styles,
    _workbook_to_bytes,
    _write_table_header,
    _write_text_cell,
)

TITLE = "Nhật ký hoạt động"
HEADERS = [
    "Thời điểm (UTC+7)",
    "Hành động",
    "Kết quả",
    "Người thực hiện (ID)",
    "Loại đối tượng",
    "Mã đối tượng",
    "Lý do",
    "Chi tiết",
]
_PDF_CELL_MAX = 120


@dataclass(frozen=True)
class AuditExportContext:
    exporter_name: str
    exported_at: datetime
    filters: list[tuple[str, str]]


def _time(value: datetime) -> str:
    return value.astimezone(COMPANY_TZ).strftime("%d/%m/%Y %H:%M:%S")


def _row(event: AuditEventRead) -> list[str]:
    metadata = dict(event.metadata)
    reason = metadata.pop("reason", None)
    details = json.dumps(metadata, ensure_ascii=False, default=str) if metadata else ""
    return [
        _time(event.timestamp),
        event.action,
        event.outcome.value,
        str(event.actor_id) if event.actor_id else "Hệ thống",
        event.target_type or "",
        event.target_id or "",
        "" if reason is None else str(reason),
        details,
    ]


def _header_lines(context: AuditExportContext, total: int) -> list[tuple[str, str]]:
    return [
        ("Người xuất", context.exporter_name),
        ("Thời điểm xuất", _time(context.exported_at)),
        ("Bộ lọc", "; ".join(f"{k}: {v}" for k, v in context.filters) or "Không lọc"),
        ("Số bản ghi", str(total)),
    ]


def render_audit_xlsx(events: list[AuditEventRead], context: AuditExportContext) -> bytes:
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "Nhật ký"
    _write_text_cell(sheet, 1, 1, TITLE)
    row = 2
    for label, value in _header_lines(context, len(events)):
        _write_text_cell(sheet, row, 1, label)
        _write_text_cell(sheet, row, 2, value)
        row += 1
    row += 1
    _write_table_header(sheet, row, HEADERS)
    for event in events:
        row += 1
        for col, value in enumerate(_row(event), start=1):
            _write_text_cell(sheet, row, col, value, wrap=False)
    sheet.freeze_panes = sheet.cell(row=len(_header_lines(context, 0)) + 4, column=1)
    _autofit_columns(sheet, max_width=60)
    return _workbook_to_bytes(workbook)


def _short(text: str) -> str:
    return text if len(text) <= _PDF_CELL_MAX else text[: _PDF_CELL_MAX - 1] + "…"


def render_audit_pdf(events: list[AuditEventRead], context: AuditExportContext) -> bytes:
    _ensure_pdf_fonts()
    styles = _pdf_styles()
    buffer = BytesIO()
    document = SimpleDocTemplate(
        buffer,
        pagesize=landscape(A4),
        leftMargin=10 * mm,
        rightMargin=10 * mm,
        topMargin=10 * mm,
        bottomMargin=10 * mm,
        title=TITLE,
    )
    story: list = [Paragraph(TITLE, styles["title"])]
    for label, value in _header_lines(context, len(events)):
        story.append(_p(f"{label}: {value}", styles["body"]))
    story.append(Spacer(1, 4 * mm))
    # Ô là chuỗi thuần (không Paragraph) để xuất được tới 50.000 dòng trong thời gian hợp lý.
    data = [HEADERS] + [[_short(cell) for cell in _row(event)] for event in events]
    widths = [30, 34, 16, 62, 22, 40, 33, 40]
    table = Table(data, colWidths=[w * mm for w in widths], repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("FONTNAME", (0, 0), (-1, 0), _FONT_BOLD),
                ("FONTNAME", (0, 1), (-1, -1), _FONT_REGULAR),
                ("FONTSIZE", (0, 0), (-1, -1), 6.5),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E3A8A")),
                ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#CBD5E1")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]
        )
    )
    story.append(table)
    document.build(story)
    return buffer.getvalue()
