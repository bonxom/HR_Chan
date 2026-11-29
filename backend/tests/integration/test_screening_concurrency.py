"""AC6 races against committed sessions and real upload/OTP applications.

Provider barriers make each interleaving explicit; no timing sleeps or enclosing
test transaction can hide a missing ownership check or a partial terminal commit.
"""

import asyncio
from contextlib import asynccontextmanager
from decimal import Decimal

import pytest
from application_flow_support import FailingTrigger
from cv_samples import make_pdf
from screening_support import (
    CV_TEXT,
    ScriptedLLM,
    apply_cleanup,
    flow,
    flow_cleanup,
    flow_factory,
    frozen_clock,
    insert_open_job,
    last_otp,
    queued_application,
    request_otp,
    submit,
    upload_ok,
)
from sqlalchemy import select, text

from app.core import clock
from app.integrations.llm.screening import ScreeningProviderError
from app.modules.applications.models import Application, ApplicationStatus
from app.modules.applications.screening_contracts import ReasonCode
from app.modules.applications.screening_repository import claim_due
from app.modules.applications.screening_service import ScreeningService
from app.modules.applications.worker import screen_due_batch
from app.modules.candidates.models import CvSubmission
from app.modules.recruitment.models import JobPosting

pytestmark = pytest.mark.database
__all__ = ["apply_cleanup", "flow", "flow_cleanup", "flow_factory", "frozen_clock"]


class ProviderGate:
    def __init__(self):
        self.entered = asyncio.Event()
        self.release = asyncio.Event()

    async def block(self):
        self.entered.set()
        await self.release.wait()


class GatedLLM(ScriptedLLM):
    def __init__(
        self,
        *,
        parse_gate=None,
        score_gate=None,
        skills=None,
        parse_error=None,
        score_error=None,
        score=Decimal("85.50"),
    ):
        super().__init__(score=score, errors=[] if score_error is None else [score_error])
        self.parse_gate = parse_gate
        self.score_gate = score_gate
        self.skills = skills
        self.parse_error = parse_error
        self.scored_profiles = []

    async def parse_cv(self, content):
        profile = await super().parse_cv(content)
        if self.parse_gate is not None:
            await self.parse_gate.block()
        if self.parse_error is not None:
            raise self.parse_error
        if self.skills is not None:
            profile = profile.model_copy(update={"skills": self.skills})
        return profile

    async def score_cv(self, content, profile, criteria):
        self.scored_profiles.append(profile.model_dump(mode="json"))
        if self.score_gate is not None:
            await self.score_gate.block()
        return await super().score_cv(content, profile, criteria)


@asynccontextmanager
async def running(coroutine):
    """Always cancel/join an interrupted provider before database fixture cleanup."""
    task = asyncio.create_task(coroutine)
    try:
        async with asyncio.timeout(15):
            yield task
    finally:
        if not task.done():
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def claim(session_factory):
    async with session_factory() as session:
        value = await claim_due(session, clock.utcnow())
        await session.commit()
        return value


async def application(session_factory, application_id):
    # NOWAIT proves no worker transaction holds the application during provider calls.
    async with session_factory() as session:
        return await session.scalar(
            select(Application).where(Application.id == application_id).with_for_update(nowait=True)
        )


async def profile_row(session_factory, submission_id):
    async with session_factory() as session:
        return await session.scalar(
            select(CvSubmission)
            .where(CvSubmission.id == submission_id)
            .with_for_update(nowait=True)
        )


async def history(session_factory, application_id):
    async with session_factory() as session:
        return (
            await session.execute(
                text(
                    "SELECT actor_id, metadata FROM audit_events"
                    " WHERE target_type='application' AND target_id=:id"
                    " AND action='application.status_changed' ORDER BY timestamp,id"
                ),
                {"id": str(application_id)},
            )
        ).all()


