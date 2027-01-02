# ruff: noqa: F811 - pytest fixtures imported from test_interview_invitation
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool
from test_interview_invitation import (  # noqa: F401 - fixtures
    apply_cleanup,
    invitation_world,
    invoke,
)
from test_scoring_migration import upgrade
from test_settings_migration import downgrade

pytestmark = pytest.mark.database


async def test_calendar_migration_retains_legacy_data(db_engine):
    async with create_async_engine(db_engine.url, poolclass=NullPool).connect() as connection:
        schema = "calendar_migration_" + uuid4().hex
        await connection.execute(text(f"CREATE SCHEMA {schema}"))
        await connection.execute(text(f"SET LOCAL search_path = {schema}, public"))
        await connection.execute(
            text(
                "CREATE TABLE interviews (id bigint PRIMARY KEY, "
                "google_event_id text, meet_link text)"
            )
        )
        await connection.execute(text("INSERT INTO interviews VALUES (1, 'legacy', 'sample-link')"))
        await connection.run_sync(upgrade, "0024", "0025")
        assert (
            await connection.execute(
                text(
                    "SELECT google_event_id, meet_link, calendar_provider, calendar_id "
                    "FROM interviews"
                )
            )
        ).one() == ("legacy", "sample-link", "fake", "local")
        await connection.execute(
            text(
                "INSERT INTO calendar_operations(event_id,provider,calendar_id,application_id) "
                "VALUES('one','google','primary',1)"
            )
        )
        assert await connection.scalar(text("SELECT state FROM calendar_operations")) == "CREATING"
        await connection.run_sync(downgrade, "0025")
        assert await connection.scalar(text("SELECT google_event_id FROM interviews")) == "legacy"
        await connection.rollback()


async def test_real_invitation_records_provenance_and_links_intent(
    invitation_world,
    session_factory,
    settings,
):
    from app.integrations.google_workspace.client import CalendarEvent, FakeGoogleWorkspace

    class GoogleStub(FakeGoogleWorkspace):
        provider, calendar_id = "google", "organizer@example.test"

        async def create_event(self, email, start, end, title, *, event_id):
            async with session_factory() as session:
                assert (
                    await session.scalar(
                        text("SELECT state FROM calendar_operations WHERE event_id=:id"),
                        {"id": event_id},
                    )
                    == "CREATING"
                )
            return CalendarEvent(
                event_id, "https://meet.google.com/real-room-link", self.provider, self.calendar_id
            )

    world, application_id = invitation_world
    await invoke(session_factory, settings, GoogleStub(), world, application_id)
    async with session_factory() as session:
        row = (
            await session.execute(
                text("SELECT calendar_provider,calendar_id,meet_link FROM interviews")
            )
        ).one()
        assert tuple(row) == (
            "google",
            "organizer@example.test",
            "https://meet.google.com/real-room-link",
        )
        assert await session.scalar(text("SELECT state FROM calendar_operations")) == "LINKED"


async def test_ambiguous_create_survives_rollback_and_is_recovered(
    invitation_world,
    session_factory,
    settings,
    monkeypatch,
):
    from app.core.exceptions import AppError
    from app.integrations.google_workspace.client import FakeGoogleWorkspace, GoogleWorkspaceError
    from app.modules.interviews.calendar_operations import CalendarOperationSweep

    class GoogleStub(FakeGoogleWorkspace):
        provider, calendar_id = "google", "organizer@example.test"

        async def create_event(self, email, start, end, title, *, event_id):
            self.events[event_id] = (email, start, end)
            raise GoogleWorkspaceError("calendar_network_error")

    google = GoogleStub()
    world, application_id = invitation_world
    with pytest.raises(AppError):
        await invoke(session_factory, settings, google, world, application_id)
    async with session_factory.begin() as session:
        assert await session.scalar(text("SELECT count(*) FROM interviews")) == 0
        assert await session.scalar(text("SELECT state FROM calendar_operations")) == "CREATING"
        await session.execute(text("UPDATE calendar_operations SET next_attempt_at='2000-01-01'"))
    assert await CalendarOperationSweep(session_factory, google).run() == 1
    assert google.events == {}
    async with session_factory() as session:
        assert await session.scalar(text("SELECT state FROM calendar_operations")) == "CLEANED"


async def test_recovery_does_not_delete_linked_or_locked_application_events(
    invitation_world,
    session_factory,
):
    from app.integrations.google_workspace.client import FakeGoogleWorkspace
    from app.modules.interviews.calendar_operations import CalendarOperationSweep

    google = FakeGoogleWorkspace()
    _, application_id = invitation_world
    async with session_factory.begin() as session:
        await session.execute(
            text(
                "INSERT INTO calendar_operations(event_id,provider,calendar_id,application_id) "
                "VALUES('protected','fake','local',:app)"
            ),
            {"app": application_id},
        )
    async with session_factory.begin() as held:
        await held.execute(
            text("SELECT id FROM applications WHERE id=:id FOR UPDATE"), {"id": application_id}
        )
        await CalendarOperationSweep(session_factory, google).run()
    assert not google.cancelled


async def test_cleanup_retries_then_clears_pending_flag(invitation_world, session_factory):
    from app.integrations.google_workspace.client import FakeGoogleWorkspace
    from app.modules.interviews.calendar_operations import CalendarOperationSweep, queue_cleanup

    google = FakeGoogleWorkspace()
    _, application_id = invitation_world
    async with session_factory.begin() as session:
        await queue_cleanup(session, application_id, "old", "fake", "local")
    google.fail_cancel = True
    await CalendarOperationSweep(session_factory, google).run()
    async with session_factory.begin() as session:
        assert await session.scalar(text("SELECT attempts FROM calendar_operations")) == 1
        assert await session.scalar(text("SELECT state FROM calendar_operations")) == "CLEANUP"
        await session.execute(text("UPDATE calendar_operations SET next_attempt_at='2000-01-01'"))
    google.fail_cancel = False
    assert await CalendarOperationSweep(session_factory, google).run() == 1
