"""Pure Excel (.xlsx) and PDF (.pdf) exporters for HR recruitment and probation reports."""

import threading
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet
from reportlab.graphics.charts.barcharts import HorizontalBarChart, VerticalBarChart
from reportlab.graphics.charts.legends import Legend
from reportlab.graphics.shapes import Drawing, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.core.interview_scheduler import COMPANY_TZ
from app.modules.reports.schemas import (
    AiScreeningReportOut,
    FunnelReportOut,
    ProbationReportOut,
    RateSampleOut,
)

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


def render_ai_screening_xlsx(report: AiScreeningReportOut, meta: ExportMetadata) -> bytes:
    wb = openpyxl.Workbook()

    # Sheet 1: Tổng quan & Phân bố điểm
    ws1 = wb.active
    assert ws1 is not None
    ws1.title = "Tổng quan & Phân bố điểm"

    row = _write_metadata_block(
        ws1,
        title="Báo cáo hiệu quả chấm điểm AI",
        from_date=report.filters.from_date,
        to_date=report.filters.to_date,
        department_name=report.filters.department_name,
        job_title=report.filters.job_title,
        criteria_version_no=report.filters.criteria_version_no,
        as_of=report.as_of,
        meta=meta,
        is_small_sample=report.summary.is_small_sample,
        total_applications=report.summary.total_applications,
        extra_notes=[
            "Độ tương đồng AI ↔ HR sử dụng quyết định HR hiện tại; "
            "thời gian nộp → mời dùng mốc mời PV đầu tiên.",
            "Hồ sơ INTERVIEW_FAILED không có bản ghi kết quả PV "
            "được tách riêng thành 'Chưa xác định kết quả PV'.",
        ],
    )

    _write_text_cell(ws1, row, 1, "1. Chỉ số tổng quan", font=_XLSX_SECTION_FONT, wrap=False)
    row += 1
    _write_table_header(ws1, row, ["Chỉ số", "Giá trị", "Cỡ mẫu / Ghi chú"])
    row += 1

    s = report.summary
    rs = s.rate_samples
    kpi_rows: list[tuple[str, int | Decimal | None, str, str]] = [
        ("Tổng hồ sơ trong kỳ", s.total_applications, "#,##0", ""),
        ("Hồ sơ đã qua xử lý AI", s.processed_count, "#,##0", ""),
        ("Đã chấm điểm (SCORED)", s.scored_count, "#,##0", ""),
        ("Cần xem xét thủ công (NEEDS_REVIEW)", s.needs_review_count, "#,##0", ""),
        ("Chấm thất bại (FAILED)", s.failed_count, "#,##0", ""),
        ("Đang chờ chấm (PENDING)", s.pending_count, "#,##0", ""),
        (
            "Tỷ lệ chưa chấm được (%)",
            s.unscored_rate,
            "0.00",
            _fmt_sample_note(rs.get("unscored_rate")),
        ),
        ("Điểm trung bình AI", s.avg_score, "0.00", f"n = {s.scored_with_total_count}"),
        ("Điểm trung vị AI", s.median_score, "0.00", f"n = {s.scored_with_total_count}"),
        (
            "Độ tương đồng AI ↔ HR (%)",
            s.ai_hr_agreement_rate,
            "0.00",
            f"{s.ai_hr_agreement_count}/{s.ai_hr_agreement_sample_count}; "
            f"{_fmt_sample_note(rs.get('ai_hr_agreement_rate'))}",
        ),
        (
            "Tỷ lệ HR mời nhóm AI đề xuất mời (%)",
            s.invite_recommended_hr_invite_rate,
            "0.00",
            _fmt_sample_note(rs.get("invite_recommended_hr_invite_rate")),
        ),
        (
            "Tỷ lệ HR override nhóm điểm thấp (%)",
            s.low_score_hr_override_rate,
            "0.00",
            _fmt_sample_note(rs.get("low_score_hr_override_rate")),
        ),
        (
            "Tỷ lệ đạt PV nhóm AI đề xuất mời (%)",
            s.invite_recommended_interview_pass_rate,
            "0.00",
            _fmt_sample_note(rs.get("invite_recommended_interview_pass_rate")),
        ),
        ("Thời gian TB nộp → chấm xong (giờ)", s.avg_submit_to_scored_hours, "0.00", ""),
        (
            "Thời gian TB nộp → mời PV đầu tiên (giờ)",
            s.avg_submit_to_invite_hours,
            "0.00",
            "",
        ),
    ]
    for idx, (label, val, num_fmt, note) in enumerate(kpi_rows):
        fill = _XLSX_ALT_FILL if idx % 2 == 1 else None
        _write_text_cell(ws1, row, 1, label, fill=fill, border=_XLSX_THIN_BORDER)
        _write_number_cell(
            ws1, row, 2, val, number_format=num_fmt, fill=fill, border=_XLSX_THIN_BORDER
        )
        _write_text_cell(ws1, row, 3, note, fill=fill, border=_XLSX_THIN_BORDER)
        row += 1

    row += 1
    _write_text_cell(ws1, row, 1, "2. Phân bố điểm AI", font=_XLSX_SECTION_FONT, wrap=False)
    row += 1
    _write_table_header(ws1, row, ["Khoảng điểm", "Số hồ sơ", "Tỷ lệ (%)", "Cỡ mẫu / Ghi chú"])
    row += 1
    for idx, bucket in enumerate(report.score_distribution):
        fill = _XLSX_ALT_FILL if idx % 2 == 1 else None
        _write_text_cell(ws1, row, 1, bucket.label, fill=fill, border=_XLSX_THIN_BORDER)
        _write_number_cell(ws1, row, 2, bucket.count, fill=fill, border=_XLSX_THIN_BORDER)
        _write_number_cell(
            ws1,
            row,
            3,
            bucket.percentage,
            number_format="0.00",
            fill=fill,
            border=_XLSX_THIN_BORDER,
        )
        _write_text_cell(
            ws1,
            row,
            4,
            _fmt_sample_note(bucket.rate_samples.get("percentage")),
            fill=fill,
            border=_XLSX_THIN_BORDER,
        )
        row += 1
    _autofit_columns(ws1)

    # Sheet 2: Hiệu quả theo khuyến nghị AI
    ws2 = wb.create_sheet(title="Hiệu quả theo khuyến nghị AI")
    _write_text_cell(
        ws2, 1, 1, "Hiệu quả theo nhóm khuyến nghị AI", font=_XLSX_TITLE_FONT, wrap=False
    )
    _write_text_cell(ws2, 2, 1, f"Dữ liệu tính đến: {_fmt_datetime_vn(report.as_of)}", wrap=False)
    headers2 = [
        "Nhóm khuyến nghị AI",
        "Tổng hồ sơ",
        "Tỷ trọng (%)",
        "Cỡ mẫu tỷ trọng",
        "HR mời (hiện tại)",
        "HR từ chối (hiện tại)",
        "HR chưa quyết định",
        "Tỷ lệ HR mời (%)",
        "Cỡ mẫu HR mời",
        "Tham gia PV",
        "Đạt PV",
        "Trượt PV",
        "Vắng mặt (No-show)",
        "Chưa xác định kết quả PV",
        "Tỷ lệ Đạt PV (%)",
        "Cỡ mẫu Đạt PV",
    ]
    _write_table_header(ws2, 4, headers2)
    r2 = 5
    for idx, c in enumerate(report.recommendation_cohorts):
        fill = _XLSX_ALT_FILL if idx % 2 == 1 else None
        label = _RECOMMENDATION_LABELS.get(c.recommendation, c.recommendation)
        if c.is_small_sample:
            label = f"{label} [Mẫu nhỏ]"
        _write_text_cell(ws2, r2, 1, label, fill=fill, border=_XLSX_THIN_BORDER)
        _write_number_cell(ws2, r2, 2, c.total_count, fill=fill, border=_XLSX_THIN_BORDER)
        _write_number_cell(
            ws2, r2, 3, c.share_pct, number_format="0.00", fill=fill, border=_XLSX_THIN_BORDER
        )
        _write_text_cell(
            ws2,
            r2,
            4,
            _fmt_sample_note(c.rate_samples.get("share_pct")),
            fill=fill,
            border=_XLSX_THIN_BORDER,
        )
        _write_number_cell(ws2, r2, 5, c.hr_invited_count, fill=fill, border=_XLSX_THIN_BORDER)
        _write_number_cell(ws2, r2, 6, c.hr_rejected_count, fill=fill, border=_XLSX_THIN_BORDER)
        _write_number_cell(ws2, r2, 7, c.hr_pending_count, fill=fill, border=_XLSX_THIN_BORDER)
        _write_number_cell(
            ws2,
            r2,
            8,
            c.hr_invite_rate,
            number_format="0.00",
            fill=fill,
            border=_XLSX_THIN_BORDER,
        )
        _write_text_cell(
            ws2,
            r2,
            9,
            _fmt_sample_note(c.rate_samples.get("hr_invite_rate")),
            fill=fill,
            border=_XLSX_THIN_BORDER,
        )
        _write_number_cell(
            ws2, r2, 10, c.interview_attended_count, fill=fill, border=_XLSX_THIN_BORDER
        )
        _write_number_cell(
            ws2, r2, 11, c.interview_passed_count, fill=fill, border=_XLSX_THIN_BORDER
        )
        _write_number_cell(
            ws2, r2, 12, c.interview_failed_count, fill=fill, border=_XLSX_THIN_BORDER
        )
        _write_number_cell(
            ws2, r2, 13, c.interview_no_show_count, fill=fill, border=_XLSX_THIN_BORDER
        )
        _write_number_cell(
            ws2, r2, 14, c.interview_outcome_unknown_count, fill=fill, border=_XLSX_THIN_BORDER
        )
        _write_number_cell(
            ws2,
            r2,
            15,
            c.interview_pass_rate,
            number_format="0.00",
            fill=fill,
            border=_XLSX_THIN_BORDER,
        )
        _write_text_cell(
            ws2,
            r2,
            16,
            _fmt_sample_note(c.rate_samples.get("interview_pass_rate")),
            fill=fill,
            border=_XLSX_THIN_BORDER,
        )
        r2 += 1
    _autofit_columns(ws2)

    # Sheet 3: Phân rã chi tiết
    ws3 = wb.create_sheet(title="Phân rã chi tiết")
    is_cv = report.filters.group_by == "criteria_version"
    _write_text_cell(
        ws3,
        1,
        1,
        "Phân rã theo phiên bản tiêu chí" if is_cv else "Phân rã theo tin tuyển dụng",
        font=_XLSX_TITLE_FONT,
        wrap=False,
    )
    headers3 = [
        "Tin tuyển dụng",
        "Phòng ban",
        *(["Phiên bản tiêu chí", "Ngưỡng mời PV"] if is_cv else []),
        "Tổng hồ sơ",
        "Đã chấm",
        "Tỷ lệ chưa chấm (%)",
        "Cỡ mẫu chưa chấm",
        "Điểm TB",
        "Tương đồng AI ↔ HR (%)",
        "Cỡ mẫu tương đồng",
        "HR override điểm thấp (%)",
        "Cỡ mẫu override",
        "Tỷ lệ Đạt PV (%)",
        "Cỡ mẫu Đạt PV",
        "Cảnh báo quần thể",
    ]
    _write_table_header(ws3, 3, headers3)
    r3 = 4
    for idx, br in enumerate(report.breakdown):
        fill = _XLSX_ALT_FILL if idx % 2 == 1 else None
        col = 1
        _write_text_cell(ws3, r3, col, br.job_title, fill=fill, border=_XLSX_THIN_BORDER)
        col += 1
        _write_text_cell(ws3, r3, col, br.department_name, fill=fill, border=_XLSX_THIN_BORDER)
        col += 1
        if is_cv:
            ver_label = f"v{br.criteria_version_no}" if br.criteria_version_no is not None else "—"
            _write_text_cell(ws3, r3, col, ver_label, fill=fill, border=_XLSX_THIN_BORDER)
            col += 1
            _write_number_cell(
                ws3,
                r3,
                col,
                br.job_threshold,
                number_format="0.00",
                fill=fill,
                border=_XLSX_THIN_BORDER,
            )
            col += 1
        _write_number_cell(ws3, r3, col, br.total_applications, fill=fill, border=_XLSX_THIN_BORDER)
        col += 1
        _write_number_cell(ws3, r3, col, br.scored_count, fill=fill, border=_XLSX_THIN_BORDER)
        col += 1
        _write_number_cell(
            ws3,
            r3,
            col,
            br.unscored_rate,
            number_format="0.00",
            fill=fill,
            border=_XLSX_THIN_BORDER,
        )
        col += 1
        _write_text_cell(
            ws3,
            r3,
            col,
            _fmt_sample_note(br.rate_samples.get("unscored_rate")),
            fill=fill,
            border=_XLSX_THIN_BORDER,
        )
        col += 1
        _write_number_cell(
            ws3, r3, col, br.avg_score, number_format="0.00", fill=fill, border=_XLSX_THIN_BORDER
        )
        col += 1
        _write_number_cell(
            ws3,
            r3,
            col,
            br.ai_hr_agreement_rate,
            number_format="0.00",
            fill=fill,
            border=_XLSX_THIN_BORDER,
        )
        col += 1
        _write_text_cell(
            ws3,
            r3,
            col,
            _fmt_sample_note(br.rate_samples.get("ai_hr_agreement_rate")),
            fill=fill,
            border=_XLSX_THIN_BORDER,
        )
        col += 1
        _write_number_cell(
            ws3,
            r3,
            col,
            br.low_score_hr_override_rate,
            number_format="0.00",
            fill=fill,
            border=_XLSX_THIN_BORDER,
        )
        col += 1
        _write_text_cell(
            ws3,
            r3,
            col,
            _fmt_sample_note(br.rate_samples.get("low_score_hr_override_rate")),
            fill=fill,
            border=_XLSX_THIN_BORDER,
        )
        col += 1
        _write_number_cell(
            ws3,
            r3,
            col,
            br.interview_pass_rate,
            number_format="0.00",
            fill=fill,
            border=_XLSX_THIN_BORDER,
        )
        col += 1
        _write_text_cell(
            ws3,
            r3,
            col,
            _fmt_sample_note(br.rate_samples.get("interview_pass_rate")),
            fill=fill,
            border=_XLSX_THIN_BORDER,
        )
        col += 1
        _write_text_cell(
            ws3,
            r3,
            col,
            "Cảnh báo mẫu nhỏ (< 10)" if br.is_small_sample else "Bình thường",
            fill=fill,
            border=_XLSX_THIN_BORDER,
        )
        r3 += 1
    _autofit_columns(ws3)

    return _workbook_to_bytes(wb)