async def assert_terminal(session_factory, application_id, *, score="85.50", attempt=1):
    row = await application(session_factory, application_id)
    assert row.status == "PENDING_HR_REVIEW"
    assert row.ai_status == "SCORED"
    assert row.ai_total_score == Decimal(score)
    assert row.ai_result is not None and row.ai_failure_reason is None
    assert row.ai_attempt_count == attempt and row.version == 2
    assert row.ai_claim_token is None and row.ai_claim_expires_at is None
    assert row.ai_next_attempt_at is None
    events = await history(session_factory, application_id)
    assert len(events) == 1
    assert events[0].actor_id is None
    assert events[0].metadata == {
        "changes": {"status": {"before": "SCORING", "after": "PENDING_HR_REVIEW"}}
    }


async def test_expired_completion_is_discarded_and_recovered_by_a_new_claim(
    flow, session_factory, frozen_clock
):
    application_id = await queued_application(flow, session_factory)
    original = await claim(session_factory)
    gate = ProviderGate()
    llm = GatedLLM(score_gate=gate)
    service = ScreeningService(session_factory, flow.storage, llm, flow.settings)
    async with running(service.process(original)) as pending:
        await gate.entered.wait()
        frozen_clock.advance(seconds=180)  # At expiry, not only after it, ownership is lost.
        gate.release.set()
        assert await pending is False
    row = await application(session_factory, application_id)
    assert row.status == "SCORING" and row.ai_status == "PENDING"
    assert row.ai_result is None and row.ai_total_score is None
    assert row.version == 1 and row.ai_claim_token == original.token
    assert await history(session_factory, application_id) == []
    assert await screen_due_batch(session_factory, flow.storage, llm, flow.settings) == 1
    await assert_terminal(session_factory, application_id, attempt=2)
    assert llm.parse_calls == 1 and llm.score_calls == 2


async def test_completion_discards_lease_that_expires_while_waiting_for_row_lock(
    flow, session_factory, frozen_clock
):
    application_id = await queued_application(flow, session_factory)
    original = await claim(session_factory)
    gate = ProviderGate()
    service = ScreeningService(
        session_factory, flow.storage, GatedLLM(score_gate=gate), flow.settings
    )
    async with running(service.process(original)) as pending:
        await gate.entered.wait()
        async with session_factory() as blocker:
            await blocker.scalar(
                select(Application).where(Application.id == application_id).with_for_update()
            )
            blocker_pid = await blocker.scalar(text("SELECT pg_backend_pid()"))
            assert frozen_clock.now < original.expires_at
            gate.release.set()
            # Observe PostgreSQL's actual wait graph, rather than assuming that the
            # completion has reached SELECT FOR UPDATE after an arbitrary sleep.
            async with session_factory() as observer, asyncio.timeout(5):
                while True:
                    waiting = await observer.scalar(
                        text(
                            "SELECT EXISTS (SELECT 1 FROM pg_stat_activity"
                            " WHERE datname=current_database() AND wait_event_type='Lock'"
                            " AND :blocker = ANY(pg_blocking_pids(pid)))"
                        ),
                        {"blocker": blocker_pid},
                    )
                    if waiting:
                        break
                    assert not pending.done(), "Completion bypassed the held application row lock"
                    # Refresh the activity snapshot; the query itself yields to the
                    # worker while keeping synchronization tied to observed DB state.
                    await observer.rollback()
            frozen_clock.advance(seconds=181)
            assert frozen_clock.now > original.expires_at
            # Do not UPDATE the row: expiry changes only through elapsed time, so
            # PostgreSQL cannot rescue a stale time predicate by rechecking a new row.
            await blocker.commit()
        completed = await pending
    row = await application(session_factory, application_id)
    events = await history(session_factory, application_id)
    assert (
        completed,
        row.status,
        row.ai_status,
        row.version,
        row.ai_result,
        len(events),
    ) == (False, "SCORING", "PENDING", 1, None, 0), (
        "A completion must recheck lease expiry after acquiring a contended row lock"
    )
    assert row.ai_claim_token == original.token
    assert row.ai_claim_expires_at == original.expires_at
    assert row.ai_total_score is None and row.ai_attempt_count == 1


