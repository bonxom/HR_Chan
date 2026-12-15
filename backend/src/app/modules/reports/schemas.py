"""Pydantic contracts for HR recruitment reports and exports."""

from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer, model_validator

SMALL_SAMPLE_THRESHOLD = 10
TWO_DP = Decimal("0.01")


def _serialize_decimal_2dp(value: Decimal) -> str:
    return format(value.quantize(TWO_DP, rounding=ROUND_HALF_UP), ".2f")


DecimalStr = Annotated[
    Decimal,
    PlainSerializer(_serialize_decimal_2dp, return_type=str, when_used="json"),
]

ReportType = Literal["ai-screening", "funnel", "probation"]
ExportFormat = Literal["xlsx", "pdf"]
BreakdownGroupBy = Literal["job", "criteria_version"]
RecommendationCohortKey = Literal[
    "INVITE_RECOMMENDED",
    "CONSIDER",
    "LOW_SCORE",
    "REVIEW_REQUIRED",
    "UNSCORED",
]
FunnelStageKey = Literal["SUBMITTED", "INVITED", "ATTENDED", "PASSED"]


class ReportModel(BaseModel):
    model_config = ConfigDict(frozen=True)


class RateSampleOut(ReportModel):
    sample_count: int = Field(ge=0)
    is_small_sample: bool = False

    @model_validator(mode="after")
    def _derive_small_sample(self) -> "RateSampleOut":
        expected = 0 < self.sample_count < SMALL_SAMPLE_THRESHOLD
        if self.is_small_sample != expected:
            object.__setattr__(self, "is_small_sample", expected)
        return self


def rate_sample(sample_count: int) -> RateSampleOut:
    return RateSampleOut(
        sample_count=sample_count,
        is_small_sample=0 < sample_count < SMALL_SAMPLE_THRESHOLD,
    )


class DepartmentOptionOut(ReportModel):
    id: int
    name: str


class CriteriaVersionOptionOut(ReportModel):
    id: int
    version_no: int
    job_threshold: DecimalStr


class JobOptionOut(ReportModel):
    id: int
    title: str
    department_id: int
    department_name: str
    status: str
    criteria_versions: list[CriteriaVersionOptionOut]


class ReportFiltersOut(ReportModel):
    default_from_date: date
    default_to_date: date
    departments: list[DepartmentOptionOut]
    jobs: list[JobOptionOut]


class AiScreeningFiltersOut(ReportModel):
    from_date: date
    to_date: date
    department_id: int | None
    department_name: str | None
    job_id: int | None
    job_title: str | None
    criteria_set_id: int | None
    criteria_version_no: int | None
    group_by: BreakdownGroupBy


class AiScreeningSummaryOut(ReportModel):
    total_applications: int
    processed_count: int
    scored_count: int
    needs_review_count: int
    failed_count: int
    pending_count: int
    unscored_rate: DecimalStr | None
    scored_with_total_count: int
    avg_score: DecimalStr | None
    median_score: DecimalStr | None
    ai_hr_agreement_count: int
    ai_hr_agreement_sample_count: int
    ai_hr_agreement_rate: DecimalStr | None
    invite_recommended_hr_invite_rate: DecimalStr | None
    low_score_hr_override_rate: DecimalStr | None
    invite_recommended_interview_pass_rate: DecimalStr | None
    avg_submit_to_scored_hours: DecimalStr | None
    avg_submit_to_invite_hours: DecimalStr | None
    is_small_sample: bool
    rate_samples: dict[str, RateSampleOut]


class ScoreBucketOut(ReportModel):
    label: str
    min_score: int
    max_score: int
    count: int
    percentage: DecimalStr | None
    rate_samples: dict[str, RateSampleOut]


class RecommendationCohortOut(ReportModel):
    recommendation: RecommendationCohortKey
    total_count: int
    share_pct: DecimalStr | None
    is_small_sample: bool
    hr_invited_count: int
    hr_rejected_count: int
    hr_pending_count: int
    hr_decided_count: int
    hr_invite_rate: DecimalStr | None
    interview_attended_count: int
    interview_passed_count: int
    interview_failed_count: int
    interview_no_show_count: int
    interview_outcome_unknown_count: int
    interview_pass_rate: DecimalStr | None
    rate_samples: dict[str, RateSampleOut]


