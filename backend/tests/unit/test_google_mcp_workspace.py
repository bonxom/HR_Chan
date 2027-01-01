from datetime import UTC, date, datetime

import pytest

from app.core.config import Settings
from app.integrations.factories import build_google_workspace
from app.integrations.google_workspace.client import GoogleWorkspaceError
from app.integrations.google_workspace.mcp_workspace import McpGoogleWorkspace
from app.integrations.google_workspace.sqlite_fake import SqliteFakeGoogleWorkspace

START = datetime(2026, 12, 28, 2, 0, tzinfo=UTC)  # 09:00 Hà Nội
END = datetime(2026, 12, 28, 3, 0, tzinfo=UTC)


class StubClient:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls: list[tuple[str, dict]] = []

    async def call_tool(self, name, arguments):
        self.calls.append((name, arguments))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def meet_event(event_id="evt-1", uri="https://meet.google.com/aaa-bbbb-ccc"):
    return {"id": event_id, "conferenceData": {"videoEntryPoint": {"uri": uri}}}


async def test_create_event_sends_interview_without_candidate_data():
    client = StubClient(meet_event())
    event = await McpGoogleWorkspace(client).create_event(
        "interviewer@sis.hust.edu.vn", START, END, "Backend Developer"
    )

    assert (event.event_id, event.meet_link) == ("evt-1", "https://meet.google.com/aaa-bbbb-ccc")
    name, arguments = client.calls[0]
    assert name == "create_event"
    assert arguments == {
        "calendarId": "primary",
        "summary": "Phỏng vấn – Backend Developer",
        "startTime": "2026-12-28T09:00:00",
        "endTime": "2026-12-28T10:00:00",
        "timeZone": "Asia/Ho_Chi_Minh",
        "attendees": [{"email": "interviewer@sis.hust.edu.vn"}],
        "addGoogleMeetUrl": True,
        "notificationLevel": "NONE",
    }


async def test_create_event_accepts_wrapped_event_and_legacy_meet_field():
    client = StubClient({"event": {"id": "e2", "conferenceUrl": "https://meet.google.com/x"}})
    event = await McpGoogleWorkspace(client).create_event("a@b.vn", START, END, "QA")
    assert (event.event_id, event.meet_link) == ("e2", "https://meet.google.com/x")


async def test_create_event_without_meet_link_removes_the_event_and_fails():
    client = StubClient({"id": "e3"}, {})
    with pytest.raises(GoogleWorkspaceError, match="meet_link_missing"):
        await McpGoogleWorkspace(client).create_event("a@b.vn", START, END, "QA")
    assert client.calls[1] == (
        "delete_event",
        {"calendarId": "primary", "eventId": "e3", "notificationLevel": "NONE"},
    )


async def test_free_busy_pages_and_keeps_only_busy_events():
    page_one = {
        "events": [
            {
                "id": "a",
                "status": "confirmed",
                "start": {"dateTime": "2026-12-28T09:30:00+07:00"},
                "end": {"dateTime": "2026-12-28T10:30:00+07:00"},
            },
            {
                "id": "b",
                "status": "cancelled",
                "start": {"dateTime": "2026-12-28T11:00:00+07:00"},
                "end": {"dateTime": "2026-12-28T12:00:00+07:00"},
            },
        ],
        "nextPageToken": "p2",
    }
    page_two = {
        "events": [
            {
                "id": "c",
                "availability": "FREE",
                "start": {"dateTime": "2026-12-28T13:00:00+07:00"},
                "end": {"dateTime": "2026-12-28T14:00:00+07:00"},
            },
            {
                "id": "d",
                "start": {"dateTime": "2026-12-28T15:00:00", "timeZone": "Asia/Ho_Chi_Minh"},
                "end": {"dateTime": "2026-12-28T16:00:00", "timeZone": "Asia/Ho_Chi_Minh"},
            },
        ]
    }
    client = StubClient(page_one, page_two)
    day_start = datetime(2026, 12, 28, 1, 0, tzinfo=UTC)
    day_end = datetime(2026, 12, 28, 11, 0, tzinfo=UTC)

    busy = await McpGoogleWorkspace(client).free_busy(["iv@x.vn"], day_start, day_end)

    assert busy == [
        (datetime(2026, 12, 28, 2, 30, tzinfo=UTC), datetime(2026, 12, 28, 3, 30, tzinfo=UTC)),
        (datetime(2026, 12, 28, 8, 0, tzinfo=UTC), datetime(2026, 12, 28, 9, 0, tzinfo=UTC)),
    ]
    first, second = client.calls
    assert first == (
        "list_events",
        {
            "calendarId": "iv@x.vn",
            "startTime": "2026-12-28T08:00:00",
            "endTime": "2026-12-28T18:00:00",
            "timeZone": "Asia/Ho_Chi_Minh",
            "pageSize": 250,
        },
    )
    assert second[1]["pageToken"] == "p2"


