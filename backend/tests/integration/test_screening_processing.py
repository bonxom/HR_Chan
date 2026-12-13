from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from screening_support import (
    ScriptedLLM,
    apply_cleanup,
    flow,
    flow_cleanup,
    flow_factory,
    frozen_clock,
    queued_application,
)
from sqlalchemy import text

from app.modules.applications.models import Application
from app.modules.applications.screening_service import QUALIFIED_NOTE
from app.modules.candidates.models import CvSubmission

pytestmark = pytest.mark.database
__all__ = ["apply_cleanup", "flow", "flow_cleanup", "flow_factory", "frozen_clock"]


async def test_rescoring_preserves_hr_note_and_existing_review_deadline(flow, session_factory):
    from app.modules.applications.worker import screen_due_batch

    app_id = await queued_application(flow, session_factory)
    due = datetime.now(UTC) + timedelta(days=2)
    async with session_factory.begin() as session:
        row = await session.get(Application, app_id)
        row.hr_note = "HR follow-up note"
        row.review_due_at = due
    assert await screen_due_batch(session_factory, flow.storage, ScriptedLLM(), flow.settings) == 1
    async with session_factory() as session:
        row = await session.get(Application, app_id)
        assert row.hr_note == "HR follow-up note"
        assert row.review_due_at == due


async def test_hr_retry_reuses_parsed_cv_and_finishes_with_new_scores(flow, session_factory):
    from test_application_ai_retry import Admission

    from app.integrations.llm.screening import ScreeningProviderError
    from app.modules.applications.review_service import ApplicationReviewService
    from app.modules.applications.screening_contracts import ReasonCode
    from app.modules.applications.worker import screen_due_batch
    from app.modules.recruitment.models import JobPosting

    app_id = await queued_application(flow, session_factory)
    llm = ScriptedLLM(errors=[ScreeningProviderError(ReasonCode.INVALID_AI_OUTPUT)])
    assert await screen_due_batch(session_factory, flow.storage, llm, flow.settings) == 1
    async with session_factory() as session:
        row = await session.get(Application, app_id)
        assert row.ai_status == "NEEDS_REVIEW"
        actor = (await session.get(JobPosting, row.job_id)).created_by
        version = row.version
    async with session_factory() as session:
        await ApplicationReviewService(session, Admission()).retry_ai(actor, app_id, version)
    assert await screen_due_batch(session_factory, flow.storage, llm, flow.settings) == 1
    async with session_factory() as session:
        row = await session.get(Application, app_id)
        assert row.ai_status == "SCORED" and row.ai_total_score is not None
        assert row.ai_attempt_count == 1
    assert llm.parse_calls == 1 and llm.score_calls == 2


async def test_full_submission_to_screening_is_atomic_and_human_reviewed(flow, session_factory):
    from app.modules.applications.worker import screen_due_batch

    app_id = await queued_application(flow, session_factory)
    llm = ScriptedLLM()
    config = flow.settings.model_copy(update={"model": "test-model"})
    assert await screen_due_batch(session_factory, flow.storage, llm, config) == 1
    async with session_factory() as session:
        application = await session.get(Application, app_id)
        assert application.status == "PENDING_HR_REVIEW"
        assert application.ai_status == "SCORED"
        assert application.ai_total_score == Decimal("85.50")
        assert application.ai_result["recommendation"] == "INVITE_RECOMMENDED"
        assert application.ai_result["criteria_version_no"] == 2
        assert application.hr_note == QUALIFIED_NOTE
        assert application.review_due_at is not None
        assert application.ai_claim_token is None and application.version == 2
        scores = (
            await session.execute(
                text(
                    "SELECT score, weight_snapshot, meets_mandatory, ai_comment"
                    " FROM application_scores WHERE application_id=:i ORDER BY criterion_id"
                ),
                {"i": app_id},
            )
        ).all()
        assert scores == [
            (Decimal("85.50"), Decimal("60.00"), True, "Supporting experience in the CV"),
            (Decimal("85.50"), Decimal("40.00"), None, "Supporting experience in the CV"),
        ]
        cv = await session.get(CvSubmission, application.submission_id)
        assert cv.parse_status == "PARSED"
        assert cv.parsed_data["profile"]["skills"] == ["Python", "SQL"]
        history = await session.scalar(
            text(
                "SELECT count(*) FROM audit_events WHERE target_id=:i "
                "AND action='application.status_changed'"
            ),
            {"i": str(app_id)},
        )
        assert history == 1
    assert await screen_due_batch(session_factory, flow.storage, llm, config) == 0
    assert llm.parse_calls == 1 and llm.score_calls == 1