class AiScreeningBreakdownRowOut(ReportModel):
    job_id: int
    job_title: str
    department_name: str
    criteria_set_id: int | None
    criteria_version_no: int | None
    job_threshold: DecimalStr | None
    total_applications: int
    scored_count: int
    unscored_rate: DecimalStr | None
    avg_score: DecimalStr | None
    ai_hr_agreement_rate: DecimalStr | None
    low_score_hr_override_rate: DecimalStr | None
    interview_pass_rate: DecimalStr | None
    is_small_sample: bool
    rate_samples: dict[str, RateSampleOut]


class AiScreeningReportOut(ReportModel):
    as_of: datetime
    filters: AiScreeningFiltersOut
    summary: AiScreeningSummaryOut
    score_distribution: list[ScoreBucketOut]
    recommendation_cohorts: list[RecommendationCohortOut]
    breakdown: list[AiScreeningBreakdownRowOut]


class FunnelFiltersOut(ReportModel):
    from_date: date
    to_date: date
    department_id: int | None
    department_name: str | None
    job_id: int | None
    job_title: str | None


class FunnelSummaryOut(ReportModel):
    total_applications: int
    invited_count: int
    attended_count: int
    passed_count: int
    avg_submit_to_invite_hours: DecimalStr | None
    is_small_sample: bool
    probation_stage_available: bool = False


class FunnelStageOut(ReportModel):
    key: FunnelStageKey
    count: int
    conversion_from_previous_pct: DecimalStr | None
    conversion_from_submitted_pct: DecimalStr | None
    rate_samples: dict[str, RateSampleOut]


class FunnelDropoffsOut(ReportModel):
    pending_review_count: int
    rejected_at_screening_count: int
    returned_to_review_count: int
    rejected_after_invitation_count: int
    awaiting_interview_or_result_count: int
    candidate_declined_count: int
    candidate_no_response_count: int
    interview_no_show_count: int
    interview_failed_count: int
    interview_outcome_unknown_count: int


class FunnelJobBreakdownRowOut(ReportModel):
    job_id: int
    job_title: str
    department_name: str
    submitted_count: int
    invited_count: int
    attended_count: int
    passed_count: int
    invite_rate: DecimalStr | None
    interview_pass_rate: DecimalStr | None
    overall_pass_rate: DecimalStr | None
    rate_samples: dict[str, RateSampleOut]


class FunnelReportOut(ReportModel):
    as_of: datetime
    filters: FunnelFiltersOut
    summary: FunnelSummaryOut
    stages: list[FunnelStageOut]
    dropoffs: FunnelDropoffsOut
    by_job: list[FunnelJobBreakdownRowOut]


# ---- Probation effectiveness (UC1.14, round D2) -----------------------------------------


class ProbationFiltersOut(FunnelFiltersOut):
    """Cohort = probations whose end date (UTC+7 calendar date) is within the range."""


class ProbationSummaryOut(ReportModel):
    total_probations: int
    ongoing_count: int
    passed_count: int
    failed_count: int
    overdue_unconcluded_count: int
    pass_rate: DecimalStr | None
    pass_rate_sample: RateSampleOut
    avg_duration_days: DecimalStr | None


class ProbationTaskStatsOut(ReportModel):
    total_tasks: int
    avg_tasks_per_probation: DecimalStr | None
    submitted_count: int
    on_time_count: int
    late_count: int
    not_submitted_count: int
    passed_count: int
    failed_count: int
    on_time_rate: DecimalStr | None
    on_time_sample: RateSampleOut
    task_pass_rate: DecimalStr | None
    task_pass_sample: RateSampleOut


class ProbationDepartmentRowOut(ReportModel):
    department_id: int
    department_name: str
    total_probations: int
    passed_count: int
    failed_count: int
    pass_rate: DecimalStr | None
    pass_rate_sample: RateSampleOut
    task_pass_rate: DecimalStr | None
    task_pass_sample: RateSampleOut


class ProbationReportOut(ReportModel):
    as_of: datetime
    filters: ProbationFiltersOut
    summary: ProbationSummaryOut
    tasks: ProbationTaskStatsOut
    by_department: list[ProbationDepartmentRowOut]
