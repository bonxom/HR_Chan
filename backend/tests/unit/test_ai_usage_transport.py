import asyncio
import json

import httpx
import pytest
from ai_usage_unit_support import RecordingMeter

from app.integrations.llm.metering import ai_call_context
from app.integrations.llm.openai_compatible import OpenAICompatibleScreeningLLM
from app.integrations.llm.screening import ScreeningProviderError
from app.modules.ai_usage.contracts import (
    AiAccountingUnavailable,
    AiBudgetDenied,
    CallContext,
    Capability,
)

CAP = Capability("deepseek_flash_text", 1048576, 16384, "max_tokens", True)


@pytest.fixture(autouse=True)
def actor_context():
    with ai_call_context(CallContext("WORKER", None)):
        yield


def llm(handler, meter):
    return OpenAICompatibleScreeningLLM(
        "https://ai.example.test/v1",
        "fake-key",
        "synthetic-model",
        transport=httpx.MockTransport(handler),
        meter=meter,
        capability=CAP,
    )


def response(content="{}"):
    return httpx.Response(
        200,
        json={
            "usage": {"prompt_tokens": 10, "completion_tokens": 2},
            "choices": [{"finish_reason": "stop", "message": {"content": content}}],
        },
    )


async def test_denial_never_sends():
    meter = RecordingMeter(deny=AiBudgetDenied())
    seen = []

    def handler(request):
        seen.append(request)
        return response()

    client = llm(handler, meter)
    try:
        with pytest.raises(AiBudgetDenied):
            await client.draft_job({})
        assert seen == []
    finally:
        await client.aclose()


async def test_output_cap_and_usage_before_content_validation():
    meter = RecordingMeter()

    def handler(request):
        assert json.loads(request.content)["max_tokens"] == 16384
        return response("invalid-json")

    client = llm(handler, meter)
    try:
        with pytest.raises(ScreeningProviderError):
            await client.draft_job({})
        assert meter.settlements[0]["usage"].input_tokens == 10
        assert meter.events[0][1]["operation"] == "job_draft"
    finally:
        await client.aclose()


@pytest.mark.parametrize("status", [429, 500, 401])
async def test_non_200_is_provisional(status):
    meter = RecordingMeter()
    client = llm(lambda request: httpx.Response(status), meter)
    try:
        with pytest.raises(ScreeningProviderError):
            await client.draft_job({})
        assert meter.settlements[0]["usage"] is None
    finally:
        await client.aclose()


async def test_failed_dispatch_does_not_send():
    meter = RecordingMeter(dispatch=False)
    seen = []

    def handler(request):
        seen.append(request)
        return response()

    client = llm(handler, meter)
    try:
        with pytest.raises(AiAccountingUnavailable):
            await client.draft_job({})
        assert seen == []
    finally:
        await client.aclose()


async def test_settlement_error_is_not_a_provider_error():
    meter = RecordingMeter(fail_settle=True)
    client = llm(lambda request: response(), meter)
    try:
        with pytest.raises(AiAccountingUnavailable):
            await client.draft_job({})
    finally:
        await client.aclose()


async def test_safe_reported_model_is_accounted():
    meter = RecordingMeter()

    def handler(request):
        reply = json.loads(response().content)
        reply["model"] = "reported-model-v1"
        return httpx.Response(200, json=reply)

    client = llm(handler, meter)
    try:
        await client.draft_job({})
        assert meter.settlements[0]["reported_model"] == "reported-model-v1"
    finally:
        await client.aclose()


async def test_cancelled_request_attempts_provisional_settlement():
    meter = RecordingMeter()
    started = asyncio.Event()

    async def handler(request):
        started.set()
        await asyncio.Event().wait()

    client = llm(handler, meter)
    task = asyncio.create_task(client.draft_job({}))
    await started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await client.aclose()
    assert meter.settlements[0]["usage"] is None