async def test_stale_token_cannot_complete_while_reclaimed_worker_is_still_scoring(
    flow, session_factory, frozen_clock
):
    application_id = await queued_application(flow, session_factory)
    original = await claim(session_factory)
    old_gate, new_gate = ProviderGate(), ProviderGate()
    old_service = ScreeningService(
        session_factory, flow.storage, GatedLLM(score_gate=old_gate), flow.settings
    )
    async with running(old_service.process(original)) as old_pending:
        await old_gate.entered.wait()
        frozen_clock.advance(seconds=181)
        reclaimed = await claim(session_factory)
        assert reclaimed.application_id == application_id and reclaimed.attempt == 2
        assert reclaimed.token != original.token
        new_service = ScreeningService(
            session_factory,
            flow.storage,
            GatedLLM(score_gate=new_gate, score=Decimal("60.00")),
            flow.settings,
        )
        async with running(new_service.process(reclaimed)) as new_pending:
            await new_gate.entered.wait()
            old_gate.release.set()
            assert await old_pending is False
            row = await application(session_factory, application_id)
            assert row.status == "SCORING" and row.ai_status == "PENDING"
            assert row.ai_claim_token == reclaimed.token
            assert row.ai_claim_expires_at == reclaimed.expires_at
            assert row.ai_result is None and row.ai_total_score is None and row.version == 1
            assert await history(session_factory, application_id) == []
            new_gate.release.set()
            assert await new_pending is True
    await assert_terminal(session_factory, application_id, score="60.00", attempt=2)


@pytest.mark.parametrize("outcome", ["success", "retry", "permanent_failure"])
async def test_hr_decision_during_ai_call_prevents_completion_or_retry_overwrite(
    flow, session_factory, frozen_clock, outcome
):
    application_id = await queued_application(flow, session_factory)
    original = await claim(session_factory)
    gate = ProviderGate()
    error = None
    if outcome != "success":
        error = ScreeningProviderError(
            ReasonCode.PROVIDER_UNAVAILABLE, retryable=outcome == "retry"
        )
    service = ScreeningService(
        session_factory, flow.storage, GatedLLM(score_gate=gate, score_error=error), flow.settings
    )
    async with running(service.process(original)) as pending:
        await gate.entered.wait()
        frozen_clock.advance(seconds=1)
        async with session_factory() as session:
            await session.execute(text("SET LOCAL lock_timeout = '3s'"))
            row = await session.get(Application, application_id, with_for_update=True)
            job = await session.get(JobPosting, row.job_id)
            await session.execute(
                text("SELECT set_config('app.actor_id', :actor, true)"),
                {"actor": str(job.created_by)},
            )
            row.status = ApplicationStatus.REJECTED
            row.decided_by = job.created_by
            row.decided_at = frozen_clock.now
            row.reject_reason_code = "OTHER"
            row.reject_reason_text = "Independent HR assessment"
            row.hr_note = "Keep the HR decision"
            row.updated_at = frozen_clock.now
            row.version += 1
            await session.commit()
        before = await application(session_factory, application_id)
        before_history = await history(session_factory, application_id)
        gate.release.set()
        assert await pending is False
    after = await application(session_factory, application_id)
    assert after.status == "REJECTED" and after.version == 2
    assert after.decided_by == before.decided_by and after.decided_at == before.decided_at
    assert after.updated_at == before.updated_at and after.hr_note == before.hr_note
    assert after.reject_reason_text == "Independent HR assessment"
    assert after.ai_status == "PENDING" and after.ai_result is None
    assert after.ai_total_score is None and after.ai_failure_reason is None
    assert after.ai_claim_token == original.token and after.ai_next_attempt_at is None
    assert await history(session_factory, application_id) == before_history
    assert len(before_history) == 1 and before_history[0].actor_id == before.decided_by
    assert await screen_due_batch(session_factory, flow.storage, ScriptedLLM(), flow.settings) == 0