def render_funnel_xlsx(report: FunnelReportOut, meta: ExportMetadata) -> bytes:
    wb = openpyxl.Workbook()

    # Sheet 1: Phễu tuyển dụng
    ws1 = wb.active
    assert ws1 is not None
    ws1.title = "Phễu tuyển dụng"

    row = _write_metadata_block(
        ws1,
        title="Báo cáo phễu tuyển dụng",
        from_date=report.filters.from_date,
        to_date=report.filters.to_date,
        department_name=report.filters.department_name,
        job_title=report.filters.job_title,
        criteria_version_no=None,
        as_of=report.as_of,
        meta=meta,
        is_small_sample=report.summary.is_small_sample,
        total_applications=report.summary.total_applications,
        extra_notes=[
            "Số liệu 'Được mời phỏng vấn' đếm tất cả hồ sơ đã từng có lời mời PV "
            "(bao gồm lịch đã hủy).",
            "Giai đoạn Thử việc chưa triển khai trong hệ thống "
            "(probation_stage_available = false).",
        ],
    )

    _write_text_cell(ws1, row, 1, "1. Các giai đoạn phễu", font=_XLSX_SECTION_FONT, wrap=False)
    row += 1
    _write_table_header(
        ws1,
        row,
        [
            "Giai đoạn",
            "Số hồ sơ",
            "Chuyển đổi từ bước trước (%)",
            "Cỡ mẫu bước trước",
            "Tỷ lệ tích lũy từ nộp (%)",
            "Cỡ mẫu tích lũy",
        ],
    )
    row += 1
    for idx, st in enumerate(report.stages):
        fill = _XLSX_ALT_FILL if idx % 2 == 1 else None
        _write_text_cell(
            ws1, row, 1, _STAGE_LABELS.get(st.key, st.key), fill=fill, border=_XLSX_THIN_BORDER
        )
        _write_number_cell(ws1, row, 2, st.count, fill=fill, border=_XLSX_THIN_BORDER)
        _write_number_cell(
            ws1,
            row,
            3,
            st.conversion_from_previous_pct,
            number_format="0.00",
            fill=fill,
            border=_XLSX_THIN_BORDER,
        )
        _write_text_cell(
            ws1,
            row,
            4,
            _fmt_sample_note(st.rate_samples.get("conversion_from_previous_pct")),
            fill=fill,
            border=_XLSX_THIN_BORDER,
        )
        _write_number_cell(
            ws1,
            row,
            5,
            st.conversion_from_submitted_pct,
            number_format="0.00",
            fill=fill,
            border=_XLSX_THIN_BORDER,
        )
        _write_text_cell(
            ws1,
            row,
            6,
            _fmt_sample_note(st.rate_samples.get("conversion_from_submitted_pct")),
            fill=fill,
            border=_XLSX_THIN_BORDER,
        )
        row += 1

    _write_text_cell(
        ws1,
        row + 1,
        1,
        "Thời gian TB nộp → mời PV đầu tiên (giờ)",
        font=Font(name="Calibri", size=10, bold=True),
    )
    _write_number_cell(
        ws1, row + 1, 2, report.summary.avg_submit_to_invite_hours, number_format="0.00"
    )
    row += 3

    _write_text_cell(
        ws1,
        row,
        1,
        "2. Phân tích rời phễu & đang xử lý (tình trạng hiện tại)",
        font=_XLSX_SECTION_FONT,
        wrap=False,
    )
    row += 1
    _write_table_header(ws1, row, ["Trạng thái / Lý do rời phễu", "Số hồ sơ"])
    row += 1
    d = report.dropoffs
    dropoff_rows = [
        ("Đang chờ sàng lọc / HR duyệt (chưa từng mời PV)", d.pending_review_count),
        ("Bị từ chối ở vòng sàng lọc", d.rejected_at_screening_count),
        ("Quay lại HR duyệt sau khi đã từng mời PV", d.returned_to_review_count),
        ("Bị từ chối sau khi đã từng mời PV", d.rejected_after_invitation_count),
        ("Đang chờ phỏng vấn / chờ kết quả PV", d.awaiting_interview_or_result_count),
        ("Ứng viên từ chối lời mời PV", d.candidate_declined_count),
        ("Ứng viên không phản hồi trong thời hạn", d.candidate_no_response_count),
        ("Ứng viên vắng mặt (No-show)", d.interview_no_show_count),
        ("Không đạt phỏng vấn (FAIL)", d.interview_failed_count),
        ("Chưa xác định kết quả PV", d.interview_outcome_unknown_count),
    ]
    for idx, (label, cnt) in enumerate(dropoff_rows):
        fill = _XLSX_ALT_FILL if idx % 2 == 1 else None
        _write_text_cell(ws1, row, 1, label, fill=fill, border=_XLSX_THIN_BORDER)
        _write_number_cell(ws1, row, 2, cnt, fill=fill, border=_XLSX_THIN_BORDER)
        row += 1
    _autofit_columns(ws1)

    # Sheet 2: Phân rã theo tin tuyển dụng
    ws2 = wb.create_sheet(title="Phân rã theo tin tuyển dụng")
    _write_text_cell(
        ws2, 1, 1, "Phễu tuyển dụng theo tin tuyển dụng", font=_XLSX_TITLE_FONT, wrap=False
    )
    _write_table_header(
        ws2,
        3,
        [
            "Tin tuyển dụng",
            "Phòng ban",
            "Đã nộp",
            "Được mời PV",
            "Tham gia PV",
            "Đạt PV",
            "Tỷ lệ mời PV (%)",
            "Cỡ mẫu mời PV",
            "Tỷ lệ Đạt PV (%)",
            "Cỡ mẫu Đạt PV",
            "Tỷ lệ Đạt tổng (%)",
            "Cỡ mẫu Đạt tổng",
        ],
    )
    r2 = 4
    for idx, br in enumerate(report.by_job):
        fill = _XLSX_ALT_FILL if idx % 2 == 1 else None
        _write_text_cell(ws2, r2, 1, br.job_title, fill=fill, border=_XLSX_THIN_BORDER)
        _write_text_cell(ws2, r2, 2, br.department_name, fill=fill, border=_XLSX_THIN_BORDER)
        _write_number_cell(ws2, r2, 3, br.submitted_count, fill=fill, border=_XLSX_THIN_BORDER)
        _write_number_cell(ws2, r2, 4, br.invited_count, fill=fill, border=_XLSX_THIN_BORDER)
        _write_number_cell(ws2, r2, 5, br.attended_count, fill=fill, border=_XLSX_THIN_BORDER)
        _write_number_cell(ws2, r2, 6, br.passed_count, fill=fill, border=_XLSX_THIN_BORDER)
        _write_number_cell(
            ws2, r2, 7, br.invite_rate, number_format="0.00", fill=fill, border=_XLSX_THIN_BORDER
        )
        _write_text_cell(
            ws2,
            r2,
            8,
            _fmt_sample_note(br.rate_samples.get("invite_rate")),
            fill=fill,
            border=_XLSX_THIN_BORDER,
        )
        _write_number_cell(
            ws2,
            r2,
            9,
            br.interview_pass_rate,
            number_format="0.00",
            fill=fill,
            border=_XLSX_THIN_BORDER,
        )
        _write_text_cell(
            ws2,
            r2,
            10,
            _fmt_sample_note(br.rate_samples.get("interview_pass_rate")),
            fill=fill,
            border=_XLSX_THIN_BORDER,
        )
        _write_number_cell(
            ws2,
            r2,
            11,
            br.overall_pass_rate,
            number_format="0.00",
            fill=fill,
            border=_XLSX_THIN_BORDER,
        )
        _write_text_cell(
            ws2,
            r2,
            12,
            _fmt_sample_note(br.rate_samples.get("overall_pass_rate")),
            fill=fill,
            border=_XLSX_THIN_BORDER,
        )
        r2 += 1
    _autofit_columns(ws2)

    return _workbook_to_bytes(wb)


