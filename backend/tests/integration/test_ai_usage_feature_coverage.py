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
