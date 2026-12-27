# ruff: noqa: F811 - pytest fixtures imported from test_interview_invitation
"""Slot suggestions read the interviewer's calendar once per range, not once per slot."""

from datetime import timedelta

import pytest
from test_interview_invitation import NOW, START, apply_cleanup, invitation_world  # noqa: F401

from app.core.exceptions import AppError
from app.core.interview_scheduler import InterviewScheduler
from app.integrations.google_workspace.client import FakeGoogleWorkspace, GoogleWorkspaceError
from app.modules.accounts.models import Account

pytestmark = pytest.mark.database


class CountingGoogle(FakeGoogleWorkspace):
    def __init__(self):
        super().__init__()
        self.free_busy_calls = []

    async def free_busy(self, emails, start, end):
        self.free_busy_calls.append((start, end))
        return await super().free_busy(emails, start, end)


async def test_free_slots_reads_busy_times_once_for_the_range(invitation_world, session_factory):
    world, _ = invitation_world
    async with session_factory() as session:
        interviewer = await session.get(Account, world.hr_id)
        google = CountingGoogle()
        google.busy[interviewer.email] = [(START, START + timedelta(hours=1))]
        scheduler = InterviewScheduler(session, google)

        slots = await scheduler.free_slots(
            interviewer, NOW.date(), START.date() + timedelta(days=4), NOW
        )

    assert len(google.free_busy_calls) == 1
    starts = {slot["start_at"] for slot in slots}
    assert START not in starts
    assert START - timedelta(minutes=30) not in starts  # would end inside the busy hour
    assert START + timedelta(hours=1) in starts
    assert len(slots) == 40


async def test_validate_still_asks_the_calendar_for_one_slot(invitation_world, session_factory):
    world, _ = invitation_world
    async with session_factory() as session:
        interviewer = await session.get(Account, world.hr_id)
        google = CountingGoogle()
        scheduler = InterviewScheduler(session, google)
        await scheduler.validate(interviewer, START, NOW)
        assert len(google.free_busy_calls) == 1
        google.busy[interviewer.email] = [(START, START + timedelta(minutes=30))]
        with pytest.raises(AppError, match="vừa có người"):
            await scheduler.validate(interviewer, START, NOW)


async def test_unreadable_calendar_still_fails_suggestions(invitation_world, session_factory):
    world, _ = invitation_world
    async with session_factory() as session:
        interviewer = await session.get(Account, world.hr_id)
        google = FakeGoogleWorkspace()
        google.fail_busy = True
        with pytest.raises(GoogleWorkspaceError):
            await InterviewScheduler(session, google).suggest(
                interviewer, NOW.date(), START.date(), NOW
            )