# ---------------------------------------------------------------------------
# PDF (.pdf) helpers
# ---------------------------------------------------------------------------


def _pdf_styles() -> dict[str, ParagraphStyle]:
    return {
        "title": ParagraphStyle(
            "ReportTitle",
            fontName=_FONT_BOLD,
            fontSize=15,
            leading=20,
            textColor=colors.HexColor("#1E293B"),
            spaceAfter=6,
        ),
        "section": ParagraphStyle(
            "ReportSection",
            fontName=_FONT_BOLD,
            fontSize=11,
            leading=15,
            textColor=colors.HexColor("#1E3A8A"),
            spaceBefore=8,
            spaceAfter=4,
        ),
        "body": ParagraphStyle(
            "ReportBody",
            fontName=_FONT_REGULAR,
            fontSize=8.5,
            leading=12,
            textColor=colors.HexColor("#0F172A"),
        ),
        "warn": ParagraphStyle(
            "ReportWarn",
            fontName=_FONT_BOLD,
            fontSize=8.5,
            leading=12,
            textColor=colors.HexColor("#92400E"),
            backColor=colors.HexColor("#FEF3C7"),
            borderPadding=4,
        ),
        "th": ParagraphStyle(
            "TableHeader",
            fontName=_FONT_BOLD,
            fontSize=7.5,
            leading=10,
            textColor=colors.white,
        ),
        "td": ParagraphStyle(
            "TableCell",
            fontName=_FONT_REGULAR,
            fontSize=7.5,
            leading=10,
            textColor=colors.HexColor("#0F172A"),
        ),
    }


