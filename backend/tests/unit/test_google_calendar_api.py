import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from app.core.config import Settings
from app.integrations.factories import build_google_workspace
from app.integrations.google_workspace.client import GoogleWorkspaceError

START = datetime(2027, 1, 12, 3, tzinfo=UTC)
END = START + timedelta(hours=1)


async def test_direct_adapter_supports_probation_all_day_events():
    calls = []

    def respond(request):
        calls.append(request)
        return httpx.Response(200, json={"id": "task-event"})

    google = adapter(respond)
    event_id = await google.create_all_day_event(
        "trainee@example.test", START.date(), END.date(), "Task", "Description"
    )
    assert event_id == "task-event"
    await google.update_all_day_event(event_id, START.date(), END.date(), "Updated", "Details")
    assert [r.method for r in calls] == ["POST", "PATCH"]
    for request in calls:
        body = json.loads(request.content)
        assert body["start"] == {"date": START.date().isoformat()}
        assert body["end"] == {"date": (END.date() + timedelta(days=1)).isoformat()}
        assert body["transparency"] == "transparent"
        assert request.url.params["sendUpdates"] == "none"


def config(**kwargs):
    return Settings(
        _env_file=None,
        calendar_provider="google",
        google_client_id="client",
        google_client_secret="secret",
        google_refresh_token="refresh",
        google_calendar_id="organizer@example.test",
        **kwargs,
    )


async def test_disabled_and_unconfigured_are_not_fake():
    for settings in (
        Settings(_env_file=None),
        Settings(_env_file=None, calendar_provider="google"),
    ):
        with pytest.raises(GoogleWorkspaceError):
            await build_google_workspace(settings).free_busy(["one"], START, END)


def adapter(respond):
    from app.integrations.google_workspace.google_api import GoogleCalendarWorkspace

    def route(request):
        if request.url.path == "/token":
            return httpx.Response(200, json={"access_token": "access", "expires_in": 3600})
        return respond(request)

    return GoogleCalendarWorkspace(config(), transport=httpx.MockTransport(route), poll_delay=0)


async def test_create_polls_and_returns_actual_meet():
    calls = []

    def respond(request):
        calls.append(request)
        if request.method == "POST":
            body = json.loads(request.content)
            assert body["id"] == "a" * 32
            assert body["extendedProperties"]["private"]["interviewer"] == "one"
            assert request.url.params["conferenceDataVersion"] == "1"
            assert "attendees" not in body
            return httpx.Response(
                200,
                json={
                    "id": body["id"],
                    "conferenceData": {"createRequest": {"status": {"statusCode": "pending"}}},
                },
            )
        return httpx.Response(
            200,
            json={
                "id": "a" * 32,
                "conferenceData": {
                    "createRequest": {"status": {"statusCode": "success"}},
                    "entryPoints": [
                        {"entryPointType": "video", "uri": "https://meet.google.com/real-room-link"}
                    ],
                },
            },
        )

    event = await adapter(respond).create_event("one", START, END, "Interview", event_id="a" * 32)
    assert event.meet_link == "https://meet.google.com/real-room-link"
    assert event.provider == "google"
    assert len(calls) == 2


@pytest.mark.parametrize("status", ["pending", "failure"])
async def test_missing_conference_never_succeeds(status):
    def respond(request):
        return httpx.Response(
            200, json={"conferenceData": {"createRequest": {"status": {"statusCode": status}}}}
        )

    with pytest.raises(GoogleWorkspaceError):
        await adapter(respond).create_event("one", START, END, "Interview")


