"""PDF styles, table helper and charts for report exporters."""

from xml.sax.saxutils import escape as xml_escape

from reportlab.graphics.charts.barcharts import HorizontalBarChart, VerticalBarChart
from reportlab.graphics.charts.legends import Legend
from reportlab.graphics.shapes import Drawing, String
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import Paragraph, Table, TableStyle

from app.modules.reports.exporters.common import (
    _FONT_BOLD,
    _FONT_REGULAR,
    _RECOMMENDATION_LABELS,
    _STAGE_LABELS,
)
from app.modules.reports.schemas import AiScreeningReportOut, FunnelReportOut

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