def _p(text: object, style: ParagraphStyle) -> Paragraph:
    return Paragraph(xml_escape("" if text is None else str(text)), style)


def _styled_table(
    headers: list[str],
    rows: list[list[object]],
    col_widths: list[float],
    styles: dict[str, ParagraphStyle],
) -> Table:
    data = [[_p(h, styles["th"]) for h in headers]]
    for row in rows:
        data.append([_p(cell, styles["td"]) for cell in row])
    tbl = Table(data, colWidths=col_widths, repeatRows=1)
    tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1E3A8A")),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F8FAFC")]),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 4),
                ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                ("TOPPADDING", (0, 0), (-1, -1), 3),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
            ]
        )
    )
    return tbl


def _build_score_distribution_chart(report: AiScreeningReportOut) -> Drawing:
    drawing = Drawing(480, 155)
    drawing.add(
        String(
            0,
            140,
            "Phân bố điểm AI (số lượng hồ sơ theo khoảng điểm)",
            fontName=_FONT_BOLD,
            fontSize=9.5,
            fillColor=colors.HexColor("#1E293B"),
        )
    )
    chart = VerticalBarChart()
    chart.x = 40
    chart.y = 22
    chart.height = 105
    chart.width = 415
    counts = [b.count for b in report.score_distribution]
    chart.data = [counts]
    chart.categoryAxis.categoryNames = [b.label for b in report.score_distribution]
    chart.categoryAxis.labels.fontName = _FONT_REGULAR
    chart.categoryAxis.labels.fontSize = 8
    chart.valueAxis.valueMin = 0
    chart.valueAxis.valueMax = max(counts) + 1 if max(counts, default=0) > 0 else 5
    chart.valueAxis.labels.fontName = _FONT_REGULAR
    chart.valueAxis.labels.fontSize = 8
    chart.bars[0].fillColor = colors.HexColor("#2563EB")
    drawing.add(chart)
    return drawing


