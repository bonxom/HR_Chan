import json
import logging
from urllib.parse import parse_qs

import httpx
import pytest

from app.integrations.google_workspace.client import GoogleWorkspaceError
from app.integrations.google_workspace.mcp_client import PROTOCOL_VERSION, GoogleMcpClient
from app.integrations.google_workspace.oauth import TOKEN_URL

MCP_URL = "https://calendarmcp.googleapis.com/mcp/v1"


class FakeGoogle:
    """Token endpoint plus an MCP endpoint whose replies the test scripts."""

    def __init__(self, replies, *, lifetime=3599):
        self.replies = list(replies)
        self.lifetime = lifetime
        self.token_calls = 0
        self.mcp_requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if str(request.url) == TOKEN_URL:
            self.token_calls += 1
            form = parse_qs(request.content.decode())
            assert form["grant_type"] == ["refresh_token"]
            return httpx.Response(
                200,
                json={"access_token": f"token-{self.token_calls}", "expires_in": self.lifetime},
            )
        self.mcp_requests.append(request)
        reply = self.replies.pop(0)
        return reply(request) if callable(reply) else reply


def result(structured=None, *, text=None, is_error=False, request_id=1):
    content = [{"type": "text", "text": text if text is not None else json.dumps(structured)}]
    body = {"content": content, "isError": is_error}
    if structured is not None:
        body["structuredContent"] = structured
    return httpx.Response(200, json={"jsonrpc": "2.0", "id": request_id, "result": body})


def make(google, now=lambda: 0.0):
    http = httpx.AsyncClient(transport=httpx.MockTransport(google))
    return GoogleMcpClient(MCP_URL, "cid", "secret", "refresh", timeout=5, http=http, monotonic=now)


async def test_call_tool_sends_json_rpc_with_bearer_token():
    google = FakeGoogle([result({"id": "evt"})])
    client = make(google)

    assert await client.call_tool("create_event", {"summary": "x"}) == {"id": "evt"}

    request = google.mcp_requests[0]
    body = json.loads(request.content)
    assert body["jsonrpc"] == "2.0"
    assert body["method"] == "tools/call"
    assert body["params"] == {"name": "create_event", "arguments": {"summary": "x"}}
    assert request.headers["authorization"] == "Bearer token-1"
    assert "text/event-stream" in request.headers["accept"]
    assert request.headers["mcp-protocol-version"] == PROTOCOL_VERSION


async def test_text_content_is_parsed_when_there_is_no_structured_content():
    google = FakeGoogle([result(text=json.dumps({"events": []}))])
    assert await make(google).call_tool("list_events", {}) == {"events": []}


async def test_sse_response_is_read():
    payload = {"jsonrpc": "2.0", "id": 1, "result": {"structuredContent": {"id": "e1"}}}
    sse = f"event: message\ndata: {json.dumps(payload)}\n\n"
    reply = httpx.Response(200, text=sse, headers={"content-type": "text/event-stream"})
    assert await make(FakeGoogle([reply])).call_tool("get_event", {}) == {"id": "e1"}


async def test_token_is_reused_until_shortly_before_expiry():
    clock = {"now": 0.0}
    google = FakeGoogle([result({}), result({}), result({})], lifetime=3600)
    client = make(google, now=lambda: clock["now"])

    await client.call_tool("list_events", {})
    clock["now"] = 3500.0
    await client.call_tool("list_events", {})
    assert google.token_calls == 1
    clock["now"] = 3545.0  # within 60 s of expiry
    await client.call_tool("list_events", {})
    assert google.token_calls == 2


async def test_unauthorized_refreshes_once_and_retries():
    google = FakeGoogle([httpx.Response(401), result({"ok": True})])
    client = make(google)

    assert await client.call_tool("list_events", {}) == {"ok": True}
    assert google.token_calls == 2
    assert google.mcp_requests[1].headers["authorization"] == "Bearer token-2"


async def test_second_unauthorized_raises():
    google = FakeGoogle([httpx.Response(401), httpx.Response(401)])
    with pytest.raises(GoogleWorkspaceError, match="unauthorized"):
        await make(google).call_tool("list_events", {})


@pytest.mark.parametrize(
    ("reply", "code"),
    [
        (result(text="Event not found (404)", is_error=True), "not_found"),
        (result(text="Requested entity was deleted", is_error=True), "not_found"),
        (result(text="Permission denied", is_error=True), "tool_error"),
        (
            httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "error": {"code": -32602}}),
            "rpc_error",
        ),
        (httpx.Response(503), "http_503"),
        (httpx.Response(200, text="not json"), "invalid_response"),
    ],
)
async def test_failures_raise_short_codes(reply, code):
    with pytest.raises(GoogleWorkspaceError) as caught:
        await make(FakeGoogle([reply])).call_tool("delete_event", {"eventId": "e"})
    assert str(caught.value) == code


async def test_timeout_raises():
    def slow(request):
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(GoogleWorkspaceError, match="timeout"):
        await make(FakeGoogle([slow])).call_tool("list_events", {})


async def test_approval_request_is_declined():
    ask = {
        "jsonrpc": "2.0",
        "id": "srv-1",
        "method": "elicitation/create",
        "params": {"message": "Allow delete?"},
    }
    sse = f"event: message\ndata: {json.dumps(ask)}\n\n"
    reply = httpx.Response(200, text=sse, headers={"content-type": "text/event-stream"})
    with pytest.raises(GoogleWorkspaceError, match="approval_required"):
        await make(FakeGoogle([reply])).call_tool("delete_event", {"eventId": "e"})


async def test_arguments_and_results_are_not_logged(caplog):
    caplog.set_level(logging.DEBUG)
    google = FakeGoogle([result(text="secret-result-text", is_error=True)])
    with pytest.raises(GoogleWorkspaceError):
        await make(google).call_tool("create_event", {"summary": "secret-argument"})
    assert "secret-argument" not in caplog.text
    assert "secret-result-text" not in caplog.text
    assert "token-1" not in caplog.text
