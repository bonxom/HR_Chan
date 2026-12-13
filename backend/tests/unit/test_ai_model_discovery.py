import asyncio
from unittest.mock import AsyncMock

import httpx
import pytest
from ai_usage_unit_support import RecordingMeter

from app.core.config import Settings
from app.integrations.llm.capabilities import CapabilityDiscovery
from app.integrations.llm.metering import ai_call_context
from app.integrations.llm.openai_compatible import OpenAICompatibleScreeningLLM
from app.modules.ai_usage.contracts import AiBudgetUnverifiable, CallContext, Operation

MODEL = "th/deepseek-v4.1-flash:free"
METADATA = {
    "data": [
        {
            "id": MODEL,
            "context_length": 1000000,
            "capabilities": {"contextWindow": 1000000, "maxOutput": 128000},
        }
    ]
}


async def test_proxy_capabilities_are_discovered_and_concurrent_reads_share_one_lookup():
    fetch = AsyncMock(return_value=METADATA)
    discovery = CapabilityDiscovery("http://localhost:20128/v1", MODEL, fetch)
    first, second = await asyncio.gather(discovery.get(), discovery.get())
    assert first == second and first.ready
    assert first.input_ceiling == 1000000
    assert first.output_cap == 16384
    assert first.context_window == 1000000 and first.max_output_tokens == 128000
    assert first.source == "models" and first.checked_at is not None
    assert first.output_parameter == "max_tokens"
    assert fetch.await_count == 1


@pytest.mark.parametrize(
    "metadata",
    [
        {},
        {"data": []},
        {"data": [{"id": "different", "context_length": 1000000}]},
        {"data": [{"id": MODEL, "context_length": True, "max_output_tokens": 128000}]},
        {"data": [{"id": MODEL, "context_length": 1000000, "max_output_tokens": -1}]},
        {
            "data": [
                {
                    "id": MODEL,
                    "context_length": 1000000,
                    "capabilities": {"contextWindow": 500000, "maxOutput": 128000},
                }
            ]
        },
    ],
)
async def test_missing_or_invalid_metadata_is_not_treated_as_verified(metadata):
    cap = await CapabilityDiscovery(
        "http://localhost:20128/v1", MODEL, AsyncMock(return_value=metadata)
    ).get()
    assert not cap.ready and cap.status_reason


async def test_lookup_recovers_after_failure_cache_expires(monkeypatch):
    now = [10.0]
    monkeypatch.setattr("app.integrations.llm.capabilities.time.monotonic", lambda: now[0])
    fetch = AsyncMock(side_effect=[httpx.ConnectError("synthetic"), METADATA])
    discovery = CapabilityDiscovery("http://localhost:20128/v1", MODEL, fetch)
    assert not (await discovery.get()).ready
    now[0] += 6
    assert (await discovery.get()).ready
    assert fetch.await_count == 2


async def test_direct_deepseek_uses_builtin_catalog_when_models_omit_bounds():
    cap = await CapabilityDiscovery(
        "https://api.deepseek.com/v1",
        "deepseek-flash",
        AsyncMock(return_value={"data": [{"id": "deepseek-flash"}]}),
    ).get()
    assert cap.ready and cap.source == "catalogue"
    assert cap.input_ceiling == 1048576 and cap.output_cap == 16384


async def test_declared_output_parameter_and_small_provider_cap_are_respected():
    cap = await CapabilityDiscovery(
        "https://proxy.example/v1",
        "model",
        AsyncMock(
            return_value={
                "data": [
                    {
                        "id": "model",
                        "context_length": 32768,
                        "max_output_tokens": 4096,
                        "supported_parameters": ["max_completion_tokens"],
                    }
                ]
            }
        ),
    ).get()
    assert cap.ready and cap.output_parameter == "max_completion_tokens"
    assert cap.output_cap == 4096


async def test_real_transport_discovers_before_reserving_and_sends_bounded_attempt():
    seen = []
    meter = RecordingMeter()

    def handler(request):
        import json

        seen.append(request.method)
        if request.method == "GET":
            assert request.url.path == "/v1/models"
            return httpx.Response(200, json=METADATA)
        assert json.loads(request.content)["max_tokens"] == 16384
        return httpx.Response(
            200,
            json={
                "usage": {"prompt_tokens": 10, "completion_tokens": 2},
                "choices": [{"finish_reason": "stop", "message": {"content": "{}"}}],
            },
        )

    llm = OpenAICompatibleScreeningLLM(
        "https://proxy.example/v1",
        "synthetic-key",
        MODEL,
        meter=meter,
        transport=httpx.MockTransport(handler),
    )
    try:
        with ai_call_context(CallContext("WORKER", None)):
            await llm._complete(Operation.JOB_DRAFT, "Return JSON", {})
        assert seen == ["GET", "POST"]
        assert meter.events[0][1]["capability"].input_ceiling == 1000000
    finally:
        await llm.aclose()


