"""Shared formatting and workbook helpers for report exporters."""

import threading
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from io import BytesIO
from pathlib import Path

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

from app.core.interview_scheduler import COMPANY_TZ
from app.modules.reports.schemas import RateSampleOut

_ASSETS_DIR = Path(__file__).resolve().parent / "assets"
_FONT_REGULAR = "LiberationSans"
_FONT_BOLD = "LiberationSans-Bold"
_FONT_LOCK = threading.Lock()
_FONTS_REGISTERED = False

_FORMULA_PREFIXES = ("=", "+", "-", "@")

_RECOMMENDATION_LABELS: dict[str, str] = {
    "INVITE_RECOMMENDED": "Đề xuất mời PV",
    "CONSIDER": "Cân nhắc",
    "LOW_SCORE": "Điểm thấp",
    "REVIEW_REQUIRED": "Cần HR xem xét",
    "UNSCORED": "Chưa chấm được",
}

_STAGE_LABELS: dict[str, str] = {
    "SUBMITTED": "Đã nộp hồ sơ",
    "INVITED": "Được mời phỏng vấn",
    "ATTENDED": "Tham gia phỏng vấn",
    "PASSED": "Đạt phỏng vấn",
}


@dataclass(frozen=True)
class ExportMetadata:
    exporter_name: str
    exported_at: datetime


def _ensure_pdf_fonts() -> None:
    global _FONTS_REGISTERED
    if _FONTS_REGISTERED:
        return
    with _FONT_LOCK:
        if _FONTS_REGISTERED:
            return
        pdfmetrics.registerFont(
            TTFont(_FONT_REGULAR, str(_ASSETS_DIR / "LiberationSans-Regular.ttf"))
        )
        pdfmetrics.registerFont(TTFont(_FONT_BOLD, str(_ASSETS_DIR / "LiberationSans-Bold.ttf")))
        _FONTS_REGISTERED = True


def _fmt_date(value: date) -> str:
    return value.strftime("%d/%m/%Y")


def _fmt_datetime_vn(value: datetime) -> str:
    local = value.astimezone(COMPANY_TZ)
    return local.strftime("%d/%m/%Y %H:%M (UTC+7)")


def _fmt_decimal(value: Decimal | None) -> str:
    if value is None:
        return "Chưa có dữ liệu"
    return f"{value:.2f}"


def _fmt_rate_with_sample(value: Decimal | None, sample: RateSampleOut | None) -> str:
    if value is None:
        return "Chưa có dữ liệu"
    if sample is None:
        return f"{value:.2f}%"
    warn = " [Mẫu nhỏ]" if sample.is_small_sample else ""
    return f"{value:.2f}% (n = {sample.sample_count}){warn}"


def _fmt_sample_note(sample: RateSampleOut | None) -> str:
    if sample is None:
        return "n = 0"
    if sample.is_small_sample:
        return f"n = {sample.sample_count} (Cảnh báo mẫu nhỏ < 10)"
    return f"n = {sample.sample_count}"


# ---------------------------------------------------------------------------
# Excel (.xlsx) helpers
# ---------------------------------------------------------------------------

_XLSX_TITLE_FONT = Font(name="Calibri", size=14, bold=True, color="1E293B")
_XLSX_SECTION_FONT = Font(name="Calibri", size=11, bold=True, color="1E3A8A")
_XLSX_HEADER_FONT = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
_XLSX_BODY_FONT = Font(name="Calibri", size=10, color="0F172A")
_XLSX_WARN_FONT = Font(name="Calibri", size=10, bold=True, color="92400E")
_XLSX_HEADER_FILL = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
_XLSX_WARN_FILL = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")
_XLSX_ALT_FILL = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")
_XLSX_THIN_BORDER = Border(
    left=Side(style="thin", color="CBD5E1"),
    right=Side(style="thin", color="CBD5E1"),
    top=Side(style="thin", color="CBD5E1"),
    bottom=Side(style="thin", color="CBD5E1"),
)


def _needs_quote_prefix(text: str) -> bool:
    stripped = text.lstrip(" \t\r\n")
    return bool(stripped) and stripped[0] in _FORMULA_PREFIXES