def _build_cohort_comparison_chart(report: AiScreeningReportOut) -> Drawing:
    drawing = Drawing(480, 175)
    drawing.add(
        String(
            0,
            160,
            "So sánh tỷ lệ HR mời PV và tỷ lệ Đạt PV theo nhóm khuyến nghị AI (%)",
            fontName=_FONT_BOLD,
            fontSize=9.5,
            fillColor=colors.HexColor("#1E293B"),
        )
    )
    chart = VerticalBarChart()
    chart.x = 40
    chart.y = 32
    chart.height = 100
    chart.width = 415
    invite_rates = [
        float(c.hr_invite_rate) if c.hr_invite_rate is not None else 0.0
        for c in report.recommendation_cohorts
    ]
    pass_rates = [
        float(c.interview_pass_rate) if c.interview_pass_rate is not None else 0.0
        for c in report.recommendation_cohorts
    ]
    chart.data = [invite_rates, pass_rates]
    chart.categoryAxis.categoryNames = [
        _RECOMMENDATION_LABELS.get(c.recommendation, c.recommendation)
        for c in report.recommendation_cohorts
    ]
    chart.categoryAxis.labels.fontName = _FONT_REGULAR
    chart.categoryAxis.labels.fontSize = 7.5
    chart.valueAxis.valueMin = 0
    chart.valueAxis.valueMax = 100
    chart.valueAxis.valueStep = 25
    chart.valueAxis.labels.fontName = _FONT_REGULAR
    chart.valueAxis.labels.fontSize = 8
    chart.bars[0].fillColor = colors.HexColor("#0284C7")
    chart.bars[1].fillColor = colors.HexColor("#16A34A")
    drawing.add(chart)

    legend = Legend()
    legend.x = 40
    legend.y = 148
    legend.fontName = _FONT_REGULAR
    legend.fontSize = 7.5
    legend.columnMaximum = 1
    legend.colorNamePairs = [
        (colors.HexColor("#0284C7"), "Tỷ lệ HR mời PV (%)"),
        (colors.HexColor("#16A34A"), "Tỷ lệ Đạt PV (%)"),
    ]
    drawing.add(legend)
    return drawing


def _build_funnel_chart(report: FunnelReportOut) -> Drawing:
    drawing = Drawing(480, 155)
    drawing.add(
        String(
            0,
            140,
            "Biểu đồ phễu tuyển dụng (4 giai đoạn đã triển khai)",
            fontName=_FONT_BOLD,
            fontSize=9.5,
            fillColor=colors.HexColor("#1E293B"),
        )
    )
    chart = HorizontalBarChart()
    chart.x = 125
    chart.y = 20
    chart.height = 105
    chart.width = 330
    # HorizontalBarChart renders bottom-to-top, so reverse to show SUBMITTED at top.
    stages_rev = list(reversed(report.stages))
    counts = [st.count for st in stages_rev]
    chart.data = [counts]
    chart.categoryAxis.categoryNames = [_STAGE_LABELS.get(st.key, st.key) for st in stages_rev]
    chart.categoryAxis.labels.fontName = _FONT_REGULAR
    chart.categoryAxis.labels.fontSize = 8
    chart.valueAxis.valueMin = 0
    chart.valueAxis.valueMax = max(counts) + 1 if max(counts, default=0) > 0 else 5
    chart.valueAxis.labels.fontName = _FONT_REGULAR
    chart.valueAxis.labels.fontSize = 8
    chart.bars[0].fillColor = colors.HexColor("#1D4ED8")
    drawing.add(chart)
    return drawing


