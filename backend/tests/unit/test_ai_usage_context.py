import asyncio
from uuid import uuid4

import pytest

from app.integrations.llm.metering import ai_call_context, current_ai_call_context
from app.modules.ai_usage.contracts import AiAccountingUnavailable, CallContext


async def test_overlapping_actor_contexts_are_isolated_and_reset():
    ready = asyncio.Event()
    first, second = uuid4(), uuid4()

    async def check(actor):
        with ai_call_context(CallContext("API", actor)):
            ready.set()
            await ready.wait()
            await asyncio.sleep(0)
            assert current_ai_call_context().actor_id == actor

    await asyncio.gather(check(first), check(second))
    with pytest.raises(AiAccountingUnavailable):
        current_ai_call_context()


async def test_cancelled_context_resets():
    with pytest.raises(asyncio.CancelledError):
        with ai_call_context(CallContext("WORKER", None)):
            raise asyncio.CancelledError
    with pytest.raises(AiAccountingUnavailable):
        current_ai_call_context()


def test_api_cannot_impersonate_system():
    with pytest.raises(AiAccountingUnavailable):
        with ai_call_context(CallContext("API", None)):
            current_ai_call_context()


def test_public_candidate_calls_are_anonymous():
    with ai_call_context(CallContext("PUBLIC", None)):
        assert current_ai_call_context().execution_source == "PUBLIC"
    with pytest.raises(AiAccountingUnavailable):
        with ai_call_context(CallContext("PUBLIC", uuid4())):
            pass
    with pytest.raises(AiAccountingUnavailable):
        with ai_call_context(CallContext("ANON", None)):
            pass
