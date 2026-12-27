"""Excel (.xlsx) renderer for the AI screening effectiveness report."""

from decimal import Decimal

import openpyxl

from app.modules.reports.exporters.common import (
    _RECOMMENDATION_LABELS,
    _XLSX_ALT_FILL,
    _XLSX_SECTION_FONT,
    _XLSX_THIN_BORDER,
    _XLSX_TITLE_FONT,
    ExportMetadata,
    _autofit_columns,
    _fmt_datetime_vn,
    _fmt_sample_note,
    _workbook_to_bytes,
    _write_metadata_block,
    _write_number_cell,
    _write_table_header,
    _write_text_cell,
)
from app.modules.reports.schemas import AiScreeningReportOut

__all__ = ["render_ai_screening_xlsx"]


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
