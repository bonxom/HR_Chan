"""PDF (.pdf) renderers for AI screening and funnel reports."""

from io import BytesIO

from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import SimpleDocTemplate, Spacer

from app.modules.reports.exporters.common import (
    _RECOMMENDATION_LABELS,
    _STAGE_LABELS,
    ExportMetadata,
    _ensure_pdf_fonts,
    _fmt_date,
    _fmt_datetime_vn,
    _fmt_decimal,
    _fmt_rate_with_sample,
)
from app.modules.reports.exporters.pdf_charts import (
    _build_cohort_comparison_chart,
    _build_funnel_chart,
    _build_score_distribution_chart,
    _p,
    _pdf_styles,
    _styled_table,
)
from app.modules.reports.schemas import AiScreeningReportOut, FunnelReportOut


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