async def test_second_worker_skips_an_active_claim_without_duplicate_terminal_history(
    flow, session_factory
):
    application_id = await queued_application(flow, session_factory)
    gate = ProviderGate()
    owner_llm = GatedLLM(score_gate=gate)
    other_llm = ScriptedLLM()
    async with running(
        screen_due_batch(session_factory, flow.storage, owner_llm, flow.settings)
    ) as owner:
        await gate.entered.wait()
        row = await application(session_factory, application_id)
        assert row.ai_attempt_count == 1 and row.ai_claim_token is not None
        assert await screen_due_batch(session_factory, flow.storage, other_llm, flow.settings) == 0
        assert await history(session_factory, application_id) == []
        gate.release.set()
        assert await owner == 1
    await assert_terminal(session_factory, application_id)
    assert await screen_due_batch(session_factory, flow.storage, other_llm, flow.settings) == 0
    assert other_llm.parse_calls == 0 and other_llm.score_calls == 0


async def test_two_workers_process_distinct_rows_and_commit_one_history_each(flow, session_factory):
    first = await queued_application(flow, session_factory)
    second = await queued_application(flow, session_factory, email="other-worker@example.test")
    first_gate, second_gate = ProviderGate(), ProviderGate()
    async with running(
        screen_due_batch(
            session_factory, flow.storage, GatedLLM(score_gate=first_gate), flow.settings
        )
    ) as first_worker:
        await first_gate.entered.wait()
        async with running(
            screen_due_batch(
                session_factory, flow.storage, GatedLLM(score_gate=second_gate), flow.settings
            )
        ) as second_worker:
            await second_gate.entered.wait()
            first_row = await application(session_factory, first)
            second_row = await application(session_factory, second)
            assert first_row.ai_attempt_count == second_row.ai_attempt_count == 1
            assert first_row.ai_claim_token != second_row.ai_claim_token
            first_gate.release.set()
            second_gate.release.set()
            assert await asyncio.gather(first_worker, second_worker) == [1, 1]
    await assert_terminal(session_factory, first)
    await assert_terminal(session_factory, second)
    assert await screen_due_batch(session_factory, flow.storage, ScriptedLLM(), flow.settings) == 0


async def shared_cv_applications(flow, session_factory, frozen_clock):
    jobs = [await insert_open_job(session_factory), await insert_open_job(session_factory)]
    submission = await upload_ok(
        flow.client,
        email="shared-profile@example.test",
        file=("cv.pdf", make_pdf(CV_TEXT), "application/pdf"),
    )
    applications = []
    for job in jobs:
        response = await request_otp(flow.client, submission, job.id)
        assert response.status_code == 200, response.text
        response = await submit(flow.client, submission, job.id, last_otp(flow.email))
        assert response.status_code == 201, response.text
        applications.append(response.json()["application_id"])
        frozen_clock.advance(seconds=61)  # Respect the real per-email OTP resend cooldown.
    return applications, submission["submission_id"]


