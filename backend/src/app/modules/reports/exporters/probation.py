"""Probation effectiveness report renderers (UC1.14, round D2)."""

from io import BytesIO

import openpyxl
from openpyxl.styles import Font
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Spacer

from app.modules.reports.exporters.common import (
    _XLSX_ALT_FILL,
    _XLSX_SECTION_FONT,
    _XLSX_THIN_BORDER,
    _XLSX_TITLE_FONT,
    ExportMetadata,
    _autofit_columns,
    _ensure_pdf_fonts,
    _fmt_date,
    _fmt_datetime_vn,
    _fmt_decimal,
    _fmt_rate_with_sample,
    _workbook_to_bytes,
    _write_number_cell,
    _write_table_header,
    _write_text_cell,
)
from app.modules.reports.exporters.pdf_charts import _p, _pdf_styles, _styled_table
from app.modules.reports.schemas import ProbationReportOut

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
