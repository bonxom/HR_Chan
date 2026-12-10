"""Pure calculation engine for HR AI screening and recruitment funnel reports."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from app.core.exceptions import AppError
from app.core.interview_scheduler import COMPANY_TZ
from app.core.response_links import LinkOutcome
from app.modules.applications.models import AiScoreStatus, ApplicationStatus
from app.modules.applications.screening_contracts import Recommendation
from app.modules.interviews.models import PassFail
from app.modules.reports.schemas import (
    SMALL_SAMPLE_THRESHOLD,
    TWO_DP,
    AiScreeningBreakdownRowOut,
    AiScreeningFiltersOut,
    AiScreeningReportOut,
    AiScreeningSummaryOut,
    FunnelDropoffsOut,
    FunnelFiltersOut,
    FunnelJobBreakdownRowOut,
    FunnelReportOut,
    FunnelStageOut,
    FunnelSummaryOut,
    RecommendationCohortKey,
    RecommendationCohortOut,
    ScoreBucketOut,
    rate_sample,
)

MAX_DATE_RANGE_DAYS = 366
DEFAULT_DATE_RANGE_DAYS = 30
MICROSECONDS_PER_HOUR = Decimal(3_600_000_000)

HR_INVITED_STATUSES = frozenset(
    {
        ApplicationStatus.INTERVIEW_INVITED,
        ApplicationStatus.INTERVIEW_CONFIRMED,
        ApplicationStatus.INTERVIEW_DECLINED,
        ApplicationStatus.AWAITING_INTERVIEW_RESULT,
        ApplicationStatus.INTERVIEW_PASSED,
        ApplicationStatus.INTERVIEW_FAILED,
        ApplicationStatus.AWAITING_ACCOUNT,
        ApplicationStatus.ON_PROBATION,
        ApplicationStatus.PROBATION_DECLINED,
        ApplicationStatus.PROBATION_PASSED,
        ApplicationStatus.PROBATION_FAILED,
    }
)

HR_PENDING_STATUSES = frozenset(
    {
        ApplicationStatus.SCORING,
        ApplicationStatus.PENDING_HR_REVIEW,
    }
)

PASSED_FALLBACK_STATUSES = frozenset(
    {
        ApplicationStatus.INTERVIEW_PASSED,
        ApplicationStatus.AWAITING_ACCOUNT,
        ApplicationStatus.ON_PROBATION,
        ApplicationStatus.PROBATION_DECLINED,
        ApplicationStatus.PROBATION_PASSED,
        ApplicationStatus.PROBATION_FAILED,
    }
)

AWAITING_INTERVIEW_STATUSES = frozenset(
    {
        ApplicationStatus.INTERVIEW_INVITED,
        ApplicationStatus.INTERVIEW_CONFIRMED,
        ApplicationStatus.AWAITING_INTERVIEW_RESULT,
    }
)

COHORT_ORDER: tuple[RecommendationCohortKey, ...] = (
    "INVITE_RECOMMENDED",
    "CONSIDER",
    "LOW_SCORE",
    "REVIEW_REQUIRED",
    "UNSCORED",
)

SCORE_BUCKETS: tuple[tuple[str, int, int, Decimal, Decimal, bool], ...] = (
    ("0-19", 0, 19, Decimal("0"), Decimal("20"), False),
    ("20-39", 20, 39, Decimal("20"), Decimal("40"), False),
    ("40-59", 40, 59, Decimal("40"), Decimal("60"), False),
    ("60-79", 60, 79, Decimal("60"), Decimal("80"), False),
    ("80-100", 80, 100, Decimal("80"), Decimal("100"), True),
)

HrDecision = Literal["invited", "rejected", "pending"]
InterviewOutcome = Literal["PASSED", "FAILED", "NO_SHOW", "UNKNOWN"] | None


@dataclass(frozen=True)
class NormalizedApplicationRow:
    """One non-PII normalized row per cohort application."""

    application_id: int
    job_id: int
    job_title: str
    department_id: int
    department_name: str
    criteria_set_id: int | None
    criteria_version_no: int | None
    job_threshold: Decimal | None
    submitted_at: datetime
    status: ApplicationStatus
    ai_status: AiScoreStatus
    ai_total_score: Decimal | None
    ai_recommendation: Recommendation | None
    ai_scored_at: datetime | None
    has_any_interview: bool
    first_interview_created_at: datetime | None
    latest_interview_is_expiry_decline: bool
    latest_confirm_link_outcome: LinkOutcome | None
    latest_result: PassFail | None
    latest_result_no_show: bool | None


def _quantize(value: Decimal) -> Decimal:
    return value.quantize(TWO_DP, rounding=ROUND_HALF_UP)


def _pct(numerator: int, denominator: int) -> Decimal | None:
    if denominator <= 0:
        return None
    return _quantize((Decimal(numerator) * Decimal(100)) / Decimal(denominator))


def _is_small_sample(count: int) -> bool:
    return 0 < count < SMALL_SAMPLE_THRESHOLD


def _avg_decimal(values: list[Decimal]) -> Decimal | None:
    if not values:
        return None
    return _quantize(sum(values, Decimal(0)) / Decimal(len(values)))


def _median_decimal(values: list[Decimal]) -> Decimal | None:
    if not values:
        return None
    ordered = sorted(values)
    n = len(ordered)
    mid = n // 2
    if n % 2 == 1:
        return _quantize(ordered[mid])
    return _quantize((ordered[mid - 1] + ordered[mid]) / Decimal(2))


def _avg_hours(pairs: list[tuple[datetime, datetime]]) -> Decimal | None:
    valid_us: list[int] = []
    for start, end in pairs:
        delta = end - start
        if delta >= timedelta(0):
            valid_us.append(delta // timedelta(microseconds=1))
    if not valid_us:
        return None
    total_us = Decimal(sum(valid_us))
    return _quantize(total_us / (MICROSECONDS_PER_HOUR * Decimal(len(valid_us))))


def default_date_bounds(now_utc: datetime) -> tuple[date, date]:
    today_local = now_utc.astimezone(COMPANY_TZ).date()
    return today_local - timedelta(days=DEFAULT_DATE_RANGE_DAYS - 1), today_local


def resolve_date_window(
    from_date: date | None,
    to_date: date | None,
    now_utc: datetime,
) -> tuple[date, date, datetime, datetime]:
    """Validate UTC+7 calendar dates and map them to a half-open UTC timestamp interval."""
    if from_date is None and to_date is None:
        resolved_from, resolved_to = default_date_bounds(now_utc)
    elif from_date is None or to_date is None:
        raise AppError(
            "Vui lòng cung cấp cả ngày bắt đầu và ngày kết thúc",
            status_code=422,
            code="invalid_date_range",
        )
    else:
        resolved_from, resolved_to = from_date, to_date

    if resolved_from > resolved_to:
        raise AppError(
            "Ngày bắt đầu không được lớn hơn ngày kết thúc",
            status_code=422,
            code="invalid_date_range",
        )

    inclusive_days = (resolved_to - resolved_from).days + 1
    if inclusive_days > MAX_DATE_RANGE_DAYS:
        raise AppError(
            "Khoảng thời gian báo cáo tối đa là 366 ngày",
            status_code=422,
            code="date_range_too_long",
        )

    start_utc = datetime.combine(resolved_from, time.min, tzinfo=COMPANY_TZ).astimezone(UTC)
    end_utc = datetime.combine(
        resolved_to + timedelta(days=1), time.min, tzinfo=COMPANY_TZ
    ).astimezone(UTC)
    return resolved_from, resolved_to, start_utc, end_utc


def _hr_decision(row: NormalizedApplicationRow) -> HrDecision:
    if row.status in HR_INVITED_STATUSES:
        return "invited"
    if row.status is ApplicationStatus.REJECTED:
        return "rejected"
    return "pending"


def _ever_invited(row: NormalizedApplicationRow) -> bool:
    return (
        row.has_any_interview
        or row.status in HR_INVITED_STATUSES
        or row.latest_result_no_show is not None
    )


def _interview_outcome(row: NormalizedApplicationRow) -> InterviewOutcome:
    if row.latest_result_no_show is True:
        return "NO_SHOW"
    if row.latest_result_no_show is False:
        if row.latest_result is PassFail.PASS:
            return "PASSED"
        if row.latest_result is PassFail.FAIL:
            return "FAILED"
    if row.status in PASSED_FALLBACK_STATUSES:
        return "PASSED"
    if row.status is ApplicationStatus.INTERVIEW_FAILED:
        return "UNKNOWN"
    return None


def _recommendation_cohort(row: NormalizedApplicationRow) -> RecommendationCohortKey | None:
    if row.ai_status is AiScoreStatus.PENDING:
        return None
    if row.ai_status is AiScoreStatus.SCORED and row.ai_recommendation is not None:
        return row.ai_recommendation.value  # type: ignore[return-value]
    return "UNSCORED"


def _dropoff_bucket(row: NormalizedApplicationRow) -> str | None:
    outcome = _interview_outcome(row)
    if outcome == "PASSED":
        return None
    if outcome == "FAILED":
        return "interview_failed_count"
    if outcome == "NO_SHOW":
        return "interview_no_show_count"
    if outcome == "UNKNOWN":
        return "interview_outcome_unknown_count"

    invited = _ever_invited(row)
    if row.status in HR_PENDING_STATUSES:
        return "returned_to_review_count" if invited else "pending_review_count"
    if row.status is ApplicationStatus.REJECTED:
        return "rejected_after_invitation_count" if invited else "rejected_at_screening_count"
    if row.status is ApplicationStatus.INTERVIEW_DECLINED:
        if row.latest_confirm_link_outcome is LinkOutcome.EXPIRED or (
            row.latest_confirm_link_outcome is None and row.latest_interview_is_expiry_decline
        ):
            return "candidate_no_response_count"
        return "candidate_declined_count"
    if row.status in AWAITING_INTERVIEW_STATUSES:
        return "awaiting_interview_or_result_count"
    return "pending_review_count"


def _build_cohort_metrics(
    rows: list[NormalizedApplicationRow],
    processed_count: int,
) -> list[RecommendationCohortOut]:
    grouped: dict[RecommendationCohortKey, list[NormalizedApplicationRow]] = {
        key: [] for key in COHORT_ORDER
    }
    for row in rows:
        key = _recommendation_cohort(row)
        if key is not None:
            grouped[key].append(row)

    cohorts: list[RecommendationCohortOut] = []
    for key in COHORT_ORDER:
        items = grouped[key]
        total = len(items)
        hr_invited = 0
        hr_rejected = 0
        hr_pending = 0
        iv_passed = 0
        iv_failed = 0
        iv_no_show = 0
        iv_unknown = 0

        for item in items:
            decision = _hr_decision(item)
            if decision == "invited":
                hr_invited += 1
            elif decision == "rejected":
                hr_rejected += 1
            else:
                hr_pending += 1

            outcome = _interview_outcome(item)
            if outcome == "PASSED":
                iv_passed += 1
            elif outcome == "FAILED":
                iv_failed += 1
            elif outcome == "NO_SHOW":
                iv_no_show += 1
            elif outcome == "UNKNOWN":
                iv_unknown += 1

        hr_decided = hr_invited + hr_rejected
        iv_attended = iv_passed + iv_failed
        cohorts.append(
            RecommendationCohortOut(
                recommendation=key,
                total_count=total,
                share_pct=_pct(total, processed_count),
                is_small_sample=_is_small_sample(total),
                hr_invited_count=hr_invited,
                hr_rejected_count=hr_rejected,
                hr_pending_count=hr_pending,
                hr_decided_count=hr_decided,
                hr_invite_rate=_pct(hr_invited, hr_decided),
                interview_attended_count=iv_attended,
                interview_passed_count=iv_passed,
                interview_failed_count=iv_failed,
                interview_no_show_count=iv_no_show,
                interview_outcome_unknown_count=iv_unknown,
                interview_pass_rate=_pct(iv_passed, iv_attended),
                rate_samples={
                    "share_pct": rate_sample(processed_count),
                    "hr_invite_rate": rate_sample(hr_decided),
                    "interview_pass_rate": rate_sample(iv_attended),
                },
            )
        )
    return cohorts


def _build_breakdown_row(
    items: list[NormalizedApplicationRow],
    *,
    include_criteria: bool,
) -> AiScreeningBreakdownRowOut:
    first = items[0]
    total = len(items)
    pending = sum(1 for r in items if r.ai_status is AiScoreStatus.PENDING)
    processed = total - pending
    scored = sum(1 for r in items if r.ai_status is AiScoreStatus.SCORED)
    unscored = sum(
        1 for r in items if r.ai_status in (AiScoreStatus.NEEDS_REVIEW, AiScoreStatus.FAILED)
    )
    scores = [
        r.ai_total_score
        for r in items
        if r.ai_status is AiScoreStatus.SCORED and r.ai_total_score is not None
    ]

    cohorts = {c.recommendation: c for c in _build_cohort_metrics(items, processed)}
    inv = cohorts["INVITE_RECOMMENDED"]
    low = cohorts["LOW_SCORE"]
    agreement_count = inv.hr_invited_count + low.hr_rejected_count
    agreement_sample = inv.hr_decided_count + low.hr_decided_count

    passed = 0
    failed = 0
    for item in items:
        outcome = _interview_outcome(item)
        if outcome == "PASSED":
            passed += 1
        elif outcome == "FAILED":
            failed += 1
    attended = passed + failed

    return AiScreeningBreakdownRowOut(
        job_id=first.job_id,
        job_title=first.job_title,
        department_name=first.department_name,
        criteria_set_id=first.criteria_set_id if include_criteria else None,
        criteria_version_no=first.criteria_version_no if include_criteria else None,
        job_threshold=first.job_threshold if include_criteria else None,
        total_applications=total,
        scored_count=scored,
        unscored_rate=_pct(unscored, processed),
        avg_score=_avg_decimal(scores),
        ai_hr_agreement_rate=_pct(agreement_count, agreement_sample),
        low_score_hr_override_rate=_pct(low.hr_invited_count, low.hr_decided_count),
        interview_pass_rate=_pct(passed, attended),
        is_small_sample=_is_small_sample(total),
        rate_samples={
            "unscored_rate": rate_sample(processed),
            "ai_hr_agreement_rate": rate_sample(agreement_sample),
            "low_score_hr_override_rate": rate_sample(low.hr_decided_count),
            "interview_pass_rate": rate_sample(attended),
        },
    )


def build_ai_screening_report(
    rows: list[NormalizedApplicationRow],
    *,
    filters: AiScreeningFiltersOut,
    as_of: datetime,
) -> AiScreeningReportOut:
    """Aggregate normalized application rows into an AI screening effectiveness report."""
    total = len(rows)
    scored_count = sum(1 for r in rows if r.ai_status is AiScoreStatus.SCORED)
    needs_review_count = sum(1 for r in rows if r.ai_status is AiScoreStatus.NEEDS_REVIEW)
    failed_count = sum(1 for r in rows if r.ai_status is AiScoreStatus.FAILED)
    pending_count = sum(1 for r in rows if r.ai_status is AiScoreStatus.PENDING)
    processed_count = total - pending_count
    unscored_count = needs_review_count + failed_count

    scores = [
        r.ai_total_score
        for r in rows
        if r.ai_status is AiScoreStatus.SCORED and r.ai_total_score is not None
    ]
    scored_with_total = len(scores)

    score_distribution: list[ScoreBucketOut] = []
    for label, min_s, max_s, lo, hi, inclusive_hi in SCORE_BUCKETS:
        if inclusive_hi:
            bucket_count = sum(1 for s in scores if lo <= s <= hi)
        else:
            bucket_count = sum(1 for s in scores if lo <= s < hi)
        score_distribution.append(
            ScoreBucketOut(
                label=label,
                min_score=min_s,
                max_score=max_s,
                count=bucket_count,
                percentage=_pct(bucket_count, scored_with_total),
                rate_samples={"percentage": rate_sample(scored_with_total)},
            )
        )

    cohorts = _build_cohort_metrics(rows, processed_count)
    cohort_map = {c.recommendation: c for c in cohorts}
    inv_cohort = cohort_map["INVITE_RECOMMENDED"]
    low_cohort = cohort_map["LOW_SCORE"]

    agreement_count = inv_cohort.hr_invited_count + low_cohort.hr_rejected_count
    agreement_sample = inv_cohort.hr_decided_count + low_cohort.hr_decided_count

    scored_pairs = [
        (r.submitted_at, r.ai_scored_at)
        for r in rows
        if r.ai_status is AiScoreStatus.SCORED and r.ai_scored_at is not None
    ]
    invite_pairs = [
        (r.submitted_at, r.first_interview_created_at)
        for r in rows
        if _ever_invited(r) and r.first_interview_created_at is not None
    ]

    summary = AiScreeningSummaryOut(
        total_applications=total,
        processed_count=processed_count,
        scored_count=scored_count,
        needs_review_count=needs_review_count,
        failed_count=failed_count,
        pending_count=pending_count,
        unscored_rate=_pct(unscored_count, processed_count),
        scored_with_total_count=scored_with_total,
        avg_score=_avg_decimal(scores),
        median_score=_median_decimal(scores),
        ai_hr_agreement_count=agreement_count,
        ai_hr_agreement_sample_count=agreement_sample,
        ai_hr_agreement_rate=_pct(agreement_count, agreement_sample),
        invite_recommended_hr_invite_rate=inv_cohort.hr_invite_rate,
        low_score_hr_override_rate=low_cohort.hr_invite_rate,
        invite_recommended_interview_pass_rate=inv_cohort.interview_pass_rate,
        avg_submit_to_scored_hours=_avg_hours(scored_pairs),
        avg_submit_to_invite_hours=_avg_hours(invite_pairs),
        is_small_sample=_is_small_sample(total),
        rate_samples={
            "unscored_rate": rate_sample(processed_count),
            "ai_hr_agreement_rate": rate_sample(agreement_sample),
            "invite_recommended_hr_invite_rate": rate_sample(inv_cohort.hr_decided_count),
            "low_score_hr_override_rate": rate_sample(low_cohort.hr_decided_count),
            "invite_recommended_interview_pass_rate": rate_sample(
                inv_cohort.interview_attended_count
            ),
        },
    )

    if filters.group_by == "criteria_version":
        groups_cv: dict[tuple[int, int | None], list[NormalizedApplicationRow]] = defaultdict(list)
        for r in rows:
            groups_cv[(r.job_id, r.criteria_set_id)].append(r)
        breakdown = [
            _build_breakdown_row(items, include_criteria=True) for items in groups_cv.values()
        ]
        breakdown.sort(
            key=lambda row: (
                -row.total_applications,
                row.criteria_version_no is None,
                -(row.criteria_version_no or 0),
                row.job_id,
            )
        )
    else:
        groups_job: dict[int, list[NormalizedApplicationRow]] = defaultdict(list)
        for r in rows:
            groups_job[r.job_id].append(r)
        breakdown = [
            _build_breakdown_row(items, include_criteria=False) for items in groups_job.values()
        ]
        breakdown.sort(key=lambda row: (-row.total_applications, row.job_id))

    return AiScreeningReportOut(
        as_of=as_of,
        filters=filters,
        summary=summary,
        score_distribution=score_distribution,
        recommendation_cohorts=cohorts,
        breakdown=breakdown,
    )


def build_funnel_report(
    rows: list[NormalizedApplicationRow],
    *,
    filters: FunnelFiltersOut,
    as_of: datetime,
) -> FunnelReportOut:
    """Aggregate normalized application rows into a recruitment funnel report."""
    total = len(rows)
    invited_count = 0
    attended_count = 0
    passed_count = 0
    dropoff_counts: dict[str, int] = {
        "pending_review_count": 0,
        "rejected_at_screening_count": 0,
        "returned_to_review_count": 0,
        "rejected_after_invitation_count": 0,
        "awaiting_interview_or_result_count": 0,
        "candidate_declined_count": 0,
        "candidate_no_response_count": 0,
        "interview_no_show_count": 0,
        "interview_failed_count": 0,
        "interview_outcome_unknown_count": 0,
    }
    invite_pairs: list[tuple[datetime, datetime]] = []
    by_job_groups: dict[int, list[NormalizedApplicationRow]] = defaultdict(list)

    for row in rows:
        by_job_groups[row.job_id].append(row)
        if _ever_invited(row):
            invited_count += 1
            if row.first_interview_created_at is not None:
                invite_pairs.append((row.submitted_at, row.first_interview_created_at))

        outcome = _interview_outcome(row)
        if outcome == "PASSED":
            attended_count += 1
            passed_count += 1
        elif outcome == "FAILED":
            attended_count += 1

        bucket = _dropoff_bucket(row)
        if bucket is not None:
            dropoff_counts[bucket] += 1

    stages = [
        FunnelStageOut(
            key="SUBMITTED",
            count=total,
            conversion_from_previous_pct=_pct(total, total),
            conversion_from_submitted_pct=_pct(total, total),
            rate_samples={
                "conversion_from_previous_pct": rate_sample(total),
                "conversion_from_submitted_pct": rate_sample(total),
            },
        ),
        FunnelStageOut(
            key="INVITED",
            count=invited_count,
            conversion_from_previous_pct=_pct(invited_count, total),
            conversion_from_submitted_pct=_pct(invited_count, total),
            rate_samples={
                "conversion_from_previous_pct": rate_sample(total),
                "conversion_from_submitted_pct": rate_sample(total),
            },
        ),
        FunnelStageOut(
            key="ATTENDED",
            count=attended_count,
            conversion_from_previous_pct=_pct(attended_count, invited_count),
            conversion_from_submitted_pct=_pct(attended_count, total),
            rate_samples={
                "conversion_from_previous_pct": rate_sample(invited_count),
                "conversion_from_submitted_pct": rate_sample(total),
            },
        ),
        FunnelStageOut(
            key="PASSED",
            count=passed_count,
            conversion_from_previous_pct=_pct(passed_count, attended_count),
            conversion_from_submitted_pct=_pct(passed_count, total),
            rate_samples={
                "conversion_from_previous_pct": rate_sample(attended_count),
                "conversion_from_submitted_pct": rate_sample(total),
            },
        ),
    ]

    by_job: list[FunnelJobBreakdownRowOut] = []
    for items in by_job_groups.values():
        first = items[0]
        j_submitted = len(items)
        j_invited = sum(1 for r in items if _ever_invited(r))
        j_passed = sum(1 for r in items if _interview_outcome(r) == "PASSED")
        j_failed = sum(1 for r in items if _interview_outcome(r) == "FAILED")
        j_attended = j_passed + j_failed
        by_job.append(
            FunnelJobBreakdownRowOut(
                job_id=first.job_id,
                job_title=first.job_title,
                department_name=first.department_name,
                submitted_count=j_submitted,
                invited_count=j_invited,
                attended_count=j_attended,
                passed_count=j_passed,
                invite_rate=_pct(j_invited, j_submitted),
                interview_pass_rate=_pct(j_passed, j_attended),
                overall_pass_rate=_pct(j_passed, j_submitted),
                rate_samples={
                    "invite_rate": rate_sample(j_submitted),
                    "interview_pass_rate": rate_sample(j_attended),
                    "overall_pass_rate": rate_sample(j_submitted),
                },
            )
        )
    by_job.sort(key=lambda row: (-row.submitted_count, row.job_id))

    return FunnelReportOut(
        as_of=as_of,
        filters=filters,
        summary=FunnelSummaryOut(
            total_applications=total,
            invited_count=invited_count,
            attended_count=attended_count,
            passed_count=passed_count,
            avg_submit_to_invite_hours=_avg_hours(invite_pairs),
            is_small_sample=_is_small_sample(total),
            probation_stage_available=False,
        ),
        stages=stages,
        dropoffs=FunnelDropoffsOut(**dropoff_counts),
        by_job=by_job,
    )
