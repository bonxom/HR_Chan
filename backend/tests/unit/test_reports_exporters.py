"""Unit tests for Excel (.xlsx) and PDF (.pdf) report exporters."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from io import BytesIO
from zipfile import ZipFile

import openpyxl
from pypdf import PdfReader

from app.modules.applications.models import AiScoreStatus, ApplicationStatus
from app.modules.applications.screening_contracts import Recommendation
from app.modules.interviews.models import PassFail
from app.modules.reports.calculations import (
    NormalizedApplicationRow,
    build_ai_screening_report,
    build_funnel_report,
)
from app.modules.reports.exporters import (
    ExportMetadata,
    render_ai_screening_pdf,
    render_ai_screening_xlsx,
    render_funnel_pdf,
    render_funnel_xlsx,
)
from app.modules.reports.schemas import AiScreeningFiltersOut, FunnelFiltersOut

AS_OF = datetime(2026, 12, 10, 10, 30, tzinfo=UTC)
EXPORTED_AT = datetime(2026, 12, 10, 10, 35, tzinfo=UTC)


def _sample_rows(*, include_formula_payloads: bool = False) -> list[NormalizedApplicationRow]:
    base = datetime(2026, 12, 1, 2, 0, tzinfo=UTC)
    rows: list[NormalizedApplicationRow] = []

    titles = (
        [
            "=1+1",
            "@SUM(1,1)",
            ' =HYPERLINK("http://x")',
            "\t=1+1",
            "\n=1+1",
            "\r=2+2",
        ]
        if include_formula_payloads
        else ["Backend Engineer"]
    )
    dept_name = "+SUM(1,1)" if include_formula_payloads else "Engineering & Data"

    # Build a 100-application cohort where only 1 PASS exists so we test small rate_sample
    # inside a large cohort, plus 1 INTERVIEW_FAILED with unknown outcome.
    rows.append(
        NormalizedApplicationRow(
            application_id=1,
            job_id=10,
            job_title=titles[0],
            department_id=1,
            department_name=dept_name,
            criteria_set_id=101,
            criteria_version_no=2,
            job_threshold=Decimal("75.00"),
            submitted_at=base,
            status=ApplicationStatus.INTERVIEW_PASSED,
            ai_status=AiScoreStatus.SCORED,
            ai_total_score=Decimal("88.50"),
            ai_recommendation=Recommendation.INVITE_RECOMMENDED,
            ai_scored_at=base + timedelta(hours=3),
            has_any_interview=True,
            first_interview_created_at=base + timedelta(hours=18),
            latest_interview_is_expiry_decline=False,
            latest_confirm_link_outcome=None,
            latest_result=PassFail.PASS,
            latest_result_no_show=False,
        )
    )
    # Row 2: unknown interview outcome (INTERVIEW_FAILED without InterviewResult)
    rows.append(
        NormalizedApplicationRow(
            application_id=2,
            job_id=10,
            job_title=titles[0],
            department_id=1,
            department_name=dept_name,
            criteria_set_id=101,
            criteria_version_no=2,
            job_threshold=Decimal("75.00"),
            submitted_at=base,
            status=ApplicationStatus.INTERVIEW_FAILED,
            ai_status=AiScoreStatus.SCORED,
            ai_total_score=Decimal("65.00"),
            ai_recommendation=Recommendation.CONSIDER,
            ai_scored_at=base + timedelta(hours=2),
            has_any_interview=True,
            first_interview_created_at=base + timedelta(hours=12),
            latest_interview_is_expiry_decline=False,
            latest_confirm_link_outcome=None,
            latest_result=None,
            latest_result_no_show=None,
        )
    )
    # Remaining 98 rows across extra titles (if testing formula injection)
    for idx in range(3, 101):
        title_idx = (idx - 3) % len(titles)
        rows.append(
            NormalizedApplicationRow(
                application_id=idx,
                job_id=10 + title_idx,
                job_title=titles[title_idx],
                department_id=1,
                department_name=dept_name,
                criteria_set_id=101 + title_idx,
                criteria_version_no=1,
                job_threshold=Decimal("70.00"),
                submitted_at=base,
                status=ApplicationStatus.PENDING_HR_REVIEW,
                ai_status=AiScoreStatus.SCORED,
                ai_total_score=Decimal("72.00"),
                ai_recommendation=Recommendation.INVITE_RECOMMENDED,
                ai_scored_at=base + timedelta(hours=1),
                has_any_interview=False,
                first_interview_created_at=None,
                latest_interview_is_expiry_decline=False,
                latest_confirm_link_outcome=None,
                latest_result=None,
                latest_result_no_show=None,
            )
        )
    return rows


def _ai_report(*, include_formula_payloads: bool = False):
    dept_name = "+SUM(1,1)" if include_formula_payloads else "Engineering & Data"
    filters = AiScreeningFiltersOut(
        from_date=date(2026, 11, 11),
        to_date=date(2026, 12, 10),
        department_id=1,
        department_name=dept_name,
        job_id=None,
        job_title=None,
        criteria_set_id=None,
        criteria_version_no=None,
        group_by="job",
    )
    return build_ai_screening_report(
        _sample_rows(include_formula_payloads=include_formula_payloads),
        filters=filters,
        as_of=AS_OF,
    )


def _funnel_report(*, include_formula_payloads: bool = False):
    dept_name = "+SUM(1,1)" if include_formula_payloads else "Engineering & Data"
    filters = FunnelFiltersOut(
        from_date=date(2026, 11, 11),
        to_date=date(2026, 12, 10),
        department_id=1,
        department_name=dept_name,
        job_id=None,
        job_title=None,
    )
    return build_funnel_report(
        _sample_rows(include_formula_payloads=include_formula_payloads),
        filters=filters,
        as_of=AS_OF,
    )


def test_ai_screening_xlsx_structure_metadata_and_formula_safety() -> None:
    report = _ai_report(include_formula_payloads=True)
    meta = ExportMetadata(exporter_name="-1+1", exported_at=EXPORTED_AT)
    data = render_ai_screening_xlsx(report, meta)

    with ZipFile(BytesIO(data)) as zf:
        assert not any("externalLinks" in name for name in zf.namelist())

    wb = openpyxl.load_workbook(BytesIO(data), data_only=False)
    assert wb.sheetnames == [
        "Tổng quan & Phân bố điểm",
        "Hiệu quả theo khuyến nghị AI",
        "Phân rã chi tiết",
    ]

    all_strings: list[str] = []
    string_cells: list[tuple[str, bool]] = []
    numeric_values: list[int | float] = []
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for cell in row:
                assert cell.data_type != "f", f"Unexpected formula cell: {cell.value!r}"
                if isinstance(cell.value, str):
                    all_strings.append(cell.value)
                    string_cells.append((cell.value, bool(cell.quotePrefix)))
                elif isinstance(cell.value, (int, float)) and not isinstance(cell.value, bool):
                    numeric_values.append(cell.value)

    joined = "\n".join(all_strings)
    assert "Báo cáo hiệu quả chấm điểm AI" in joined
    assert "11/11/2026" in joined and "10/12/2026" in joined
    assert "Dữ liệu tính đến" in joined
    assert "17:30" in joined  # AS_OF 10:30 UTC -> 17:30 UTC+7
    assert "17:35" in joined  # EXPORTED_AT 10:35 UTC -> 17:35 UTC+7
    assert "Chưa xác định kết quả PV" in joined
    assert "n = 1" in joined
    assert "mẫu nhỏ" in joined.lower()

    # Exact preservation of dangerous formula-like strings as literal text cells with quotePrefix!
    # Note: XML 1.0 normalizes raw CR (\r) to LF (\n) on parse, so \r=2+2 reads back as \n=2+2.
    for payload in (
        "=1+1",
        "+SUM(1,1)",
        "-1+1",
        "@SUM(1,1)",
        ' =HYPERLINK("http://x")',
        "\t=1+1",
        "\n=1+1",
        "\n=2+2",
    ):
        assert (payload, True) in string_cells, f"Payload not literal+quotePrefix: {payload!r}"

    # Numeric aggregates remain real numbers in Excel.
    assert 100 in numeric_values


def test_funnel_xlsx_structure_metadata_and_formula_safety() -> None:
    report = _funnel_report(include_formula_payloads=True)
    meta = ExportMetadata(exporter_name="-1+1", exported_at=EXPORTED_AT)
    data = render_funnel_xlsx(report, meta)

    with ZipFile(BytesIO(data)) as zf:
        assert not any("externalLinks" in name for name in zf.namelist())

    wb = openpyxl.load_workbook(BytesIO(data), data_only=False)
    assert wb.sheetnames == [
        "Phễu tuyển dụng",
        "Phân rã theo tin tuyển dụng",
    ]

    all_strings: list[str] = []
    numeric_values: list[int | float] = []
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for cell in row:
                assert cell.data_type != "f", f"Unexpected formula cell: {cell.value!r}"
                if isinstance(cell.value, str):
                    all_strings.append(cell.value)
                elif isinstance(cell.value, (int, float)) and not isinstance(cell.value, bool):
                    numeric_values.append(cell.value)

    joined = "\n".join(all_strings)
    assert "Báo cáo phễu tuyển dụng" in joined
    assert "Dữ liệu tính đến" in joined
    assert "Chưa xác định kết quả PV" in joined
    assert "n = 1" in joined
    assert "=1+1" in all_strings
    assert "+SUM(1,1)" in all_strings
    assert "-1+1" in all_strings
    assert 100 in numeric_values


def test_ai_screening_pdf_vietnamese_charts_and_metrics() -> None:
    report = _ai_report()
    meta = ExportMetadata(exporter_name="Nguyễn Thị HR", exported_at=EXPORTED_AT)
    data = render_ai_screening_pdf(report, meta)

    reader = PdfReader(BytesIO(data))
    assert len(reader.pages) >= 1
    full_text = " ".join("\n".join(page.extract_text() or "" for page in reader.pages).split())

    assert "Báo cáo hiệu quả chấm điểm AI" in full_text
    assert "Nguyễn Thị HR" in full_text
    assert "Engineering & Data" in full_text
    assert "Dữ liệu tính đến" in full_text
    assert "17:30" in full_text
    assert "17:35" in full_text
    assert "Chưa xác định kết quả PV" in full_text
    assert "n = 1" in full_text
    assert "100.00%" in full_text

    # Verify vector graphics drawing operations exist (bar charts rendered).
    raw_streams = b"".join(page.get_contents().get_data() for page in reader.pages)
    assert b" re" in raw_streams and (b" f\n" in raw_streams or b" f*" in raw_streams)


def test_funnel_pdf_vietnamese_charts_and_metrics() -> None:
    report = _funnel_report()
    meta = ExportMetadata(exporter_name="Nguyễn Thị HR", exported_at=EXPORTED_AT)
    data = render_funnel_pdf(report, meta)

    reader = PdfReader(BytesIO(data))
    assert len(reader.pages) >= 1
    full_text = " ".join("\n".join(page.extract_text() or "" for page in reader.pages).split())

    assert "Báo cáo phễu tuyển dụng" in full_text
    assert "Nguyễn Thị HR" in full_text
    assert "Dữ liệu tính đến" in full_text
    assert "Chưa xác định kết quả PV" in full_text
    assert "n = 1" in full_text
    assert "100" in full_text

    raw_streams = b"".join(page.get_contents().get_data() for page in reader.pages)
    assert b" re" in raw_streams and (b" f\n" in raw_streams or b" f*" in raw_streams)
