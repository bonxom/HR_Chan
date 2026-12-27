from datetime import timedelta

import pytest
from application_flow_support import FailingTrigger
from apply_support import apply_cleanup, build_world, insert_application
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from test_interview_invitation import NOW, START

from app.integrations.google_workspace.client import FakeGoogleWorkspace
from app.modules.applications.invitation_service import InterviewInvitationService
from app.modules.notifications.seeds import seed_email_templates
from app.modules.responses.calendar_sync import CalendarCancellationSweep

__all__ = ["apply_cleanup"]
pytestmark = pytest.mark.database


@pytest.fixture(autouse=True)
async def clean_orphans(session_factory):
    async with session_factory.begin() as session:
        await session.execute(text("TRUNCATE TABLE orphaned_calendar_events"))
    yield
    async with session_factory.begin() as session:
        await session.execute(text("TRUNCATE TABLE orphaned_calendar_events"))


@pytest.fixture
async def invite_world(apply_cleanup, session_factory, settings, monkeypatch):
    monkeypatch.setattr("app.core.clock.utcnow", lambda: NOW)
    world = await build_world(session_factory)
    async with session_factory.begin() as session:
        await session.execute(
            text("INSERT INTO job_interviewers(job_id,user_id) VALUES(:job,:hr)"),
            {"job": world.job_id, "hr": world.hr_id},
        )
        application_id = await insert_application(
            session,
            world.candidate_id,
            world.job_id,
            world.submission_id,
            status="PENDING_HR_REVIEW",
        )
        await seed_email_templates(session)
    return world, application_id


async def _failed_invite(session_factory, settings, world, application_id):
    google = FakeGoogleWorkspace()
    google.fail_cancel = True
    async with FailingTrigger(session_factory, "response_links"):
        with pytest.raises(DBAPIError):
            async with session_factory() as session:
                await InterviewInvitationService(session, settings, google, session_factory).invite(
                    application_id, world.hr_id, START, 1
                )
    event_id = next(iter(google.events))
    async with session_factory.begin() as session:
        await session.execute(
            text("UPDATE orphaned_calendar_events SET next_retry_at = :now"),
            {"now": NOW},
        )
    return event_id


async def test_failed_compensation_queues_orphan_event(invite_world, session_factory, settings):
    world, application_id = invite_world
    event_id = await _failed_invite(session_factory, settings, world, application_id)
    async with session_factory() as session:
        row = (
            await session.execute(
                text("SELECT google_event_id, attempts, resolved_at FROM orphaned_calendar_events")
            )
        ).one()
    assert row.google_event_id == event_id
    assert row.attempts == 0
    assert row.resolved_at is None


async def test_sweep_resolves_orphan_event(invite_world, session_factory, settings):
    world, application_id = invite_world
    event_id = await _failed_invite(session_factory, settings, world, application_id)
    google = FakeGoogleWorkspace()
    sweep = CalendarCancellationSweep(session_factory, google)
    assert await sweep.run() == 1
    assert google.cancelled == [event_id]
    async with session_factory() as session:
        assert (
            await session.scalar(text("SELECT resolved_at FROM orphaned_calendar_events"))
            is not None
        )


async def test_failed_retry_backs_off(invite_world, session_factory, settings):
    world, application_id = invite_world
    await _failed_invite(session_factory, settings, world, application_id)
    google = FakeGoogleWorkspace()
    google.fail_cancel = True
    sweep = CalendarCancellationSweep(session_factory, google)
    assert await sweep.run() == 0
    async with session_factory() as session:
        row = (
            await session.execute(
                text("SELECT attempts, last_error, next_retry_at FROM orphaned_calendar_events")
            )
        ).one()
    assert row.attempts == 1
    assert row.last_error == "GoogleWorkspaceError"
    assert row.next_retry_at == NOW + timedelta(seconds=120)
