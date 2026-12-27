import json
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from app.cli import main
from app.core.config import Settings
from app.integrations.google_workspace.client import GoogleWorkspaceError
from app.integrations.google_workspace.oauth import (
    CALENDAR_SCOPES,
    consent_url,
    exchange_code,
    refresh_access_token,
)


def test_consent_url_asks_for_offline_calendar_access() -> None:
    url = consent_url("cid", "http://127.0.0.1:8765/", "state-1")
    parts = urlsplit(url)
    query = parse_qs(parts.query)
    assert parts.netloc == "accounts.google.com"
    assert query["client_id"] == ["cid"]
    assert query["redirect_uri"] == ["http://127.0.0.1:8765/"]
    assert query["response_type"] == ["code"]
    assert query["access_type"] == ["offline"]
    assert query["prompt"] == ["consent"]
    assert query["state"] == ["state-1"]
    assert query["scope"][0].split() == list(CALENDAR_SCOPES)
    assert "https://www.googleapis.com/auth/calendar.events" in CALENDAR_SCOPES


async def test_exchange_code_returns_refresh_token() -> None:
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(parse_qs(request.content.decode()))
        return httpx.Response(
            200, json={"access_token": "a", "refresh_token": "r", "expires_in": 3599}
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        token = await exchange_code(client, "cid", "secret", "the-code", "http://127.0.0.1:1/")
    assert token == "r"
    assert seen["grant_type"] == ["authorization_code"]
    assert seen["code"] == ["the-code"]


async def test_exchange_without_refresh_token_fails() -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json={"access_token": "a"}))
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(GoogleWorkspaceError, match="no_refresh_token"):
            await exchange_code(client, "cid", "secret", "code", "http://127.0.0.1:1/")


async def test_refresh_access_token_returns_token_and_lifetime() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        form = parse_qs(request.content.decode())
        assert form["grant_type"] == ["refresh_token"]
        assert form["refresh_token"] == ["r"]
        return httpx.Response(200, json={"access_token": "fresh", "expires_in": 3599})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        token, lifetime = await refresh_access_token(client, "cid", "secret", "r")
    assert (token, lifetime) == ("fresh", 3599)


async def test_refresh_rejected_by_google_raises_without_details() -> None:
    transport = httpx.MockTransport(
        lambda request: httpx.Response(400, json={"error": "invalid_grant", "secret": "x"})
    )
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(GoogleWorkspaceError) as caught:
            await refresh_access_token(client, "cid", "secret", "r")
    assert str(caught.value) == "token_refresh_failed"


def test_cli_authorize_prints_refresh_token(monkeypatch, capsys) -> None:
    async def fake_authorize(client_id, client_secret):
        assert (client_id, client_secret) == ("cid", "secret")
        return "the-refresh-token"

    monkeypatch.setattr("app.cli.authorize_interactively", fake_authorize)
    settings = Settings(
        _env_file=None, google_oauth_client_id="cid", google_oauth_client_secret="secret"
    )
    assert main(["google-authorize"], settings=settings) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload == {"status": "ok", "refresh_token": "the-refresh-token"}


def test_cli_authorize_needs_client_credentials(capsys) -> None:
    assert main(["google-authorize"], settings=Settings(_env_file=None)) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload == {"status": "failed", "error_code": "oauth_client_not_configured"}
