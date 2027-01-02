"""Single-organizer Calendar API adapter. No synthetic events or conference links."""

import asyncio
import time
from datetime import datetime
from urllib.parse import quote, urlparse
from uuid import uuid4
from zoneinfo import ZoneInfo

import httpx

from app.integrations.google_workspace.client import CalendarEvent, GoogleWorkspaceError

TOKEN_URL = "https://oauth2.googleapis.com/token"
CALENDARS_URL = "https://www.googleapis.com/calendar/v3/calendars/"


class GoogleCalendarWorkspace:
    provider = "google"

    def __init__(self, settings, *, transport=None, poll_delay=0.5):
        self.settings = settings
        if not settings.google_calendar_id or settings.google_calendar_id == "primary":
            raise ValueError("GOOGLE_CALENDAR_ID must identify the organizer calendar explicitly")
        self.calendar_id = settings.google_calendar_id
        self.events_url = CALENDARS_URL + quote(self.calendar_id, safe="") + "/events"
        self.transport = transport
        self.poll_delay = poll_delay
        self._token = ""
        self._expires = 0.0
        self._lock = asyncio.Lock()

    async def _access_token(self, client, rejected=None):
        async with self._lock:
            if self._token and self._token != rejected and time.monotonic() < self._expires:
                return self._token
            response = await client.post(
                TOKEN_URL,
                data={
                    "grant_type": "refresh_token",
                    "client_id": self.settings.google_client_id,
                    "client_secret": self.settings.google_client_secret.get_secret_value(),
                    "refresh_token": self.settings.google_refresh_token.get_secret_value(),
                },
            )
            data = self._json(response)
            token, lifetime = data.get("access_token"), data.get("expires_in")
            if not isinstance(token, str) or not token or not isinstance(lifetime, int):
                raise GoogleWorkspaceError("calendar_invalid_token_response")
            self._token, self._expires = token, time.monotonic() + max(0, lifetime - 60)
            return token

    @staticmethod
    def _json(response):
        if not response.is_success:
            raise GoogleWorkspaceError(f"calendar_http_{response.status_code}")
        try:
            data = response.json()
        except ValueError:
            raise GoogleWorkspaceError("calendar_invalid_response") from None
        if not isinstance(data, dict):
            raise GoogleWorkspaceError("calendar_invalid_response")
        return data

    async def _request(self, method, suffix="", *, allowed=(), **kwargs):
        try:
            async with asyncio.timeout(10), httpx.AsyncClient(transport=self.transport) as client:
                token = await self._access_token(client)
                for attempt in range(2):
                    response = await client.request(
                        method,
                        self.events_url + suffix,
                        headers={"Authorization": f"Bearer {token}"},
                        **kwargs,
                    )
                    if response.status_code == 401 and attempt == 0:
                        token = await self._access_token(client, rejected=token)
                        continue
                    if response.status_code in allowed:
                        return None
                    return self._json(response)
        except (TimeoutError, httpx.RequestError):
            raise GoogleWorkspaceError("calendar_network_error") from None

    @staticmethod
    def _moment(value, timezone):
        if "dateTime" in value:
            result = datetime.fromisoformat(value["dateTime"].replace("Z", "+00:00"))
            if result.utcoffset() is None:
                result = result.replace(tzinfo=ZoneInfo(value.get("timeZone", timezone)))
            return result
        return datetime.fromisoformat(value["date"]).replace(tzinfo=ZoneInfo(timezone))

    async def free_busy(self, emails, start, end):
        params = {
            "timeMin": start.isoformat(),
            "timeMax": end.isoformat(),
            "singleEvents": "true",
            "maxResults": "2500",
        }
        busy, seen = [], set()
        try:
            async with asyncio.timeout(30):
                while True:
                    data = await self._request("GET", params=params)
                    for event in data.get("items", []):
                        if (
                            event.get("status") == "cancelled"
                            or event.get("transparency") == "transparent"
                        ):
                            continue
                        private = event.get("extendedProperties", {}).get("private", {})
                        if (
                            private.get("app") == "hr-chan"
                            and private.get("interviewer")
                            and private.get("interviewer") not in emails
                        ):
                            continue
                        tz = data.get("timeZone", "Asia/Ho_Chi_Minh")
                        first, last = (
                            self._moment(event["start"], tz),
                            self._moment(event["end"], tz),
                        )
                        if first < end and last > start:
                            busy.append((first, last))
                    page = data.get("nextPageToken")
                    if not page:
                        return busy
                    if page in seen:
                        raise GoogleWorkspaceError("calendar_invalid_pagination")
                    seen.add(page)
                    params["pageToken"] = page
        except (KeyError, TypeError, ValueError, TimeoutError):
            raise GoogleWorkspaceError("calendar_invalid_availability") from None

    async def create_event(self, email, start, end, title, *, event_id=None):
        event_id = event_id or uuid4().hex
        suffix = "/" + quote(event_id, safe="")
        body = {
            "id": event_id,
            "summary": title,
            "start": {"dateTime": start.isoformat()},
            "end": {"dateTime": end.isoformat()},
            "extendedProperties": {"private": {"app": "hr-chan", "interviewer": email}},
            "conferenceData": {
                "createRequest": {
                    "requestId": event_id,
                    "conferenceSolutionKey": {"type": "hangoutsMeet"},
                }
            },
        }
        try:
            async with asyncio.timeout(25):
                data = await self._request(
                    "POST",
                    json=body,
                    params={"conferenceDataVersion": "1", "sendUpdates": "none"},
                    allowed=(409,),
                )
                if data is None:
                    data = await self._request("GET", suffix)
                    if (
                        data.get("extendedProperties", {}).get("private")
                        != body["extendedProperties"]["private"]
                    ):
                        raise GoogleWorkspaceError("calendar_event_identity_mismatch")
                for attempt in range(6):
                    conference = data.get("conferenceData", {})
                    status = conference.get("createRequest", {}).get("status", {}).get("statusCode")
                    if status == "failure":
                        raise GoogleWorkspaceError("calendar_conference_failed")
                    for entry in conference.get("entryPoints", []):
                        uri = entry.get("uri", "")
                        parsed = urlparse(uri)
                        if (
                            entry.get("entryPointType") == "video"
                            and parsed.scheme == "https"
                            and parsed.netloc == "meet.google.com"
                            and parsed.path not in ("", "/")
                        ):
                            return CalendarEvent(event_id, uri, self.provider, self.calendar_id)
                    if attempt < 5:
                        await asyncio.sleep(self.poll_delay)
                        data = await self._request("GET", suffix)
                raise GoogleWorkspaceError("calendar_conference_pending")
        except TimeoutError:
            raise GoogleWorkspaceError("calendar_conference_timeout") from None

    async def update_event(self, event_id, start, end):
        await self._request(
            "PATCH",
            "/" + quote(event_id, safe=""),
            params={"conferenceDataVersion": "1", "sendUpdates": "none"},
            json={"start": {"dateTime": start.isoformat()}, "end": {"dateTime": end.isoformat()}},
        )

    async def cancel_event(self, event_id):
        try:
            await self._request(
                "DELETE",
                "/" + quote(event_id, safe=""),
                params={"sendUpdates": "none"},
                allowed=(204,),
            )
        except GoogleWorkspaceError as exc:
            if str(exc) not in ("calendar_http_404", "calendar_http_410"):
                raise
            # An inaccessible calendar can also return 404. Only consider the event
            # already absent when this credential can still read the target calendar.
            await self._request("GET", params={"maxResults": "1"})

    @staticmethod
    def _all_day_body(first_day, last_day, title, description):
        from datetime import timedelta

        return {
            "summary": title,
            "description": description,
            "start": {"date": first_day.isoformat()},
            "end": {"date": (last_day + timedelta(days=1)).isoformat()},
            "transparency": "transparent",
        }

    async def create_all_day_event(self, email, first_day, last_day, title, description):
        body = self._all_day_body(first_day, last_day, title, description)
        body["extendedProperties"] = {"private": {"app": "hr-chan", "trainee": email}}
        result = await self._request("POST", json=body, params={"sendUpdates": "none"})
        if not isinstance(result.get("id"), str) or not result["id"]:
            raise GoogleWorkspaceError("calendar_invalid_response")
        return result["id"]

    async def update_all_day_event(self, event_id, first_day, last_day, title, description):
        try:
            await self._request(
                "PATCH",
                "/" + quote(event_id, safe=""),
                params={"sendUpdates": "none"},
                json=self._all_day_body(first_day, last_day, title, description),
            )
        except GoogleWorkspaceError as exc:
            if str(exc) == "calendar_http_404":
                await self._request("GET", params={"maxResults": "1"})
                raise GoogleWorkspaceError("not_found") from None
            raise