def render_ai_screening_pdf(report: AiScreeningReportOut, meta: ExportMetadata) -> bytes:
    _ensure_pdf_fonts()
    styles = _pdf_styles()
    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=15 * mm,
        rightMargin=15 * mm,
        topMargin=14 * mm,
        bottomMargin=14 * mm,
    )
    usable_w = A4[0] - 30 * mm
    story: list[object] = []

    story.append(_p("Báo cáo hiệu quả chấm điểm AI", styles["title"]))
    ver_label = (
        f"v{report.filters.criteria_version_no}" if report.filters.criteria_version_no else "Tất cả"
    )
    meta_lines = [
        f"Khoảng thời gian (UTC+7): {_fmt_date(report.filters.from_date)} – "
        f"{_fmt_date(report.filters.to_date)}",
        f"Phòng ban: {report.filters.department_name or 'Tất cả'} | "
        f"Tin tuyển dụng: {report.filters.job_title or 'Tất cả'} | "
        f"Phiên bản tiêu chí: {ver_label}",
        f"Dữ liệu tính đến: {_fmt_datetime_vn(report.as_of)} | "
        f"Người xuất: {meta.exporter_name} | Thời điểm xuất: {_fmt_datetime_vn(meta.exported_at)}",
    ]
    for line in meta_lines:
        story.append(_p(line, styles["body"]))
    story.append(Spacer(1, 4))

    s = report.summary
    rs = s.rate_samples
    if s.is_small_sample:
        story.append(
            _p(
                f"Cảnh báo mẫu nhỏ: Tổng số hồ sơ trong kỳ là {s.total_applications} (< 10). "
                "Các tỷ lệ chỉ mang tính tham khảo.",
                styles["warn"],
            )
        )
        story.append(Spacer(1, 4))

    story.append(_build_score_distribution_chart(report))
    story.append(Spacer(1, 6))
    story.append(_build_cohort_comparison_chart(report))
    story.append(Spacer(1, 6))

    story.append(_p("1. Chỉ số tổng quan", styles["section"]))
    summary_rows = [
        [
            "Tổng hồ sơ / Đã xử lý / Đang chờ",
            f"{s.total_applications} / {s.processed_count} / {s.pending_count}",
        ],
        [
            "Đã chấm / Cần xem xét / Thất bại",
            f"{s.scored_count} / {s.needs_review_count} / {s.failed_count}",
        ],
        ["Tỷ lệ chưa chấm được", _fmt_rate_with_sample(s.unscored_rate, rs.get("unscored_rate"))],
        [
            "Điểm trung bình / Trung vị AI",
            f"{_fmt_decimal(s.avg_score)} / {_fmt_decimal(s.median_score)} "
            f"(n = {s.scored_with_total_count})",
        ],
        [
            "Độ tương đồng AI ↔ HR (quyết định hiện tại)",
            _fmt_rate_with_sample(s.ai_hr_agreement_rate, rs.get("ai_hr_agreement_rate")),
        ],
        [
            "Tỷ lệ HR mời nhóm AI đề xuất mời",
            _fmt_rate_with_sample(
                s.invite_recommended_hr_invite_rate, rs.get("invite_recommended_hr_invite_rate")
            ),
        ],
        [
            "Tỷ lệ HR override nhóm điểm thấp",
            _fmt_rate_with_sample(
                s.low_score_hr_override_rate, rs.get("low_score_hr_override_rate")
            ),
        ],
        [
            "Tỷ lệ Đạt PV nhóm AI đề xuất mời",
            _fmt_rate_with_sample(
                s.invite_recommended_interview_pass_rate,
                rs.get("invite_recommended_interview_pass_rate"),
            ),
        ],
        [
            "Thời gian TB nộp → chấm / nộp → mời PV đầu tiên (giờ)",
            f"{_fmt_decimal(s.avg_submit_to_scored_hours)} / "
            f"{_fmt_decimal(s.avg_submit_to_invite_hours)}",
        ],
    ]
    story.append(
        _styled_table(
            ["Chỉ số", "Giá trị"], summary_rows, [usable_w * 0.52, usable_w * 0.48], styles
        )
    )

    story.append(_p("2. Hiệu quả theo nhóm khuyến nghị AI", styles["section"]))
    cohort_rows = []
    for c in report.recommendation_cohorts:
        label = _RECOMMENDATION_LABELS.get(c.recommendation, c.recommendation)
        if c.is_small_sample:
            label = f"{label} [Mẫu nhỏ]"
        share_str = _fmt_rate_with_sample(c.share_pct, c.rate_samples.get("share_pct"))
        cohort_rows.append(
            [
                label,
                f"{c.total_count} ({share_str})",
                f"Mời: {c.hr_invited_count} / Từ chối: {c.hr_rejected_count} / "
                f"Chờ: {c.hr_pending_count}",
                _fmt_rate_with_sample(c.hr_invite_rate, c.rate_samples.get("hr_invite_rate")),
                f"Đạt: {c.interview_passed_count} / Trượt: {c.interview_failed_count} / "
                f"No-show: {c.interview_no_show_count} / Chưa xác định kết quả PV: "
                f"{c.interview_outcome_unknown_count}",
                _fmt_rate_with_sample(
                    c.interview_pass_rate, c.rate_samples.get("interview_pass_rate")
                ),
            ]
        )
    story.append(
        _styled_table(
            [
                "Khuyến nghị AI",
                "Số lượng & tỷ trọng",
                "Quyết định HR hiện tại",
                "Tỷ lệ HR mời",
                "Kết quả phỏng vấn",
                "Tỷ lệ Đạt PV",
            ],
            cohort_rows,
            [
                usable_w * 0.17,
                usable_w * 0.16,
                usable_w * 0.17,
                usable_w * 0.15,
                usable_w * 0.20,
                usable_w * 0.15,
            ],
            styles,
        )
    )

    story.append(_p("3. Phân rã chi tiết", styles["section"]))
    is_cv = report.filters.group_by == "criteria_version"
    br_rows = []
    for br in report.breakdown:
        title = br.job_title
        if is_cv and br.criteria_version_no is not None:
            title = f"{br.job_title} (v{br.criteria_version_no})"
        if br.is_small_sample:
            title = f"{title} [Mẫu nhỏ]"
        br_rows.append(
            [
                title,
                br.department_name,
                f"{br.total_applications} ({br.scored_count} đã chấm)",
                _fmt_decimal(br.avg_score),
                _fmt_rate_with_sample(
                    br.ai_hr_agreement_rate, br.rate_samples.get("ai_hr_agreement_rate")
                ),
                _fmt_rate_with_sample(
                    br.low_score_hr_override_rate,
                    br.rate_samples.get("low_score_hr_override_rate"),
                ),
                _fmt_rate_with_sample(
                    br.interview_pass_rate, br.rate_samples.get("interview_pass_rate")
                ),
            ]
        )
    story.append(
        _styled_table(
            [
                "Tin / Phiên bản",
                "Phòng ban",
                "Hồ sơ",
                "Điểm TB",
                "Tương đồng AI↔HR",
                "Override điểm thấp",
                "Đạt PV",
            ],
            br_rows,
            [
                usable_w * 0.21,
                usable_w * 0.14,
                usable_w * 0.12,
                usable_w * 0.08,
                usable_w * 0.15,
                usable_w * 0.15,
                usable_w * 0.15,
            ],
            styles,
        )
    )

    doc.build(story)
    return buf.getvalue()


