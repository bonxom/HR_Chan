"""JSON-RPC client for Google's remote Calendar MCP server (Streamable HTTP).

Calls one tool per POST with an OAuth bearer token from the organizer account. Errors
become ``GoogleWorkspaceError`` with a short code; tool arguments, results and tokens
are never logged.
"""

import asyncio
import itertools
import json
import logging
import time
from collections.abc import Callable

import httpx

from app.integrations.google_workspace.client import GoogleWorkspaceError
from app.integrations.google_workspace.oauth import refresh_access_token

logger = logging.getLogger(__name__)

PROTOCOL_VERSION = "2026-07-28"
TOKEN_EARLY_REFRESH_SECONDS = 60
_NOT_FOUND_MARKERS = ("not found", "404", "410", "deleted")


class GoogleMcpClient:
    def __init__(
        self,
        url: str,
        client_id: str,
        client_secret: str,
        refresh_token: str,
        *,
        timeout: float,
        http: httpx.AsyncClient | None = None,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self.url = url
        self._client_id = client_id
        self._client_secret = client_secret
        self._refresh_token = refresh_token
        self._http = http or httpx.AsyncClient(timeout=timeout)
        self._monotonic = monotonic
        self._token: str | None = None
        self._expires_at = 0.0
        self._lock = asyncio.Lock()
        self._ids = itertools.count(1)

    async def call_tool(self, name: str, arguments: dict) -> dict:
        try:
            return await self._call(name, arguments)
        except GoogleWorkspaceError as exc:
            logger.warning("Calendar MCP tool %s failed: %s", name, exc)
            raise

    async def _call(self, name: str, arguments: dict) -> dict:
        token = await self._access_token()
        response = await self._post(name, arguments, token)
        if response.status_code == 401:
            token = await self._access_token(force=True, stale=token)
            response = await self._post(name, arguments, token)
            if response.status_code == 401:
                raise GoogleWorkspaceError("unauthorized")
        if response.status_code >= 400:
            raise GoogleWorkspaceError(f"http_{response.status_code}")
        return _tool_result(_rpc_messages(response))

    async def _post(self, name: str, arguments: dict, token: str) -> httpx.Response:
        body = {
            "jsonrpc": "2.0",
            "id": next(self._ids),
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        }
        try:
            return await self._http.post(
                self.url,
                json=body,
                headers={
                    "Authorization": f"Bearer {token}",
                    "Accept": "application/json, text/event-stream",
                    "MCP-Protocol-Version": PROTOCOL_VERSION,
                },
            )
        except httpx.TimeoutException:
            raise GoogleWorkspaceError("timeout") from None
        except httpx.HTTPError:
            raise GoogleWorkspaceError("network_error") from None

    async def _access_token(self, *, force: bool = False, stale: str | None = None) -> str:
        async with self._lock:
            fresh = self._token is not None and self._monotonic() < self._expires_at
            # Another caller may already have replaced the token that got a 401.
            if fresh and not (force and self._token == stale):
                return self._token
            token, lifetime = await refresh_access_token(
                self._http, self._client_id, self._client_secret, self._refresh_token
            )
            self._token = token
            self._expires_at = self._monotonic() + lifetime - TOKEN_EARLY_REFRESH_SECONDS
            return token


def _rpc_messages(response: httpx.Response) -> list[dict]:
    content_type = response.headers.get("content-type", "")
    try:
        if content_type.startswith("text/event-stream"):
            messages = [
                json.loads(line[5:].strip())
                for line in response.text.splitlines()
                if line.startswith("data:") and line[5:].strip()
            ]
        else:
            messages = [response.json()]
    except ValueError:
        raise GoogleWorkspaceError("invalid_response") from None
    if not messages or not all(isinstance(message, dict) for message in messages):
        raise GoogleWorkspaceError("invalid_response")
    return messages


def _tool_result(messages: list[dict]) -> dict:
    for message in messages:
        if "method" in message:
            # A server request (form elicitation) asks a person to approve the action;
            # a backend has nobody to ask, so the call is declined.
            raise GoogleWorkspaceError("approval_required")
        if "error" in message:
            raise GoogleWorkspaceError("rpc_error")
        result = message.get("result")
        if not isinstance(result, dict):
            continue
        if result.get("isError"):
            text = _text(result).lower()
            if any(marker in text for marker in _NOT_FOUND_MARKERS):
                raise GoogleWorkspaceError("not_found")
            raise GoogleWorkspaceError("tool_error")
        structured = result.get("structuredContent")
        if isinstance(structured, dict):
            return structured
        try:
            parsed = json.loads(_text(result) or "{}")
        except ValueError:
            raise GoogleWorkspaceError("invalid_response") from None
        if not isinstance(parsed, dict):
            raise GoogleWorkspaceError("invalid_response")
        return parsed
    raise GoogleWorkspaceError("invalid_response")


def _text(result: dict) -> str:
    parts = result.get("content")
    if not isinstance(parts, list):
        return ""
    return "".join(
        part.get("text", "")
        for part in parts
        if isinstance(part, dict) and part.get("type") == "text"
    )
