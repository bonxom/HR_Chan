"""Excel (.xlsx) renderer for the recruitment funnel report."""

import openpyxl
from openpyxl.styles import Font

from app.modules.reports.exporters.common import (
    _STAGE_LABELS,
    _XLSX_ALT_FILL,
    _XLSX_SECTION_FONT,
    _XLSX_THIN_BORDER,
    _XLSX_TITLE_FONT,
    ExportMetadata,
    _autofit_columns,
    _fmt_sample_note,
    _workbook_to_bytes,
    _write_metadata_block,
    _write_number_cell,
    _write_table_header,
    _write_text_cell,
)
from app.modules.reports.schemas import FunnelReportOut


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