@pytest.mark.parametrize(
    ("kind", "status", "reason"),
    [
        ("missing_ai", "FAILED", "llm_not_configured"),
        ("missing_storage", "FAILED", "cv_unavailable"),
        ("fabricated", "NEEDS_REVIEW", "unverified_evidence"),
        ("no_positive_quote", "NEEDS_REVIEW", "unverified_evidence"),
        ("hash_mismatch", "FAILED", "cv_unavailable"),
    ],
)
async def test_failed_screening_enters_hr_queue_with_safe_reason(
    flow, session_factory, kind, status, reason
):
    from app.modules.applications.worker import screen_due_batch

    app_id = await queued_application(flow, session_factory)
    llm = ScriptedLLM()
    storage = flow.storage
    if kind == "missing_ai":
        llm = None
    if kind == "missing_storage":
        storage = None
    if kind == "fabricated":
        llm.quote = "Invented certificate"
    if kind == "no_positive_quote":
        llm.quote = None
    if kind == "hash_mismatch":
        async with session_factory() as session:
            await session.execute(
                text(
                    "UPDATE cv_submissions SET cv_sha256=:h "
                    "WHERE id=(SELECT submission_id FROM applications WHERE id=:i)"
                ),
                {"h": "0" * 64, "i": app_id},
            )
            await session.commit()
    assert await screen_due_batch(session_factory, storage, llm, flow.settings) == 1
    async with session_factory() as session:
        row = await session.get(Application, app_id)
        assert row.status == "PENDING_HR_REVIEW" and row.ai_status == status
        assert row.ai_failure_reason == reason and row.ai_total_score is None
        assert row.hr_note is None and row.review_due_at is not None
        assert row.ai_result["recommendation"] == "REVIEW_REQUIRED"
        score_count = await session.scalar(
            text("SELECT count(*) FROM application_scores WHERE application_id=:i"),
            {"i": app_id},
        )
        assert score_count == 0


async def test_mandatory_floor_not_met_clears_qualified_note_and_computes_holiday_due(
    flow, session_factory, frozen_clock
):
    from app.modules.applications.worker import screen_due_batch

    frozen_clock.now = datetime(2026, 12, 4, 8, tzinfo=UTC)
    app_id = await queued_application(flow, session_factory, mandatory_min_score=Decimal("90"))
    async with session_factory.begin() as session:
        await session.execute(
            text("INSERT INTO holidays (holiday_date,name) VALUES (:d,'Test')"),
            {"d": date(2026, 12, 7)},
        )
    try:
        processed = await screen_due_batch(
            session_factory, flow.storage, ScriptedLLM(), flow.settings
        )
        assert processed == 1
        async with session_factory() as session:
            row = await session.get(Application, app_id)
            assert row.ai_status == "SCORED" and row.ai_total_score == Decimal("85.50")
            assert row.ai_result["recommendation"] == "CONSIDER"
            assert row.hr_note is None
            assert row.review_due_at == datetime(2026, 12, 14, 10, 30, tzinfo=UTC)
    finally:
        async with session_factory.begin() as session:
            await session.execute(
                text("DELETE FROM holidays WHERE holiday_date=:d"), {"d": date(2026, 12, 7)}
            )


async def test_transient_failures_retry_at_30_120_seconds_and_reuse_profile(
    flow, session_factory, frozen_clock
):
    from app.integrations.llm.screening import ScreeningProviderError
    from app.modules.applications.screening_contracts import ReasonCode
    from app.modules.applications.worker import screen_due_batch

    app_id = await queued_application(flow, session_factory)
    llm = ScriptedLLM(
        errors=[ScreeningProviderError(ReasonCode.PROVIDER_UNAVAILABLE, retryable=True)] * 3
    )
    assert await screen_due_batch(session_factory, flow.storage, llm, flow.settings) == 0
    async with session_factory() as session:
        row = await session.get(Application, app_id)
        assert row.status == "SCORING" and row.ai_attempt_count == 1
        assert row.ai_next_attempt_at == frozen_clock.now + timedelta(seconds=30)
    assert await screen_due_batch(session_factory, flow.storage, llm, flow.settings) == 0
    frozen_clock.advance(seconds=30)
    assert await screen_due_batch(session_factory, flow.storage, llm, flow.settings) == 0
    frozen_clock.advance(seconds=120)
    assert await screen_due_batch(session_factory, flow.storage, llm, flow.settings) == 1
    async with session_factory() as session:
        row = await session.get(Application, app_id)
        assert row.ai_failure_reason == "attempts_exhausted" and row.ai_attempt_count == 3
        cv = await session.get(CvSubmission, row.submission_id)
        assert cv.parse_status == "PARSED"
    assert llm.parse_calls == 1 and llm.score_calls == 3