async def test_missing_model_metadata_never_dispatches_and_does_not_expose_credentials(caplog):
    seen = []

    def handler(request):
        seen.append(request.method)
        return httpx.Response(200, json={"data": []})

    llm = OpenAICompatibleScreeningLLM(
        "https://private.example/v1",
        "private-test-key",
        MODEL,
        meter=RecordingMeter(),
        transport=httpx.MockTransport(handler),
    )
    try:
        with ai_call_context(CallContext("WORKER", None)), pytest.raises(AiBudgetUnverifiable):
            await llm._complete(Operation.JOB_DRAFT, "Return JSON", {})
        assert seen == ["GET"]
        assert "private.example" not in caplog.text and "private-test-key" not in caplog.text
    finally:
        await llm.aclose()


def test_capabilities_are_not_configuration_fields():
    assert not any(name.startswith("llm_budget_") for name in Settings.model_fields)


@pytest.mark.parametrize(
    "case", ["unauthorized", "timeout", "json", "absent", "duplicate", "unsupported", "partial"]
)
async def test_direct_catalog_never_bypasses_failed_or_contradictory_discovery(case):
    seen = []

    def handler(request):
        seen.append(request.method)
        assert request.method == "GET"
        if case == "unauthorized":
            return httpx.Response(401)
        if case == "timeout":
            raise httpx.ReadTimeout("synthetic timeout")
        if case == "json":
            return httpx.Response(200, content=b"not-json")
        row = {"id": "deepseek-flash"}
        rows = [row]
        if case == "absent":
            rows = []
        if case == "duplicate":
            rows = [row, row]
        if case == "unsupported":
            row["supported_parameters"] = []
        if case == "partial":
            row["context_length"] = 2000000
        return httpx.Response(200, json={"data": rows})

    llm = OpenAICompatibleScreeningLLM(
        "https://api.deepseek.com/v1",
        "synthetic-key",
        "deepseek-flash",
        meter=RecordingMeter(),
        transport=httpx.MockTransport(handler),
    )
    try:
        with ai_call_context(CallContext("WORKER", None)), pytest.raises(AiBudgetUnverifiable):
            await llm._complete(Operation.JOB_DRAFT, "Return JSON", {})
        assert seen == ["GET"]
    finally:
        await llm.aclose()


async def test_proxy_model_alias_does_not_claim_unknown_cache_writes_are_free():
    from decimal import Decimal

    from app.modules.ai_usage.contracts import PriceRates
    from app.modules.ai_usage.rules import calculate_cost

    meter = RecordingMeter()

    def handler(request):
        if request.method == "GET":
            return httpx.Response(200, json=METADATA)
        return httpx.Response(
            200,
            json={
                "usage": {
                    "prompt_tokens": 10,
                    "completion_tokens": 0,
                    "prompt_cache_hit_tokens": 8,
                },
                "choices": [{"finish_reason": "stop", "message": {"content": "{}"}}],
            },
        )

    llm = OpenAICompatibleScreeningLLM(
        "https://proxy.example/v1",
        "synthetic-key",
        MODEL,
        meter=meter,
        transport=httpx.MockTransport(handler),
    )
    try:
        with ai_call_context(CallContext("WORKER", None)):
            await llm._complete(Operation.JOB_DRAFT, "Return JSON", {})
        usage = meter.settlements[0]["usage"]
        assert usage.cache_write_tokens is None
        assert calculate_cost(
            usage, PriceRates(Decimal("1"), Decimal(".1"), Decimal("3"), Decimal("0"))
        ) == Decimal(".0000068")
    finally:
        await llm.aclose()


async def test_deeply_malformed_model_json_is_cached_as_unavailable():
    fetch = AsyncMock(side_effect=RecursionError("synthetic nesting"))
    discovery = CapabilityDiscovery("https://proxy.example/v1", MODEL, fetch)
    assert not (await discovery.get()).ready
    assert not (await discovery.get()).ready
    assert fetch.await_count == 1
