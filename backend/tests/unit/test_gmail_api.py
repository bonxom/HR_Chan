import base64
from email import message_from_bytes, policy

import httpx
import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.integrations.email.client import build_email_client
from app.integrations.email.errors import PermanentEmailError, TemporaryEmailError
from app.integrations.email.gmail import GmailApiEmailService
from app.integrations.email.message import EmailMessage
from app.integrations.email.service import build_email_service


def config():
    return Settings(
        _env_file=None,
        email_provider="gmail-api",
        google_client_id="client",
        google_client_secret="secret",
        google_refresh_token="refresh",
        mail_from_address="sender@example.org",
        mail_from_name="HR-Chan",
    )


def test_provider():
    with pytest.raises(ValidationError, match="GOOGLE_"):
        Settings(_env_file=None, email_provider="gmail-api")
    assert isinstance(build_email_client(config()), GmailApiEmailService)
    assert isinstance(build_email_service(config()), GmailApiEmailService)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "status,error", [(200, None), (429, TemporaryEmailError), (403, PermanentEmailError)]
)
async def test_send(status, error):
    import json

    calls = []

    def respond(request):
        calls.append(request.url.path)
        if request.url.path == "/token":
            return httpx.Response(200, json={"access_token": "token", "expires_in": 3600})
        if calls.count(request.url.path) == 1:
            return httpx.Response(401)
        mime = message_from_bytes(
            base64.urlsafe_b64decode(json.loads(request.content)["raw"]), policy=policy.default
        )
        assert mime["To"] == "demo+nv001@example.org"
        assert mime["From"] == "HR-Chan <sender@example.org>"
        assert mime.get_body(preferencelist=("html",)).get_content().strip() == "<p>Tiếng Việt</p>"
        return httpx.Response(status, json={"id": "sent"})

    service = GmailApiEmailService(config(), transport=httpx.MockTransport(respond))
    msg = EmailMessage("demo+nv001@example.org", "Thử", "Tiếng Việt", "<p>Tiếng Việt</p>")
    if error:
        with pytest.raises(error):
            await service.send(msg)
    else:
        await service.send(msg)
    assert calls.count("/token") == 2


@pytest.mark.asyncio
async def test_revoked_grant_never_sends_or_exposes_provider_response():
    def respond(request):
        assert request.url.path == "/token"
        return httpx.Response(400, json={"error": "invalid_grant", "error_description": "private"})

    service = GmailApiEmailService(config(), transport=httpx.MockTransport(respond))
    with pytest.raises(PermanentEmailError, match="^gmail_400$"):
        await service.send(EmailMessage("test@example.org", "Test", "text", ""))


@pytest.mark.asyncio
async def test_network_timeout_is_retryable():
    def respond(request):
        raise httpx.ReadTimeout("private")

    service = GmailApiEmailService(config(), transport=httpx.MockTransport(respond))
    with pytest.raises(TemporaryEmailError, match="^gmail_timeout$"):
        await service.send(EmailMessage("test@example.org", "Test", "text", ""))


@pytest.mark.parametrize("status,reason", [(403, "userRateLimitExceeded"), (503, "backendError")])
async def test_quota_and_server_errors_are_retryable(status, reason):
    def respond(request):
        if request.url.path == "/token":
            return httpx.Response(200, json={"access_token": "token", "expires_in": 3600})
        return httpx.Response(status, json={"error": {"errors": [{"reason": reason}]}})

    service = GmailApiEmailService(config(), transport=httpx.MockTransport(respond))
    with pytest.raises(TemporaryEmailError):
        await service.send(EmailMessage("test@example.org", "Test", "text", ""))


async def test_token_is_reused_and_refreshed_after_expiry(monkeypatch):
    from app.integrations.email import gmail

    current = 100.0
    monkeypatch.setattr(gmail.time, "monotonic", lambda: current)
    refreshes = []

    def respond(request):
        if request.url.path == "/token":
            refreshes.append(request)
            return httpx.Response(
                200, json={"access_token": f"token-{len(refreshes)}", "expires_in": 3600}
            )
        assert request.headers["Authorization"] == f"Bearer token-{len(refreshes)}"
        return httpx.Response(200, json={"id": "sent"})

    service = GmailApiEmailService(config(), transport=httpx.MockTransport(respond))
    message = EmailMessage("test@example.org", "Test", "text", "")
    await service.send(message)
    await service.send(message)
    assert len(refreshes) == 1
    current += 3601
    await service.send(message)
    assert len(refreshes) == 2
