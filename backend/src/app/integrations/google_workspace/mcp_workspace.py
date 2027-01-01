"""``IGoogleWorkspace`` over Google's Calendar MCP server.

Events live on the organizer account's primary calendar with the interviewer (or the
trainee) as attendee. Google sends no notifications: the app emails people itself. No
candidate data is sent to Google.
"""

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from app.core.clock import COMPANY_TZ
from app.integrations.google_workspace.client import CalendarEvent, GoogleWorkspaceError

TIME_ZONE = "Asia/Ho_Chi_Minh"
PAGE_SIZE = 250
MAX_PAGES = 20


def _local(value: datetime) -> str:
    if value.utcoffset() is None:
        raise GoogleWorkspaceError("invalid_calendar_time")
    return value.astimezone(COMPANY_TZ).replace(tzinfo=None).isoformat(timespec="seconds")


def _meet_link(event: dict) -> str | None:
    conference = event.get("conferenceData")
    if isinstance(conference, dict):
        entry = conference.get("videoEntryPoint")
        if isinstance(entry, dict) and isinstance(entry.get("uri"), str):
            return entry["uri"]
    for key in ("conferenceUrl", "hangoutLink"):
        if isinstance(event.get(key), str):
            return event[key]
    return None


def _event(result: dict) -> dict:
    wrapped = result.get("event")
    return wrapped if isinstance(wrapped, dict) else result


def _moment(value: object) -> datetime:
    if not isinstance(value, dict):
        raise GoogleWorkspaceError("invalid_response")
    if isinstance(value.get("dateTime"), str):
        moment = datetime.fromisoformat(value["dateTime"])
        if moment.utcoffset() is None:
            zone = value.get("timeZone")
            moment = moment.replace(tzinfo=ZoneInfo(zone) if isinstance(zone, str) else COMPANY_TZ)
        return moment
    if isinstance(value.get("date"), str):
        # All-day: busy from midnight of the first day to midnight after the last (the
        # end date Google returns is already exclusive).
        day = date.fromisoformat(value["date"])
        return datetime.combine(day, time.min, COMPANY_TZ)
    raise GoogleWorkspaceError("invalid_response")


def _is_busy(event: dict) -> bool:
    if str(event.get("status", "")).lower() == "cancelled":
        return False
    if str(event.get("availability", "")).lower() == "free":
        return False
    return str(event.get("transparency", "")).lower() != "transparent"


class McpGoogleWorkspace:
    provider = "mcp"

    def __init__(self, client, *, calendar_id: str = "primary") -> None:
        self.client = client
        self.calendar_id = calendar_id

    async def free_busy(self, emails, start, end):
        intervals: list[tuple[datetime, datetime]] = []
        for email in emails:
            arguments = {
                "calendarId": email,
                "startTime": _local(start),
                "endTime": _local(end),
                "timeZone": TIME_ZONE,
                "pageSize": PAGE_SIZE,
            }
            for _ in range(MAX_PAGES):
                page = await self.client.call_tool("list_events", arguments)
                events = page.get("events") or []
                if not isinstance(events, list):
                    raise GoogleWorkspaceError("invalid_response")
                for event in events:
                    if not isinstance(event, dict) or not _is_busy(event):
                        continue
                    first = _moment(event.get("start"))
                    last = _moment(event.get("end"))
                    if first < end and last > start:
                        intervals.append((first, last))
                token = page.get("nextPageToken")
                if not isinstance(token, str) or not token:
                    break
                arguments = {**arguments, "pageToken": token}
            else:
                raise GoogleWorkspaceError("too_many_events")
        return intervals

    async def create_event(self, email, start, end, title):
        result = await self.client.call_tool(
            "create_event",
            {
                "calendarId": self.calendar_id,
                "summary": f"Phỏng vấn – {title}",
                "startTime": _local(start),
                "endTime": _local(end),
                "timeZone": TIME_ZONE,
                "attendees": [{"email": email}],
                "addGoogleMeetUrl": True,
                "notificationLevel": "NONE",
            },
        )
        event = _event(result)
        event_id = event.get("id")
        if not isinstance(event_id, str) or not event_id:
            raise GoogleWorkspaceError("invalid_response")
        link = _meet_link(event)
        if link is None:
            try:
                await self.cancel_event(event_id)
            except GoogleWorkspaceError:
                pass  # The caller's orphan handling never sees this id; nothing else to do.
            raise GoogleWorkspaceError("meet_link_missing")
        return CalendarEvent(event_id, link, self.provider, self.calendar_id)

    async def update_event(self, event_id, start, end):
        await self.client.call_tool(
            "update_event",
            {
                "calendarId": self.calendar_id,
                "eventId": event_id,
                "startTime": _local(start),
                "endTime": _local(end),
                "timeZone": TIME_ZONE,
                "notificationLevel": "NONE",
            },
        )

    async def cancel_event(self, event_id):
        try:
            await self.client.call_tool(
                "delete_event",
                {"calendarId": self.calendar_id, "eventId": event_id, "notificationLevel": "NONE"},
            )
        except GoogleWorkspaceError as exc:
            if str(exc) != "not_found":
                raise

    async def create_all_day_event(self, email, first_day, last_day, title, description):
        result = await self.client.call_tool(
            "create_event",
            {
                "calendarId": self.calendar_id,
                "summary": title,
                "description": description,
                **_all_day(first_day, last_day),
                "attendees": [{"email": email}],
                "notificationLevel": "NONE",
            },
        )
        event_id = _event(result).get("id")
        if not isinstance(event_id, str) or not event_id:
            raise GoogleWorkspaceError("invalid_response")
        return event_id

    async def update_all_day_event(self, event_id, first_day, last_day, title, description):
        await self.client.call_tool(
            "update_event",
            {
                "calendarId": self.calendar_id,
                "eventId": event_id,
                "summary": title,
                "description": description,
                **_all_day(first_day, last_day),
                "notificationLevel": "NONE",
            },
        )


def _all_day(first_day: date, last_day: date) -> dict:
    # Google's all-day end date is exclusive.
    return {
        "startTime": first_day.isoformat(),
        "endTime": (last_day + timedelta(days=1)).isoformat(),
        "allDay": True,
        "timeZone": TIME_ZONE,
    }