def _write_text_cell(
    ws: Worksheet,
    row: int,
    col: int,
    value: object,
    *,
    font: Font = _XLSX_BODY_FONT,
    fill: PatternFill | None = None,
    border: Border | None = None,
    wrap: bool = True,
) -> None:
    text = "" if value is None else str(value)
    cell = ws.cell(row=row, column=col)
    cell.value = text
    # Force literal string cell type so openpyxl never emits a formula tag (<f>).
    cell.data_type = "s"
    if _needs_quote_prefix(text):
        cell.quotePrefix = True
    cell.font = font
    if fill is not None:
        cell.fill = fill
    if border is not None:
        cell.border = border
    cell.alignment = Alignment(vertical="center", wrap_text=wrap)


def _write_number_cell(
    ws: Worksheet,
    row: int,
    col: int,
    value: int | Decimal | None,
    *,
    number_format: str = "#,##0",
    font: Font = _XLSX_BODY_FONT,
    fill: PatternFill | None = None,
    border: Border | None = None,
) -> None:
    if value is None:
        _write_text_cell(ws, row, col, "Chưa có dữ liệu", font=font, fill=fill, border=border)
        return
    cell = ws.cell(row=row, column=col)
    cell.value = int(value) if isinstance(value, int) else float(value)
    cell.number_format = number_format
    cell.font = font
    if fill is not None:
        cell.fill = fill
    if border is not None:
        cell.border = border
    cell.alignment = Alignment(horizontal="right", vertical="center")


def _write_table_header(ws: Worksheet, row: int, headers: list[str]) -> None:
    for idx, header in enumerate(headers, start=1):
        _write_text_cell(
            ws,
            row,
            idx,
            header,
            font=_XLSX_HEADER_FONT,
            fill=_XLSX_HEADER_FILL,
            border=_XLSX_THIN_BORDER,
        )
    ws.row_dimensions[row].height = 24


def _autofit_columns(ws: Worksheet, max_width: int = 44) -> None:
    for col_idx in range(1, ws.max_column + 1):
        col_letter = get_column_letter(col_idx)
        best = 12
        for row_idx in range(1, ws.max_row + 1):
            val = ws.cell(row=row_idx, column=col_idx).value
            if val is not None:
                best = max(best, min(len(str(val)) + 3, max_width))
        ws.column_dimensions[col_letter].width = best


def _write_metadata_block(
    ws: Worksheet,
    *,
    title: str,
    from_date: date,
    to_date: date,
    department_name: str | None,
    job_title: str | None,
    criteria_version_no: int | None,
    as_of: datetime,
    meta: ExportMetadata,
    is_small_sample: bool,
    total_applications: int,
    extra_notes: list[str] | None = None,
) -> int:
    _write_text_cell(ws, 1, 1, title, font=_XLSX_TITLE_FONT, wrap=False)
    meta_rows: list[tuple[str, str]] = [
        ("Khoảng thời gian (UTC+7)", f"{_fmt_date(from_date)} – {_fmt_date(to_date)}"),
        ("Phòng ban", department_name or "Tất cả"),
        ("Tin tuyển dụng", job_title or "Tất cả"),
    ]
    if criteria_version_no is not None:
        meta_rows.append(("Phiên bản tiêu chí", f"v{criteria_version_no}"))
    else:
        meta_rows.append(("Phiên bản tiêu chí", "Tất cả"))
    meta_rows.extend(
        [
            ("Dữ liệu tính đến", _fmt_datetime_vn(as_of)),
            ("Người xuất báo cáo", meta.exporter_name),
            ("Thời điểm xuất", _fmt_datetime_vn(meta.exported_at)),
        ]
    )
    row = 3
    for label, val in meta_rows:
        _write_text_cell(ws, row, 1, label, font=Font(name="Calibri", size=10, bold=True))
        _write_text_cell(ws, row, 2, val)
        row += 1

    if is_small_sample:
        _write_text_cell(
            ws,
            row,
            1,
            "Cảnh báo mẫu nhỏ",
            font=_XLSX_WARN_FONT,
            fill=_XLSX_WARN_FILL,
        )
        _write_text_cell(
            ws,
            row,
            2,
            f"Tổng số hồ sơ hiện tại là {total_applications} (< 10). Tỷ lệ có thể biến động mạnh.",
            font=_XLSX_WARN_FONT,
            fill=_XLSX_WARN_FILL,
        )
        row += 1

    for note in extra_notes or []:
        _write_text_cell(ws, row, 1, "Lưu ý", font=Font(name="Calibri", size=10, bold=True))
        _write_text_cell(ws, row, 2, note)
        row += 1

    return row + 1


def _workbook_to_bytes(wb: openpyxl.Workbook) -> bytes:
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()
