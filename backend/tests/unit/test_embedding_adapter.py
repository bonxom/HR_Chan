import json

import httpx
import pytest
from ai_usage_unit_support import RecordingMeter

from app.integrations.embeddings.openai_compatible import (
    EMBEDDING_DIMENSIONS,
    OpenAICompatibleEmbeddingClient,
)
from app.integrations.llm.metering import ai_call_context
from app.integrations.llm.screening import ScreeningProviderError
from app.modules.ai_usage.contracts import (
    AiAccountingUnavailable,
    AiBudgetDenied,
    CallContext,
    Operation,
    TransportStatus,
)


@pytest.fixture(autouse=True)
def public_context():
    with ai_call_context(CallContext("PUBLIC", None)):
        yield


def client(handler, meter, **kwargs):
    return OpenAICompatibleEmbeddingClient(
        "https://ai.example.test/v1",
        "fake-key",
        "synthetic-embedding",
        transport=httpx.MockTransport(handler),
        meter=meter,
        **kwargs,
    )


def vector_response(vector=None, usage=None):
    return httpx.Response(
        200,
        json={
            "model": "synthetic-embedding",
            "data": [{"index": 0, "embedding": vector or [0.5] * EMBEDDING_DIMENSIONS}],
            "usage": usage or {"prompt_tokens": 7, "total_tokens": 7},
        },
    )


async def test_embed_posts_dimensions_and_settles_prompt_usage():
    meter, seen = RecordingMeter(), []

    def handler(request):
        seen.append((str(request.url), json.loads(request.content)))
        return vector_response()

    embedder = client(handler, meter)
    vector = await embedder.embed("Python backend developer", operation=Operation.QUERY_EMBEDDING)
    await embedder.aclose()

    assert len(vector) == EMBEDDING_DIMENSIONS
    url, body = seen[0]
    assert url == "https://ai.example.test/v1/embeddings"
    assert body == {
        "model": "synthetic-embedding",
        "input": "Python backend developer",
        "dimensions": EMBEDDING_DIMENSIONS,
    }
    assert [event for event, _ in meter.events] == ["reserve", "dispatch", "settle"]
    reserve = meter.events[0][1]
    assert reserve["operation"] == Operation.QUERY_EMBEDDING
    assert reserve["context"].execution_source == "PUBLIC"
    assert reserve["capability"].output_cap == 1
    settled = meter.settlements[0]
    assert settled["transport_status"] == TransportStatus.SUCCEEDED
    assert settled["usage"].input_tokens == 7
    assert settled["usage"].output_tokens == 0


async def test_long_text_is_truncated_before_sending():
    meter, seen = RecordingMeter(), []

    def handler(request):
        seen.append(json.loads(request.content)["input"])
        return vector_response()

    embedder = client(handler, meter, max_chars=10)
    await embedder.embed("x" * 50, operation=Operation.JOB_EMBEDDING)
    assert seen == ["x" * 10]


@pytest.mark.parametrize(
    "vector",
    [[0.1] * 3, [0.1] * (EMBEDDING_DIMENSIONS - 1) + ["x"], [0.1] * (EMBEDDING_DIMENSIONS + 1)],
)
async def test_wrong_vector_shape_is_invalid_output(vector):
    meter = RecordingMeter()
    embedder = client(lambda request: vector_response(vector), meter)
    with pytest.raises(ScreeningProviderError) as error:
        await embedder.embed("query", operation=Operation.QUERY_EMBEDDING)
    assert error.value.reason.value == "invalid_ai_output"
    assert meter.settlements[0]["transport_status"] == TransportStatus.FAILED


async def test_provider_5xx_is_retryable_failure():
    meter = RecordingMeter()
    embedder = client(lambda request: httpx.Response(503), meter)
    with pytest.raises(ScreeningProviderError) as error:
        await embedder.embed("query", operation=Operation.QUERY_EMBEDDING)
    assert error.value.retryable
    assert meter.settlements[0]["error_code"] == "provider_unavailable"


async def test_budget_denial_never_sends():
    seen = []
    embedder = client(lambda request: seen.append(request), RecordingMeter(deny=AiBudgetDenied()))
    with pytest.raises(AiBudgetDenied):
        await embedder.embed("query", operation=Operation.QUERY_EMBEDDING)
    assert seen == []


async def test_without_meter_or_context_nothing_is_sent():
    seen = []
    embedder = client(lambda request: seen.append(request), None)
    with pytest.raises(AiAccountingUnavailable):
        await embedder.embed("query", operation=Operation.QUERY_EMBEDDING)
    assert seen == []


def test_rejects_missing_model_or_key():
    with pytest.raises(ValueError):
        OpenAICompatibleEmbeddingClient("https://ai.example.test/v1", "", "m")
    with pytest.raises(ValueError):
        OpenAICompatibleEmbeddingClient("https://ai.example.test/v1", "k", " ")