def render_funnel_pdf(report: FunnelReportOut, meta: ExportMetadata) -> bytes:
    _ensure_pdf_fonts()
    styles = _pdf_styles()
    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=15 * mm,
        rightMargin=15 * mm,
        topMargin=14 * mm,
        bottomMargin=14 * mm,
    )
    usable_w = A4[0] - 30 * mm
    story: list[object] = []

    story.append(_p("Báo cáo phễu tuyển dụng", styles["title"]))
    meta_lines = [
        f"Khoảng thời gian (UTC+7): {_fmt_date(report.filters.from_date)} – "
        f"{_fmt_date(report.filters.to_date)}",
        f"Phòng ban: {report.filters.department_name or 'Tất cả'} | "
        f"Tin tuyển dụng: {report.filters.job_title or 'Tất cả'}",
        f"Dữ liệu tính đến: {_fmt_datetime_vn(report.as_of)} | "
        f"Người xuất: {meta.exporter_name} | Thời điểm xuất: {_fmt_datetime_vn(meta.exported_at)}",
        "Lưu ý: Mốc 'Được mời phỏng vấn' đếm tất cả hồ sơ đã từng được mời (kể cả lịch bị hủy). "
        "Giai đoạn Thử việc chưa triển khai.",
    ]
    for line in meta_lines:
        story.append(_p(line, styles["body"]))
    story.append(Spacer(1, 4))

    if report.summary.is_small_sample:
        story.append(
            _p(
                f"Cảnh báo mẫu nhỏ: Tổng số hồ sơ trong kỳ là "
                f"{report.summary.total_applications} (< 10).",
                styles["warn"],
            )
        )
        story.append(Spacer(1, 4))

    story.append(_build_funnel_chart(report))
    story.append(Spacer(1, 6))

    story.append(_p("1. Chuyển đổi qua các giai đoạn", styles["section"]))
    stage_rows = [
        [
            _STAGE_LABELS.get(st.key, st.key),
            str(st.count),
            _fmt_rate_with_sample(
                st.conversion_from_previous_pct,
                st.rate_samples.get("conversion_from_previous_pct"),
            ),
            _fmt_rate_with_sample(
                st.conversion_from_submitted_pct,
                st.rate_samples.get("conversion_from_submitted_pct"),
            ),
        ]
        for st in report.stages
    ]
    story.append(
        _styled_table(
            ["Giai đoạn", "Số hồ sơ", "Chuyển đổi từ bước trước", "Tỷ lệ tích lũy từ nộp"],
            stage_rows,
            [usable_w * 0.28, usable_w * 0.14, usable_w * 0.29, usable_w * 0.29],
            styles,
        )
    )
    story.append(Spacer(1, 4))
    story.append(
        _p(
            f"Thời gian trung bình nộp hồ sơ → mời PV đầu tiên: "
            f"{_fmt_decimal(report.summary.avg_submit_to_invite_hours)} giờ",
            styles["body"],
        )
    )

    story.append(_p("2. Phân tích rời phễu & đang xử lý", styles["section"]))
    d = report.dropoffs
    dropoff_rows = [
        ["Đang chờ sàng lọc / HR duyệt (chưa từng mời PV)", str(d.pending_review_count)],
        ["Bị từ chối ở vòng sàng lọc", str(d.rejected_at_screening_count)],
        ["Quay lại HR duyệt sau khi đã từng mời PV", str(d.returned_to_review_count)],
        ["Bị từ chối sau khi đã từng mời PV", str(d.rejected_after_invitation_count)],
        ["Đang chờ phỏng vấn / chờ kết quả PV", str(d.awaiting_interview_or_result_count)],
        ["Ứng viên từ chối lời mời PV", str(d.candidate_declined_count)],
        ["Ứng viên không phản hồi trong thời hạn", str(d.candidate_no_response_count)],
        ["Ứng viên vắng mặt (No-show)", str(d.interview_no_show_count)],
        ["Không đạt phỏng vấn (FAIL)", str(d.interview_failed_count)],
        ["Chưa xác định kết quả PV", str(d.interview_outcome_unknown_count)],
    ]
    story.append(
        _styled_table(
            ["Trạng thái / Lý do rời phễu", "Số hồ sơ"],
            dropoff_rows,
            [usable_w * 0.78, usable_w * 0.22],
            styles,
        )
    )

    story.append(_p("3. Phân rã theo tin tuyển dụng", styles["section"]))
    job_rows = [
        [
            br.job_title,
            br.department_name,
            f"{br.submitted_count} / {br.invited_count} / {br.attended_count} / {br.passed_count}",
            _fmt_rate_with_sample(br.invite_rate, br.rate_samples.get("invite_rate")),
            _fmt_rate_with_sample(
                br.interview_pass_rate, br.rate_samples.get("interview_pass_rate")
            ),
            _fmt_rate_with_sample(br.overall_pass_rate, br.rate_samples.get("overall_pass_rate")),
        ]
        for br in report.by_job
    ]
    story.append(
        _styled_table(
            [
                "Tin tuyển dụng",
                "Phòng ban",
                "Nộp / Mời / Tham gia / Đạt",
                "Tỷ lệ mời PV",
                "Tỷ lệ Đạt PV",
                "Tỷ lệ Đạt tổng",
            ],
            job_rows,
            [
                usable_w * 0.22,
                usable_w * 0.15,
                usable_w * 0.18,
                usable_w * 0.15,
                usable_w * 0.15,
                usable_w * 0.15,
            ],
            styles,
        )
    )

    doc.build(story)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# Probation effectiveness (UC1.14, round D2)
# ---------------------------------------------------------------------------

_PROBATION_TITLE = "Báo cáo hiệu quả thử việc"
_PROBATION_NOTE = (
    "Đợt thử việc được tính theo ngày kết thúc thử việc trong khoảng lọc. "
    "Tỷ lệ Đạt tính trên các đợt đã kết luận; task đã xóa không được tính."
)