@pytest.mark.parametrize("loser_fails", [False, True], ids=["first-profile-wins", "no-downgrade"])
async def test_shared_cv_uses_first_committed_profile_even_when_other_parser_finishes_later(
    flow, session_factory, frozen_clock, loser_fails
):
    application_ids, submission_id = await shared_cv_applications(
        flow, session_factory, frozen_clock
    )
    first_claim, second_claim = await claim(session_factory), await claim(session_factory)
    assert {first_claim.application_id, second_claim.application_id} == set(application_ids)
    winner_parse, loser_parse = ProviderGate(), ProviderGate()
    winner_score, loser_score = ProviderGate(), ProviderGate()
    winner_llm = GatedLLM(
        parse_gate=winner_parse, score_gate=winner_score, skills=["Python", "First profile"]
    )
    loser_llm = GatedLLM(
        parse_gate=loser_parse,
        score_gate=loser_score,
        skills=["SQL", "Later profile"],
        parse_error=(ScreeningProviderError(ReasonCode.INVALID_AI_OUTPUT) if loser_fails else None),
    )
    winner_service = ScreeningService(
        session_factory,
        flow.storage,
        winner_llm,
        flow.settings.model_copy(update={"model": "first-parser"}),
    )
    loser_service = ScreeningService(
        session_factory,
        flow.storage,
        loser_llm,
        flow.settings.model_copy(update={"model": "later-parser"}),
    )
    async with running(winner_service.process(first_claim)) as winner:
        async with running(loser_service.process(second_claim)) as loser:
            await asyncio.gather(winner_parse.entered.wait(), loser_parse.entered.wait())
            cv = await profile_row(session_factory, submission_id)
            assert cv.parse_status == "PENDING" and cv.parsed_data is None
            winner_parse.release.set()
            await winner_score.entered.wait()  # Cache persistence has committed.
            saved = await profile_row(session_factory, submission_id)
            assert saved.parse_status == "PARSED"
            assert saved.parsed_data["model"] == "first-parser"
            assert saved.parsed_data["profile"]["skills"] == ["Python", "First profile"]
            loser_parse.release.set()
            if loser_fails:
                assert await loser is True
                failed = await application(session_factory, second_claim.application_id)
                assert failed.ai_status == "NEEDS_REVIEW"
                assert failed.ai_failure_reason == "invalid_ai_output"
                assert failed.ai_total_score is None
                assert loser_llm.score_calls == 0
            else:
                await loser_score.entered.wait()
                assert loser_llm.scored_profiles == winner_llm.scored_profiles
                assert loser_llm.scored_profiles[0]["skills"] == ["Python", "First profile"]
                loser_score.release.set()
                assert await loser is True
            current = await profile_row(session_factory, submission_id)
            assert current.parse_status == "PARSED" and current.parsed_data == saved.parsed_data
            winner_score.release.set()
            assert await winner is True
    assert winner_llm.parse_calls == loser_llm.parse_calls == 1
    await assert_terminal(session_factory, first_claim.application_id)
    if not loser_fails:
        await assert_terminal(session_factory, second_claim.application_id)
    else:
        assert len(await history(session_factory, second_claim.application_id)) == 1


async def test_failed_terminal_transaction_rolls_back_and_lease_recovery_completes_once(
    flow, session_factory, frozen_clock
):
    application_id = await queued_application(flow, session_factory)
    gate = ProviderGate()
    llm = GatedLLM(score_gate=gate)
    async with running(
        screen_due_batch(session_factory, flow.storage, llm, flow.settings)
    ) as worker:
        await gate.entered.wait()
        before = await application(session_factory, application_id)
        # Fail the real history INSERT caused by the application's terminal UPDATE.
        # A committed result/version without its history is a production atomicity bug.
        async with FailingTrigger(session_factory, "audit_events"):
            gate.release.set()
            assert await worker == 0
            rolled_back = await application(session_factory, application_id)
            assert rolled_back.status == "SCORING" and rolled_back.ai_status == "PENDING"
            assert rolled_back.ai_total_score is None and rolled_back.ai_result is None
            assert rolled_back.ai_failure_reason is None and rolled_back.version == 1
            assert rolled_back.ai_claim_token == before.ai_claim_token
            assert rolled_back.ai_claim_expires_at == before.ai_claim_expires_at
            assert rolled_back.ai_attempt_count == 1 and rolled_back.ai_next_attempt_at is None
            assert await history(session_factory, application_id) == []
    saved = await profile_row(session_factory, before.submission_id)
    assert saved.parse_status == "PARSED"
    assert await screen_due_batch(session_factory, flow.storage, llm, flow.settings) == 0
    frozen_clock.advance(seconds=181)
    assert await screen_due_batch(session_factory, flow.storage, llm, flow.settings) == 1
    await assert_terminal(session_factory, application_id, attempt=2)
    assert llm.parse_calls == 1 and llm.score_calls == 2
    assert await screen_due_batch(session_factory, flow.storage, llm, flow.settings) == 0