async def test_availability_filters_ownership_and_reads_all_pages():
    def event(owner=None, **extra):
        result = {
            "start": {"dateTime": START.isoformat()},
            "end": {"dateTime": END.isoformat()},
            **extra,
        }
        if owner:
            result["extendedProperties"] = {"private": {"app": "hr-chan", "interviewer": owner}}
        return result

    def respond(request):
        assert request.url.params["singleEvents"] == "true"
        if "pageToken" not in request.url.params:
            return httpx.Response(
                200,
                json={
                    "items": [
                        event("other"),
                        event("one"),
                        event(transparency="transparent"),
                        event(status="cancelled"),
                    ],
                    "nextPageToken": "next",
                },
            )
        return httpx.Response(
            200,
            json={
                "timeZone": "Asia/Ho_Chi_Minh",
                "items": [{"start": {"date": "2027-01-12"}, "end": {"date": "2027-01-13"}}],
            },
        )

    busy = await adapter(respond).free_busy(["one"], START, END)
    assert len(busy) == 2
    assert busy[0] == (START, END)
    assert busy[1][0].hour == 0
    assert busy[1][0].utcoffset() == timedelta(hours=7)


@pytest.mark.parametrize("status", [401, 403, 429, 500])
async def test_provider_errors_fail_closed(status):
    with pytest.raises(GoogleWorkspaceError):
        await adapter(lambda _: httpx.Response(status, json={})).free_busy(["one"], START, END)


@pytest.mark.parametrize("status", [204, 404, 410])
async def test_cancellation_is_idempotent(status):
    def respond(request):
        if request.method == "GET":
            return httpx.Response(200, json={"items": []})
        return httpx.Response(status)

    await adapter(respond).cancel_event("a" * 32)


async def test_missing_calendar_access_is_not_successful_cancellation():
    with pytest.raises(GoogleWorkspaceError):
        await adapter(lambda _: httpx.Response(404)).cancel_event("a" * 32)


async def test_insert_conflict_recovers_same_owned_event():
    def respond(request):
        if request.method == "POST":
            return httpx.Response(409)
        return httpx.Response(
            200,
            json={
                "id": "a" * 32,
                "extendedProperties": {"private": {"app": "hr-chan", "interviewer": "one"}},
                "conferenceData": {
                    "entryPoints": [
                        {"entryPointType": "video", "uri": "https://meet.google.com/real-room-link"}
                    ]
                },
            },
        )

    event = await adapter(respond).create_event("one", START, END, "Interview", event_id="a" * 32)
    assert event.event_id == "a" * 32


async def test_refresh_after_401_and_cache_across_requests():
    from app.integrations.google_workspace.google_api import GoogleCalendarWorkspace

    tokens, requests = [], []

    def respond(request):
        if request.url.path == "/token":
            tokens.append(1)
            return httpx.Response(200, json={"access_token": f"t{len(tokens)}", "expires_in": 3600})
        requests.append(request.headers["Authorization"])
        if len(requests) == 1:
            return httpx.Response(401)
        return httpx.Response(200, json={"items": []})

    google = GoogleCalendarWorkspace(config(), transport=httpx.MockTransport(respond))
    await google.free_busy(["one"], START, END)
    await google.free_busy(["one"], START, END)
    assert len(tokens) == 2
    assert requests == ["Bearer t1", "Bearer t2", "Bearer t2"]


async def test_invalid_json_and_timeout_do_not_become_free_time():
    with pytest.raises(GoogleWorkspaceError):
        await adapter(lambda _: httpx.Response(200, content=b"broken")).free_busy(
            ["one"], START, END
        )

    def timeout(request):
        raise httpx.ReadTimeout("sensitive provider message")

    with pytest.raises(GoogleWorkspaceError, match="^calendar_network_error$"):
        await adapter(timeout).free_busy(["one"], START, END)


async def test_expanded_slot_search_reads_google_once():
    from datetime import time
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from app.core.interview_scheduler import InterviewScheduler

    google = SimpleNamespace(provider="google", free_busy=AsyncMock(return_value=[]))
    scheduler = InterviewScheduler(SimpleNamespace(scalar=AsyncMock(return_value=None)), google)
    scheduler.calendar = AsyncMock(return_value=(time(8), time(17), set()))
    scheduler.earliest = AsyncMock(return_value=START.date())
    scheduler.duration = AsyncMock(return_value=timedelta(hours=1))
    slots = await scheduler.free_slots(SimpleNamespace(id="one"), START.date(), START.date(), START)
    assert len(slots) > 1
    google.free_busy.assert_awaited_once()
