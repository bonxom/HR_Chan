import httpx
import pytest
from sqlalchemy import select

from app.integrations.llm.metering import ai_call_context
from app.integrations.llm.openai_compatible import OpenAICompatibleScreeningLLM
from app.modules.ai_usage.contracts import CallContext, Operation
from app.modules.ai_usage.metering import MeteringService
from app.modules.ai_usage.models import AiUsageCall

pytestmark = pytest.mark.database


async def test_all_operation_contexts_reach_durable_transport(usage_env):
    def handler(request):
        return httpx.Response(
            200,
            json={
                "usage": {"prompt_tokens": 10, "completion_tokens": 2},
                "choices": [{"finish_reason": "stop", "message": {"content": "{}"}}],
            },
        )

    meter = MeteringService(usage_env.sessions)
    llm = OpenAICompatibleScreeningLLM(
        "https://ai.example.test/v1",
        "synthetic-key",
        "synthetic-model",
        meter=meter,
        capability=usage_env.capability,
        transport=httpx.MockTransport(handler),
    )
    try:
        for operation in Operation:
            context = (
                CallContext("WORKER", None)
                if operation
                in {
                    Operation.CV_PARSE,
                    Operation.CV_SCORE,
                }
                else CallContext("API", usage_env.admin_id)
            )
            with ai_call_context(context):
                await llm._complete(operation, "Return JSON", {})
    finally:
        await llm.aclose()
    async with usage_env.sessions() as session:
        rows = (await session.scalars(select(AiUsageCall))).all()
        assert {row.operation for row in rows} == set(Operation)
        assert all(row.charge_basis == "USAGE" for row in rows)
        assert sum(row.execution_source == "WORKER" and row.actor_id is None for row in rows) == 2


async def test_public_embedding_call_is_recorded_without_actor(usage_env):
    from app.integrations.embeddings.openai_compatible import (
        EMBEDDING_DIMENSIONS,
        OpenAICompatibleEmbeddingClient,
    )

    def handler(request):
        return httpx.Response(
            200,
            json={
                "data": [{"index": 0, "embedding": [0.1] * EMBEDDING_DIMENSIONS}],
                "usage": {"prompt_tokens": 5, "total_tokens": 5},
            },
        )

    embedder = OpenAICompatibleEmbeddingClient(
        "https://ai.example.test/v1",
        "synthetic-key",
        "synthetic-embedding",
        meter=MeteringService(usage_env.sessions),
        transport=httpx.MockTransport(handler),
    )
    try:
        with ai_call_context(CallContext("PUBLIC", None)):
            await embedder.embed("Python backend", operation=Operation.QUERY_EMBEDDING)
    finally:
        await embedder.aclose()
    async with usage_env.sessions() as session:
        row = (await session.scalars(select(AiUsageCall))).one()
    assert (row.execution_source, row.actor_id, row.operation) == (
        "PUBLIC",
        None,
        "query_embedding",
    )
    assert row.charge_basis == "USAGE" and row.input_tokens == 5 and row.output_tokens == 0
