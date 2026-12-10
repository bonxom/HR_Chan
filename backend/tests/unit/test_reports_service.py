"""Unit tests for HR recruitment report schemas and pure calculation engine."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from app.core.exceptions import AppError
from app.core.response_links import LinkOutcome
from app.modules.applications.models import AiScoreStatus, ApplicationStatus
from app.modules.applications.screening_contracts import Recommendation
from app.modules.interviews.models import PassFail
from app.modules.reports.calculations import (
    NormalizedApplicationRow,
    build_ai_screening_report,
    build_funnel_report,
    resolve_date_window,
)
from app.modules.reports.schemas import (
    AiScreeningFiltersOut,
    FunnelFiltersOut,
    RateSampleOut,
)

AS_OF = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)


def make_row(
    application_id: int,
    *,
    job_id: int = 10,
    job_title: str = "Backend Engineer",
    department_id: int = 1,
    department_name: str = "Engineering",
    criteria_set_id: int | None = 100,
    criteria_version_no: int | None = 1,
    job_threshold: Decimal | None = Decimal("70.00"),
    submitted_at: datetime | None = None,
    status: ApplicationStatus = ApplicationStatus.PENDING_HR_REVIEW,
    ai_status: AiScoreStatus = AiScoreStatus.SCORED,
    ai_total_score: Decimal | None = Decimal("75.00"),
    ai_recommendation: Recommendation | None = Recommendation.INVITE_RECOMMENDED,
    ai_scored_at: datetime | None = None,
    has_any_interview: bool = False,
    first_interview_created_at: datetime | None = None,
    latest_interview_is_expiry_decline: bool = False,
    latest_confirm_link_outcome: LinkOutcome | None = None,
    latest_result: PassFail | None = None,
    latest_result_no_show: bool | None = None,
) -> NormalizedApplicationRow:
    sub = submitted_at or datetime(2026, 12, 1, 2, 0, tzinfo=UTC)
    return NormalizedApplicationRow(
        application_id=application_id,
        job_id=job_id,
        job_title=job_title,
        department_id=department_id,
        department_name=department_name,
        criteria_set_id=criteria_set_id,
        criteria_version_no=criteria_version_no,
        job_threshold=job_threshold,
        submitted_at=sub,
        status=status,
        ai_status=ai_status,
        ai_total_score=ai_total_score,
        ai_recommendation=ai_recommendation,
        ai_scored_at=ai_scored_at,
        has_any_interview=has_any_interview,
        first_interview_created_at=first_interview_created_at,
        latest_interview_is_expiry_decline=latest_interview_is_expiry_decline,
        latest_confirm_link_outcome=latest_confirm_link_outcome,
        latest_result=latest_result,
        latest_result_no_show=latest_result_no_show,
    )


def ai_filters(group_by: str = "job", job_id: int | None = None) -> AiScreeningFiltersOut:
    return AiScreeningFiltersOut(
        from_date=date(2026, 11, 11),
        to_date=date(2026, 12, 10),
        department_id=None,
        department_name=None,
        job_id=job_id,
        job_title="Backend Engineer" if job_id else None,
        criteria_set_id=None,
        criteria_version_no=None,
        group_by=group_by,  # type: ignore[arg-type]
    )


def funnel_filters() -> FunnelFiltersOut:
    return FunnelFiltersOut(
        from_date=date(2026, 11, 11),
        to_date=date(2026, 12, 10),
        department_id=None,
        department_name=None,
        job_id=None,
        job_title=None,
    )


def test_resolve_date_window_defaults_and_utc7_boundaries() -> None:
    # 2026-12-10 18:00 UTC is 2026-12-11 01:00 in Asia/Ho_Chi_Minh (UTC+7).
    now_utc = datetime(2026, 12, 10, 18, 0, tzinfo=UTC)
    from_d, to_d, start_utc, end_utc = resolve_date_window(None, None, now_utc)
    assert to_d == date(2026, 12, 11)
    assert from_d == date(2026, 11, 12)  # 30 inclusive days
    assert (to_d - from_d).days + 1 == 30
    # 2026-11-12 00:00+07 == 2026-11-11 17:00Z
    assert start_utc == datetime(2026, 11, 11, 17, 0, tzinfo=UTC)
    # 2026-12-12 00:00+07 == 2026-12-11 17:00Z
    assert end_utc == datetime(2026, 12, 11, 17, 0, tzinfo=UTC)


def test_resolve_date_window_validation_errors() -> None:
    now_utc = datetime(2026, 12, 10, 10, 0, tzinfo=UTC)

    with pytest.raises(AppError) as single_from:
        resolve_date_window(date(2026, 12, 1), None, now_utc)
    assert single_from.value.status_code == 422
    assert single_from.value.code == "invalid_date_range"

    with pytest.raises(AppError) as single_to:
        resolve_date_window(None, date(2026, 12, 10), now_utc)
    assert single_to.value.status_code == 422
    assert single_to.value.code == "invalid_date_range"

    with pytest.raises(AppError) as reversed_err:
        resolve_date_window(date(2026, 12, 11), date(2026, 12, 10), now_utc)
    assert reversed_err.value.status_code == 422
    assert reversed_err.value.code == "invalid_date_range"

    # Exactly 366 inclusive days passes.
    f366, t366, _, _ = resolve_date_window(date(2025, 12, 10), date(2026, 12, 10), now_utc)
    assert (t366 - f366).days + 1 == 366

    # 367 inclusive days fails.
    with pytest.raises(AppError) as too_long:
        resolve_date_window(date(2025, 12, 9), date(2026, 12, 10), now_utc)
    assert too_long.value.status_code == 422
    assert too_long.value.code == "date_range_too_long"


def test_ai_screening_statuses_score_buckets_cohorts_and_turnaround() -> None:
    base = datetime(2026, 12, 1, 2, 0, tzinfo=UTC)
    rows = [
        # 1: INVITE_RECOMMENDED, score 100.00 (bucket 80-100), HR invited, PASS
        make_row(
            1,
            ai_total_score=Decimal("100.00"),
            ai_recommendation=Recommendation.INVITE_RECOMMENDED,
            ai_scored_at=base + timedelta(hours=2),
            status=ApplicationStatus.INTERVIEW_PASSED,
            has_any_interview=True,
            first_interview_created_at=base + timedelta(hours=24),
            latest_result=PassFail.PASS,
            latest_result_no_show=False,
        ),
        # 2: INVITE_RECOMMENDED, score 80.00 (bucket 80-100), HR rejected
        make_row(
            2,
            ai_total_score=Decimal("80.00"),
            ai_recommendation=Recommendation.INVITE_RECOMMENDED,
            ai_scored_at=base + timedelta(hours=4),
            status=ApplicationStatus.REJECTED,
        ),
        # 3: CONSIDER, score 60.00 (bucket 60-79), HR invited, FAIL
        make_row(
            3,
            ai_total_score=Decimal("60.00"),
            ai_recommendation=Recommendation.CONSIDER,
            ai_scored_at=base + timedelta(hours=6),
            status=ApplicationStatus.INTERVIEW_FAILED,
            has_any_interview=True,
            first_interview_created_at=base + timedelta(hours=12),
            latest_result=PassFail.FAIL,
            latest_result_no_show=False,
        ),
        # 4: LOW_SCORE, score 19.99 (bucket 0-19), HR invited (override!), NO_SHOW
        make_row(
            4,
            ai_total_score=Decimal("19.99"),
            ai_recommendation=Recommendation.LOW_SCORE,
            ai_scored_at=base + timedelta(hours=8),
            status=ApplicationStatus.INTERVIEW_FAILED,
            has_any_interview=True,
            first_interview_created_at=base + timedelta(hours=36),
            latest_result=None,
            latest_result_no_show=True,
        ),
        # 5: LOW_SCORE, score 20.00 (bucket 20-39), HR rejected
        make_row(
            5,
            ai_total_score=Decimal("20.00"),
            ai_recommendation=Recommendation.LOW_SCORE,
            ai_scored_at=base + timedelta(hours=10),
            status=ApplicationStatus.REJECTED,
        ),
        # 6: REVIEW_REQUIRED (scored, score 50.00 in bucket 40-59), HR pending
        make_row(
            6,
            ai_total_score=Decimal("50.00"),
            ai_recommendation=Recommendation.REVIEW_REQUIRED,
            ai_scored_at=base + timedelta(hours=6),
            status=ApplicationStatus.PENDING_HR_REVIEW,
        ),
        # 7: NEEDS_REVIEW even with ai_recommendation=REVIEW_REQUIRED -> must map to UNSCORED
        #    and must NOT be included in avg_submit_to_scored_hours!
        make_row(
            7,
            ai_status=AiScoreStatus.NEEDS_REVIEW,
            ai_total_score=None,
            ai_recommendation=Recommendation.REVIEW_REQUIRED,
            ai_scored_at=base + timedelta(hours=100),
            status=ApplicationStatus.PENDING_HR_REVIEW,
        ),
        # 8: FAILED -> UNSCORED, invited then cancelled back to PENDING_HR_REVIEW
        make_row(
            8,
            ai_status=AiScoreStatus.FAILED,
            ai_total_score=None,
            ai_recommendation=None,
            ai_scored_at=None,
            status=ApplicationStatus.PENDING_HR_REVIEW,
            has_any_interview=True,
            first_interview_created_at=base + timedelta(hours=48),
        ),
        # 9: PENDING -> excluded from processed_count and recommendation_cohorts
        make_row(
            9,
            ai_status=AiScoreStatus.PENDING,
            ai_total_score=None,
            ai_recommendation=None,
            ai_scored_at=None,
            status=ApplicationStatus.SCORING,
        ),
    ]

    report = build_ai_screening_report(rows, filters=ai_filters(), as_of=AS_OF)
    s = report.summary

    assert report.as_of == AS_OF
    assert s.total_applications == 9
    assert s.pending_count == 1
    assert s.processed_count == 8
    assert s.scored_count == 6
    assert s.needs_review_count == 1
    assert s.failed_count == 1
    assert s.unscored_rate == Decimal("25.00")  # 2 / 8 * 100
    assert s.is_small_sample is True

    # Scores: [19.99, 20.00, 50.00, 60.00, 80.00, 100.00] -> sum=329.99, avg=55.00, median=55.00
    assert s.scored_with_total_count == 6
    assert s.avg_score == Decimal("55.00")
    assert s.median_score == Decimal("55.00")

    buckets = {b.label: b for b in report.score_distribution}
    assert [b.label for b in report.score_distribution] == [
        "0-19",
        "20-39",
        "40-59",
        "60-79",
        "80-100",
    ]
    assert buckets["0-19"].count == 1
    assert buckets["20-39"].count == 1
    assert buckets["40-59"].count == 1
    assert buckets["60-79"].count == 1
    assert buckets["80-100"].count == 2
    assert buckets["80-100"].percentage == Decimal("33.33")
    assert buckets["80-100"].rate_samples["percentage"] == RateSampleOut(
        sample_count=6, is_small_sample=True
    )

    cohorts = {c.recommendation: c for c in report.recommendation_cohorts}
    assert [c.recommendation for c in report.recommendation_cohorts] == [
        "INVITE_RECOMMENDED",
        "CONSIDER",
        "LOW_SCORE",
        "REVIEW_REQUIRED",
        "UNSCORED",
    ]
    assert cohorts["INVITE_RECOMMENDED"].total_count == 2
    assert cohorts["INVITE_RECOMMENDED"].hr_invited_count == 1
    assert cohorts["INVITE_RECOMMENDED"].hr_rejected_count == 1
    assert cohorts["INVITE_RECOMMENDED"].hr_invite_rate == Decimal("50.00")
    assert cohorts["INVITE_RECOMMENDED"].interview_pass_rate == Decimal("100.00")
    assert cohorts["LOW_SCORE"].hr_invite_rate == Decimal("50.00")
    assert cohorts["LOW_SCORE"].interview_no_show_count == 1
    assert cohorts["LOW_SCORE"].interview_attended_count == 0
    assert cohorts["LOW_SCORE"].interview_pass_rate is None
    assert cohorts["LOW_SCORE"].rate_samples["interview_pass_rate"] == RateSampleOut(
        sample_count=0, is_small_sample=False
    )
    assert cohorts["REVIEW_REQUIRED"].total_count == 1
    assert cohorts["UNSCORED"].total_count == 2
    # Row 8 was cancelled back to PENDING_HR_REVIEW, so current HR decision is hr_pending!
    assert cohorts["UNSCORED"].hr_pending_count == 2
    assert cohorts["UNSCORED"].hr_invited_count == 0

    # Directional agreement: INVITE_RECOMMENDED (1/2) + LOW_SCORE (1/2)
    assert s.ai_hr_agreement_count == 2
    assert s.ai_hr_agreement_sample_count == 4
    assert s.ai_hr_agreement_rate == Decimal("50.00")
    assert s.low_score_hr_override_rate == Decimal("50.00")
    assert s.invite_recommended_hr_invite_rate == Decimal("50.00")
    assert s.invite_recommended_interview_pass_rate == Decimal("100.00")

    # Turnaround:
    # scored hours (rows 1..6 only): (2+4+6+8+10+6)/6 = 36/6 = 6.00
    assert s.avg_submit_to_scored_hours == Decimal("6.00")
    # invite hours (rows 1,3,4,8 - including cancelled row 8!): (24+12+36+48)/4 = 30.00
    assert s.avg_submit_to_invite_hours == Decimal("30.00")

    # Verify JSON serialization uses two-decimal strings.
    dumped = report.model_dump(mode="json")
    assert dumped["summary"]["unscored_rate"] == "25.00"
    assert dumped["summary"]["avg_score"] == "55.00"


def test_large_cohort_with_small_rate_sample_and_zero_denominator() -> None:
    rows: list[NormalizedApplicationRow] = []
    # 100 applications: 1 INVITE_RECOMMENDED with PASS, 99 INVITE_RECOMMENDED still pending HR.
    rows.append(
        make_row(
            1,
            ai_total_score=Decimal("85.00"),
            ai_recommendation=Recommendation.INVITE_RECOMMENDED,
            status=ApplicationStatus.INTERVIEW_PASSED,
            has_any_interview=True,
            latest_result=PassFail.PASS,
            latest_result_no_show=False,
        )
    )
    for idx in range(2, 101):
        rows.append(
            make_row(
                idx,
                ai_total_score=Decimal("82.00"),
                ai_recommendation=Recommendation.INVITE_RECOMMENDED,
                status=ApplicationStatus.PENDING_HR_REVIEW,
            )
        )

    report = build_ai_screening_report(rows, filters=ai_filters(), as_of=AS_OF)
    s = report.summary

    assert s.total_applications == 100
    assert s.is_small_sample is False
    assert s.invite_recommended_interview_pass_rate == Decimal("100.00")
    assert s.rate_samples["invite_recommended_interview_pass_rate"] == RateSampleOut(
        sample_count=1, is_small_sample=True
    )
    assert s.ai_hr_agreement_rate == Decimal("100.00")
    assert s.rate_samples["ai_hr_agreement_rate"] == RateSampleOut(
        sample_count=1, is_small_sample=True
    )
    # Zero denominator for low_score_hr_override_rate
    assert s.low_score_hr_override_rate is None
    assert s.rate_samples["low_score_hr_override_rate"] == RateSampleOut(
        sample_count=0, is_small_sample=False
    )


def test_ai_screening_breakdown_by_job_and_criteria_version() -> None:
    rows = [
        make_row(
            1,
            job_id=20,
            job_title="Frontend",
            criteria_set_id=201,
            criteria_version_no=1,
            job_threshold=Decimal("65.00"),
            ai_total_score=Decimal("70.00"),
        ),
        make_row(
            2,
            job_id=10,
            job_title="Backend",
            criteria_set_id=101,
            criteria_version_no=1,
            job_threshold=Decimal("70.00"),
            ai_total_score=Decimal("80.00"),
        ),
        make_row(
            3,
            job_id=10,
            job_title="Backend",
            criteria_set_id=102,
            criteria_version_no=2,
            job_threshold=Decimal("75.00"),
            ai_total_score=Decimal("90.00"),
        ),
        make_row(
            4,
            job_id=10,
            job_title="Backend",
            criteria_set_id=102,
            criteria_version_no=2,
            job_threshold=Decimal("75.00"),
            ai_total_score=Decimal("85.00"),
        ),
    ]

    by_job = build_ai_screening_report(rows, filters=ai_filters("job"), as_of=AS_OF)
    assert [r.job_id for r in by_job.breakdown] == [10, 20]
    assert by_job.breakdown[0].total_applications == 3
    assert by_job.breakdown[0].criteria_set_id is None
    assert "unscored_rate" in by_job.breakdown[0].rate_samples

    job10_rows = [r for r in rows if r.job_id == 10]
    by_ver = build_ai_screening_report(
        job10_rows, filters=ai_filters("criteria_version", job_id=10), as_of=AS_OF
    )
    assert [r.criteria_version_no for r in by_ver.breakdown] == [2, 1]
    assert by_ver.breakdown[0].job_threshold == Decimal("75.00")
    assert by_ver.breakdown[0].total_applications == 2
    assert by_ver.breakdown[0].avg_score == Decimal("87.50")


def test_funnel_invite_cancel_reject_and_reinvite_sequences() -> None:
    base = datetime(2026, 12, 1, 2, 0, tzinfo=UTC)
    first_invite = base + timedelta(hours=10)

    # Sequence A: invite -> HR cancel -> HR reject
    step_invited = make_row(
        1,
        submitted_at=base,
        status=ApplicationStatus.INTERVIEW_INVITED,
        has_any_interview=True,
        first_interview_created_at=first_invite,
    )
    r1 = build_funnel_report([step_invited], filters=funnel_filters(), as_of=AS_OF)
    assert r1.summary.invited_count == 1
    assert r1.dropoffs.awaiting_interview_or_result_count == 1
    assert r1.dropoffs.returned_to_review_count == 0
    assert r1.dropoffs.rejected_after_invitation_count == 0
    assert r1.dropoffs.rejected_at_screening_count == 0
    assert r1.summary.avg_submit_to_invite_hours == Decimal("10.00")

    step_cancelled = make_row(
        1,
        submitted_at=base,
        status=ApplicationStatus.PENDING_HR_REVIEW,
        has_any_interview=True,
        first_interview_created_at=first_invite,
    )
    r2 = build_funnel_report([step_cancelled], filters=funnel_filters(), as_of=AS_OF)
    assert r2.summary.invited_count == 1
    assert r2.dropoffs.awaiting_interview_or_result_count == 0
    assert r2.dropoffs.returned_to_review_count == 1
    assert r2.dropoffs.rejected_at_screening_count == 0
    assert r2.summary.avg_submit_to_invite_hours == Decimal("10.00")

    step_rejected = make_row(
        1,
        submitted_at=base,
        status=ApplicationStatus.REJECTED,
        has_any_interview=True,
        first_interview_created_at=first_invite,
    )
    r3 = build_funnel_report([step_rejected], filters=funnel_filters(), as_of=AS_OF)
    assert r3.summary.invited_count == 1
    assert r3.dropoffs.returned_to_review_count == 0
    assert r3.dropoffs.rejected_after_invitation_count == 1
    assert r3.dropoffs.rejected_at_screening_count == 0
    assert r3.summary.avg_submit_to_invite_hours == Decimal("10.00")

    # Sequence B: invite -> HR cancel -> re-invite (still INVITED=1, uses first_invite!)
    step_reinvited = make_row(
        2,
        submitted_at=base,
        status=ApplicationStatus.INTERVIEW_INVITED,
        has_any_interview=True,
        first_interview_created_at=first_invite,
    )
    r4 = build_funnel_report([step_reinvited], filters=funnel_filters(), as_of=AS_OF)
    assert r4.summary.invited_count == 1
    assert r4.dropoffs.awaiting_interview_or_result_count == 1
    assert r4.summary.avg_submit_to_invite_hours == Decimal("10.00")


def test_funnel_ten_way_partition_unknown_outcome_and_declines() -> None:
    rows = [
        # 1: pending_review (never invited)
        make_row(1, status=ApplicationStatus.PENDING_HR_REVIEW, has_any_interview=False),
        # 2: rejected_at_screening (never invited)
        make_row(2, status=ApplicationStatus.REJECTED, has_any_interview=False),
        # 3: returned_to_review (ever invited, now SCORING after retry)
        make_row(3, status=ApplicationStatus.SCORING, has_any_interview=True),
        # 4: rejected_after_invitation
        make_row(4, status=ApplicationStatus.REJECTED, has_any_interview=True),
        # 5: awaiting_interview_or_result
        make_row(5, status=ApplicationStatus.INTERVIEW_CONFIRMED, has_any_interview=True),
        # 6: candidate_declined (explicit LinkOutcome.DECLINED even if boolean fallback were true)
        make_row(
            6,
            status=ApplicationStatus.INTERVIEW_DECLINED,
            has_any_interview=True,
            latest_confirm_link_outcome=LinkOutcome.DECLINED,
            latest_interview_is_expiry_decline=True,
        ),
        # 7: candidate_no_response via LinkOutcome.EXPIRED
        make_row(
            7,
            status=ApplicationStatus.INTERVIEW_DECLINED,
            has_any_interview=True,
            latest_confirm_link_outcome=LinkOutcome.EXPIRED,
        ),
        # 8: candidate_no_response via expiry boolean fallback (no completed link)
        make_row(
            8,
            status=ApplicationStatus.INTERVIEW_DECLINED,
            has_any_interview=True,
            latest_confirm_link_outcome=None,
            latest_interview_is_expiry_decline=True,
        ),
        # 9: recorded NO_SHOW
        make_row(
            9,
            status=ApplicationStatus.INTERVIEW_FAILED,
            has_any_interview=True,
            latest_result=None,
            latest_result_no_show=True,
        ),
        # 10: recorded FAIL
        make_row(
            10,
            status=ApplicationStatus.INTERVIEW_FAILED,
            has_any_interview=True,
            latest_result=PassFail.FAIL,
            latest_result_no_show=False,
        ),
        # 11: INTERVIEW_FAILED WITHOUT InterviewResult -> unknown outcome!
        make_row(
            11,
            status=ApplicationStatus.INTERVIEW_FAILED,
            has_any_interview=True,
            latest_result=None,
            latest_result_no_show=None,
        ),
        # 12: recorded PASS
        make_row(
            12,
            status=ApplicationStatus.INTERVIEW_PASSED,
            has_any_interview=True,
            latest_result=PassFail.PASS,
            latest_result_no_show=False,
        ),
    ]

    funnel = build_funnel_report(rows, filters=funnel_filters(), as_of=AS_OF)
    d = funnel.dropoffs

    assert funnel.summary.probation_stage_available is False
    assert funnel.summary.total_applications == 12
    assert funnel.summary.invited_count == 10  # rows 3..12
    assert funnel.summary.attended_count == 2  # rows 10 (FAIL) and 12 (PASS) only!
    assert funnel.summary.passed_count == 1  # row 12 only!

    assert d.pending_review_count == 1
    assert d.rejected_at_screening_count == 1
    assert d.returned_to_review_count == 1
    assert d.rejected_after_invitation_count == 1
    assert d.awaiting_interview_or_result_count == 1
    assert d.candidate_declined_count == 1
    assert d.candidate_no_response_count == 2
    assert d.interview_no_show_count == 1
    assert d.interview_failed_count == 1
    assert d.interview_outcome_unknown_count == 1

    # Partition invariant
    total_dropoffs = (
        d.pending_review_count
        + d.rejected_at_screening_count
        + d.returned_to_review_count
        + d.rejected_after_invitation_count
        + d.awaiting_interview_or_result_count
        + d.candidate_declined_count
        + d.candidate_no_response_count
        + d.interview_no_show_count
        + d.interview_failed_count
        + d.interview_outcome_unknown_count
    )
    assert total_dropoffs + funnel.summary.passed_count == funnel.summary.total_applications

    # Nested stage counts and rates
    stages = {st.key: st for st in funnel.stages}
    assert [st.key for st in funnel.stages] == ["SUBMITTED", "INVITED", "ATTENDED", "PASSED"]
    assert stages["SUBMITTED"].count == 12
    assert stages["SUBMITTED"].conversion_from_previous_pct == Decimal("100.00")
    assert stages["INVITED"].count == 10
    assert stages["ATTENDED"].count == 2
    assert stages["PASSED"].count == 1
    assert stages["PASSED"].conversion_from_previous_pct == Decimal("50.00")
    assert stages["PASSED"].rate_samples["conversion_from_previous_pct"] == RateSampleOut(
        sample_count=2, is_small_sample=True
    )

    # Verify AI screening cohort reports unknown outcome separately (excluded from pass rate).
    ai = build_ai_screening_report(rows, filters=ai_filters(), as_of=AS_OF)
    inv_cohort = next(
        c for c in ai.recommendation_cohorts if c.recommendation == "INVITE_RECOMMENDED"
    )
    assert inv_cohort.interview_outcome_unknown_count == 1
    assert inv_cohort.interview_attended_count == 2
    assert inv_cohort.interview_failed_count == 1
    assert inv_cohort.interview_no_show_count == 1
    assert inv_cohort.interview_passed_count == 1
    assert inv_cohort.interview_pass_rate == Decimal("50.00")
    assert inv_cohort.rate_samples["interview_pass_rate"] == RateSampleOut(
        sample_count=2, is_small_sample=True
    )

    # Per-job breakdown
    assert len(funnel.by_job) == 1
    row0 = funnel.by_job[0]
    assert row0.submitted_count == 12
    assert row0.invited_count == 10
    assert row0.attended_count == 2
    assert row0.passed_count == 1
    assert row0.interview_pass_rate == Decimal("50.00")
    assert row0.rate_samples["interview_pass_rate"] == RateSampleOut(
        sample_count=2, is_small_sample=True
    )
