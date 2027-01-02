from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest


async def test_legacy_event_is_never_deleted_through_google():
    from app.modules.interviews.calendar_operations import cancel_owned_event

    google = SimpleNamespace(provider="google", calendar_id="primary", cancel_event=AsyncMock())
    await cancel_owned_event(google, "old-fake", "fake", "local")
    google.cancel_event.assert_not_called()


async def test_different_calendar_is_not_deleted():
    from app.integrations.google_workspace.client import GoogleWorkspaceError
    from app.modules.interviews.calendar_operations import cancel_owned_event

    google = SimpleNamespace(provider="google", calendar_id="primary", cancel_event=AsyncMock())
    with pytest.raises(GoogleWorkspaceError):
        await cancel_owned_event(google, "event", "google", "different")
    google.cancel_event.assert_not_called()


def test_event_provenance_and_recovery_schema():
    from app.modules.interviews.models import CalendarOperation, Interview

    assert "calendar_provider" in Interview.__table__.c
    assert "calendar_id" in Interview.__table__.c
    row = CalendarOperation(
        event_id="one",
        provider="google",
        calendar_id="primary",
        application_id=1,
        state="CREATING",
        next_attempt_at=datetime.now(UTC),
    )
    assert row.state == "CREATING"


def test_legacy_link_is_not_exposed():
    from app.modules.interviews.calendar_operations import public_meet_link

    assert (
        public_meet_link(
            SimpleNamespace(
                calendar_provider="fake", meet_link="https://meet.google.com/abc-defg-hij"
            )
        )
        is None
    )
    assert (
        public_meet_link(
            SimpleNamespace(calendar_provider="google", meet_link="https://meet.google.com/real")
        )
        == "https://meet.google.com/real"
    )
