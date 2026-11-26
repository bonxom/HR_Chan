from datetime import timedelta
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
from app.modules.candidates.models import CvSubmission

pytestmark = pytest.mark.database
__all__ = ["apply_cleanup", "flow", "flow_cleanup", "flow_factory", "frozen_clock"]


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
        assert application.ai_claim_token is None and application.version == 2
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
        assert row.ai_result["recommendation"] == "REVIEW_REQUIRED"


async def test_null_mandatory_threshold_keeps_valid_score_for_review(flow, session_factory):
    from app.modules.applications.worker import screen_due_batch

    app_id = await queued_application(flow, session_factory, mandatory_threshold=None)
    await screen_due_batch(session_factory, flow.storage, ScriptedLLM(), flow.settings)
    async with session_factory() as session:
        row = await session.get(Application, app_id)
        assert row.ai_status == "SCORED" and row.ai_total_score == Decimal("85.50")
        assert row.ai_result["recommendation"] == "REVIEW_REQUIRED"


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
