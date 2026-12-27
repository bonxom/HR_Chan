"""Pure Excel (.xlsx) and PDF (.pdf) exporters for HR recruitment and probation reports."""

from app.modules.reports.exporters.common import (
    _FONT_BOLD,
    _FONT_REGULAR,
    _RECOMMENDATION_LABELS,
    _STAGE_LABELS,
    ExportMetadata,
    _autofit_columns,
    _ensure_pdf_fonts,
    _fmt_date,
    _fmt_datetime_vn,
    _fmt_decimal,
    _fmt_rate_with_sample,
    _fmt_sample_note,
    _needs_quote_prefix,
    _workbook_to_bytes,
    _write_metadata_block,
    _write_number_cell,
    _write_table_header,
    _write_text_cell,
)
from app.modules.reports.exporters.pdf import render_ai_screening_pdf, render_funnel_pdf
from app.modules.reports.exporters.pdf_charts import (
    _build_cohort_comparison_chart,
    _build_funnel_chart,
    _build_score_distribution_chart,
    _p,
    _pdf_styles,
    _styled_table,
)
from app.modules.reports.exporters.probation import render_probation_pdf, render_probation_xlsx
from app.modules.reports.exporters.xlsx import render_ai_screening_xlsx
from app.modules.reports.exporters.xlsx_funnel import render_funnel_xlsx

__all__ = [
    "ExportMetadata",
    "_FONT_BOLD",
    "_FONT_REGULAR",
    "_RECOMMENDATION_LABELS",
    "_STAGE_LABELS",
    "render_ai_screening_pdf",
    "render_ai_screening_xlsx",
    "render_funnel_pdf",
    "render_funnel_xlsx",
    "render_probation_pdf",
    "render_probation_xlsx",
    "_autofit_columns",
    "_build_cohort_comparison_chart",
    "_build_funnel_chart",
    "_build_score_distribution_chart",
    "_ensure_pdf_fonts",
    "_fmt_date",
    "_fmt_datetime_vn",
    "_fmt_decimal",
    "_fmt_rate_with_sample",
    "_fmt_sample_note",
    "_needs_quote_prefix",
    "_p",
    "_pdf_styles",
    "_styled_table",
    "_workbook_to_bytes",
    "_write_metadata_block",
    "_write_number_cell",
    "_write_table_header",
    "_write_text_cell",
]
