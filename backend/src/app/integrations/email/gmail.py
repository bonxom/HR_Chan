"""Send-only Gmail API transport. The outbox owns bounded transient retries."""

import asyncio
import base64
import time

import httpx

from app.core.config import Settings
from app.core.email_address import normalize_mailbox
from app.integrations.email.errors import PermanentEmailError, TemporaryEmailError
from app.integrations.email.message import EmailMessage, build_mime

TOKEN_URL = "https://oauth2.googleapis.com/token"
SEND_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"


def _response(response: httpx.Response) -> dict:
    try:
        result = response.json()
    except ValueError:
        result = {}
    if not isinstance(result, dict):
        result = {}
    if response.status_code == 403:
        error = result.get("error")
        details = error.get("errors", []) if isinstance(error, dict) else []
        quota = {
            "rateLimitExceeded",
            "userRateLimitExceeded",
            "dailyLimitExceeded",
            "quotaExceeded",
        }
        if any(isinstance(item, dict) and item.get("reason") in quota for item in details):
            raise TemporaryEmailError("gmail_quota")
    if response.status_code in (408, 429) or response.status_code >= 500:
        raise TemporaryEmailError(f"gmail_{response.status_code}")
    if not response.is_success:
        raise PermanentEmailError(f"gmail_{response.status_code}")
    return result


class GmailApiEmailService:
    simulated = False

    def __init__(self, settings: Settings, *, transport=None):
        self.settings = settings
        self.transport = transport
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
            data = _response(response)
            token, lifetime = data.get("access_token"), data.get("expires_in")
            if not isinstance(token, str) or not token or not isinstance(lifetime, int):
                raise TemporaryEmailError("gmail_invalid_token_response")
            self._token = token
            self._expires = time.monotonic() + max(0, lifetime - 60)
            return token

    async def send(self, message: EmailMessage) -> None:
        try:
            recipient = normalize_mailbox(message.to)
        except ValueError:
            raise PermanentEmailError("invalid_recipient") from None
        mime = build_mime(message, recipient, self.settings)
        payload = {"raw": base64.urlsafe_b64encode(mime.as_bytes()).decode("ascii")}
        try:
            async with asyncio.timeout(10), httpx.AsyncClient(transport=self.transport) as client:
                token = await self._access_token(client)
                for attempt in range(2):
                    response = await client.post(
                        SEND_URL, json=payload, headers={"Authorization": f"Bearer {token}"}
                    )
                    if response.status_code == 401 and attempt == 0:
                        token = await self._access_token(client, rejected=token)
                        continue
                    if not _response(response).get("id"):
                        raise TemporaryEmailError("gmail_invalid_send_response")
                    return
        except (TimeoutError, httpx.TimeoutException):
            raise TemporaryEmailError("gmail_timeout") from None
        except httpx.RequestError:
            raise TemporaryEmailError("gmail_connection") from None