async def test_all_day_event_blocks_the_whole_company_day():
    client = StubClient(
        {"events": [{"id": "x", "start": {"date": "2026-12-28"}, "end": {"date": "2026-12-29"}}]}
    )
    busy = await McpGoogleWorkspace(client).free_busy(["iv@x.vn"], START, END)
    assert busy == [
        (datetime(2026, 12, 27, 17, 0, tzinfo=UTC), datetime(2026, 12, 28, 17, 0, tzinfo=UTC))
    ]


async def test_free_busy_with_no_emails_makes_no_call():
    client = StubClient()
    assert await McpGoogleWorkspace(client).free_busy([], START, END) == []
    assert client.calls == []


async def test_unreadable_calendar_raises_instead_of_reporting_free():
    client = StubClient(GoogleWorkspaceError("tool_error"))
    with pytest.raises(GoogleWorkspaceError):
        await McpGoogleWorkspace(client).free_busy(["iv@x.vn"], START, END)


async def test_cancel_event_deletes_and_ignores_missing_event():
    client = StubClient({}, GoogleWorkspaceError("not_found"))
    workspace = McpGoogleWorkspace(client)
    await workspace.cancel_event("e1")
    await workspace.cancel_event("gone")
    assert client.calls[0] == (
        "delete_event",
        {"calendarId": "primary", "eventId": "e1", "notificationLevel": "NONE"},
    )


async def test_cancel_event_propagates_other_failures():
    client = StubClient(GoogleWorkspaceError("approval_required"))
    with pytest.raises(GoogleWorkspaceError, match="approval_required"):
        await McpGoogleWorkspace(client).cancel_event("e1")


async def test_update_event_moves_the_event():
    client = StubClient({})
    await McpGoogleWorkspace(client).update_event("e1", START, END)
    assert client.calls[0] == (
        "update_event",
        {
            "calendarId": "primary",
            "eventId": "e1",
            "startTime": "2026-12-28T09:00:00",
            "endTime": "2026-12-28T10:00:00",
            "timeZone": "Asia/Ho_Chi_Minh",
            "notificationLevel": "NONE",
        },
    )


def test_factory_picks_mcp_when_configured_and_fake_only_when_explicit(tmp_path):
    fake = build_google_workspace(
        Settings(_env_file=None, calendar_provider="fake", fake_google_db_path=tmp_path / "g.db")
    )
    assert isinstance(fake, SqliteFakeGoogleWorkspace)

    real = build_google_workspace(
        Settings(
            _env_file=None,
            google_calendar_mcp_url="https://calendarmcp.googleapis.com/mcp/v1",
            google_oauth_client_id="cid",
            google_oauth_client_secret="secret",
            google_oauth_refresh_token="refresh",
        )
    )
    assert isinstance(real, McpGoogleWorkspace)


async def test_all_day_event_is_created_for_the_trainee():
    client = StubClient({"id": "task-evt"})
    event_id = await McpGoogleWorkspace(client).create_all_day_event(
        "trainee@sis.hust.edu.vn",
        date(2026, 12, 28),
        date(2026, 12, 30),
        "Thử việc: Viết API",
        "Hạn nộp 17:00 30/12/2026",
    )
    assert event_id == "task-evt"
    assert client.calls[0] == (
        "create_event",
        {
            "calendarId": "primary",
            "summary": "Thử việc: Viết API",
            "description": "Hạn nộp 17:00 30/12/2026",
            "startTime": "2026-12-28",
            "endTime": "2026-12-31",
            "allDay": True,
            "timeZone": "Asia/Ho_Chi_Minh",
            "attendees": [{"email": "trainee@sis.hust.edu.vn"}],
            "notificationLevel": "NONE",
        },
    )


async def test_all_day_event_is_updated_in_place():
    client = StubClient({})
    await McpGoogleWorkspace(client).update_all_day_event(
        "task-evt", date(2026, 12, 29), date(2026, 12, 29), "Thử việc: API v2", "Mô tả"
    )
    assert client.calls[0] == (
        "update_event",
        {
            "calendarId": "primary",
            "eventId": "task-evt",
            "summary": "Thử việc: API v2",
            "description": "Mô tả",
            "startTime": "2026-12-29",
            "endTime": "2026-12-30",
            "allDay": True,
            "timeZone": "Asia/Ho_Chi_Minh",
            "notificationLevel": "NONE",
        },
    )
