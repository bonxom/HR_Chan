"""OAuth 2.0 for the organizer account that owns interview and probation events.

The refresh token comes from a one-time consent (`app.cli google-authorize`); the
adapter trades it for short-lived access tokens. Token values and Google's error bodies
are never logged or put into exception messages.
"""

import asyncio
import secrets
import sys
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx

from app.integrations.google_workspace.client import GoogleWorkspaceError

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
CONSENT_WAIT_SECONDS = 300
CALENDAR_SCOPES = (
    "https://www.googleapis.com/auth/calendar.events",
    "https://www.googleapis.com/auth/calendar.events.readonly",
)


def consent_url(client_id: str, redirect_uri: str, state: str) -> str:
    query = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": " ".join(CALENDAR_SCOPES),
        "access_type": "offline",
        "prompt": "consent",
        "state": state,
    }
    return f"{AUTH_URL}?{urlencode(query)}"


async def _token_request(client: httpx.AsyncClient, form: dict, error: str) -> dict:
    try:
        response = await client.post(TOKEN_URL, data=form)
    except httpx.HTTPError:
        raise GoogleWorkspaceError(error) from None
    if response.status_code != 200:
        raise GoogleWorkspaceError(error)
    try:
        payload = response.json()
    except ValueError:
        raise GoogleWorkspaceError(error) from None
    if not isinstance(payload, dict):
        raise GoogleWorkspaceError(error)
    return payload


async def exchange_code(
    client: httpx.AsyncClient, client_id: str, client_secret: str, code: str, redirect_uri: str
) -> str:
    payload = await _token_request(
        client,
        {
            "grant_type": "authorization_code",
            "code": code,
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": redirect_uri,
        },
        "code_exchange_failed",
    )
    token = payload.get("refresh_token")
    if not isinstance(token, str) or not token:
        raise GoogleWorkspaceError("no_refresh_token")
    return token


async def refresh_access_token(
    client: httpx.AsyncClient, client_id: str, client_secret: str, refresh_token: str
) -> tuple[str, int]:
    payload = await _token_request(
        client,
        {
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "client_id": client_id,
            "client_secret": client_secret,
        },
        "token_refresh_failed",
    )
    token = payload.get("access_token")
    lifetime = payload.get("expires_in", 3600)
    if not isinstance(token, str) or not token or not isinstance(lifetime, int):
        raise GoogleWorkspaceError("token_refresh_failed")
    return token, lifetime


def _wait_for_code(server: HTTPServer, state: str) -> str:
    received: dict[str, str] = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 (http.server API)
            query = parse_qs(urlsplit(self.path).query)
            if query.get("state") == [state] and query.get("code"):
                received["code"] = query["code"][0]
                body = "Đã cấp quyền. Bạn có thể đóng tab này."
            else:
                body = "Cấp quyền không thành công."
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(body.encode())

        def log_message(self, *args):  # keep the code out of the console
            return

    server.RequestHandlerClass = Handler
    deadline = time.monotonic() + CONSENT_WAIT_SECONDS
    while "code" not in received:
        if time.monotonic() > deadline:
            raise GoogleWorkspaceError("consent_timeout")
        server.handle_request()
    return received["code"]


async def authorize_interactively(client_id: str, client_secret: str) -> str:
    """Open the consent page, wait for the loopback redirect and return a refresh token."""
    server = HTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
    server.timeout = 5
    redirect_uri = f"http://127.0.0.1:{server.server_port}/"
    state = secrets.token_urlsafe(24)
    url = consent_url(client_id, redirect_uri, state)
    print(f"Mở trang sau để cấp quyền nếu trình duyệt không tự mở:\n{url}", file=sys.stderr)
    webbrowser.open(url)
    try:
        code = await asyncio.to_thread(_wait_for_code, server, state)
    finally:
        server.server_close()
    async with httpx.AsyncClient(timeout=10) as client:
        return await exchange_code(client, client_id, client_secret, code, redirect_uri)