def _probation_meta_rows(report: ProbationReportOut, meta: ExportMetadata) -> list[tuple[str, str]]:
    return [
        (
            "Ngày kết thúc thử việc (UTC+7)",
            f"{_fmt_date(report.filters.from_date)} – {_fmt_date(report.filters.to_date)}",
        ),
        ("Phòng ban", report.filters.department_name or "Tất cả"),
        ("Tin tuyển dụng", report.filters.job_title or "Tất cả"),
        ("Dữ liệu tính đến", _fmt_datetime_vn(report.as_of)),
        ("Người xuất báo cáo", meta.exporter_name),
        ("Thời điểm xuất", _fmt_datetime_vn(meta.exported_at)),
        ("Lưu ý", _PROBATION_NOTE),
    ]


def _probation_kpis(report: ProbationReportOut) -> list[tuple[str, str]]:
    summary, tasks = report.summary, report.tasks
    return [
        ("Tổng số đợt thử việc", str(summary.total_probations)),
        ("Đang thử việc", str(summary.ongoing_count)),
        ("Đạt", str(summary.passed_count)),
        ("Không đạt", str(summary.failed_count)),
        ("Quá hạn chưa kết luận", str(summary.overdue_unconcluded_count)),
        ("Tỷ lệ Đạt", _fmt_rate_with_sample(summary.pass_rate, summary.pass_rate_sample)),
        ("Thời gian thử việc trung bình (ngày)", _fmt_decimal(summary.avg_duration_days)),
        ("Tổng số task", str(tasks.total_tasks)),
        ("Số task trung bình mỗi đợt", _fmt_decimal(tasks.avg_tasks_per_probation)),
        (
            "Đã nộp / đúng hạn / muộn",
            f"{tasks.submitted_count} / {tasks.on_time_count} / {tasks.late_count}",
        ),
        ("Chưa nộp", str(tasks.not_submitted_count)),
        ("Task Đạt / Không đạt", f"{tasks.passed_count} / {tasks.failed_count}"),
        ("Tỷ lệ nộp đúng hạn", _fmt_rate_with_sample(tasks.on_time_rate, tasks.on_time_sample)),
        ("Tỷ lệ task Đạt", _fmt_rate_with_sample(tasks.task_pass_rate, tasks.task_pass_sample)),
    ]


_PROBATION_DEPT_HEADERS = [
    "Phòng ban",
    "Số đợt",
    "Đạt",
    "Không đạt",
    "Tỷ lệ Đạt",
    "Tỷ lệ task Đạt",
]


def _probation_dept_rows(report: ProbationReportOut) -> list[list[object]]:
    return [
        [
            row.department_name,
            row.total_probations,
            row.passed_count,
            row.failed_count,
            _fmt_rate_with_sample(row.pass_rate, row.pass_rate_sample),
            _fmt_rate_with_sample(row.task_pass_rate, row.task_pass_sample),
        ]
        for row in report.by_department
    ]


def render_probation_xlsx(report: ProbationReportOut, meta: ExportMetadata) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Hiệu quả thử việc"
    _write_text_cell(ws, 1, 1, _PROBATION_TITLE, font=_XLSX_TITLE_FONT, wrap=False)
    row = 3
    for label, value in _probation_meta_rows(report, meta):
        _write_text_cell(ws, row, 1, label, font=Font(name="Calibri", size=10, bold=True))
        _write_text_cell(ws, row, 2, value)
        row += 1
    row += 1

    _write_text_cell(ws, row, 1, "1. Chỉ số chính", font=_XLSX_SECTION_FONT, wrap=False)
    row += 1
    _write_table_header(ws, row, ["Chỉ số", "Giá trị"])
    row += 1
    for idx, (label, value) in enumerate(_probation_kpis(report)):
        fill = _XLSX_ALT_FILL if idx % 2 == 1 else None
        _write_text_cell(ws, row, 1, label, fill=fill, border=_XLSX_THIN_BORDER)
        _write_text_cell(ws, row, 2, value, fill=fill, border=_XLSX_THIN_BORDER)
        row += 1
    row += 1

    _write_text_cell(ws, row, 1, "2. Theo phòng ban", font=_XLSX_SECTION_FONT, wrap=False)
    row += 1
    _write_table_header(ws, row, _PROBATION_DEPT_HEADERS)
    row += 1
    for idx, values in enumerate(_probation_dept_rows(report)):
        fill = _XLSX_ALT_FILL if idx % 2 == 1 else None
        for col, value in enumerate(values, start=1):
            if isinstance(value, int):
                _write_number_cell(ws, row, col, value, fill=fill, border=_XLSX_THIN_BORDER)
            else:
                _write_text_cell(ws, row, col, value, fill=fill, border=_XLSX_THIN_BORDER)
        row += 1
    _autofit_columns(ws)
    return _workbook_to_bytes(wb)


def render_probation_pdf(report: ProbationReportOut, meta: ExportMetadata) -> bytes:
    _ensure_pdf_fonts()
    styles = _pdf_styles()
    buf = BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=15 * mm,
        rightMargin=15 * mm,
        topMargin=14 * mm,
        bottomMargin=14 * mm,
    )
    usable_w = A4[0] - 30 * mm
    story: list[object] = [_p(_PROBATION_TITLE, styles["title"])]
    for label, value in _probation_meta_rows(report, meta):
        story.append(_p(f"{label}: {value}", styles["body"]))
    story.append(Spacer(1, 6))
    story.append(_p("1. Chỉ số chính", styles["section"]))
    story.append(
        _styled_table(
            ["Chỉ số", "Giá trị"],
            [list(item) for item in _probation_kpis(report)],
            [usable_w * 0.55, usable_w * 0.45],
            styles,
        )
    )
    story.append(_p("2. Theo phòng ban", styles["section"]))
    widths = [0.30, 0.10, 0.10, 0.12, 0.19, 0.19]
    story.append(
        _styled_table(
            _PROBATION_DEPT_HEADERS,
            _probation_dept_rows(report),
            [usable_w * w for w in widths],
            styles,
        )
    )
    doc.build(story)
    return buf.getvalue()
