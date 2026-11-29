import asyncio
from datetime import timedelta

import pytest
from screening_support import apply_cleanup, flow, flow_cleanup, flow_factory, queued_application
from sqlalchemy import select, text

from app.core import clock
from app.modules.applications.models import Application

pytestmark = pytest.mark.database
__all__ = ["apply_cleanup", "flow", "flow_cleanup", "flow_factory"]


async def test_concurrent_claims_skip_active_rows_and_recover_expiry(flow, session_factory):
    from app.modules.applications.screening_repository import claim_due

    first = await queued_application(flow, session_factory)
    second = await queued_application(flow, session_factory, email="second@example.test")
    now = clock.utcnow()

    async def claim():
        async with session_factory() as session:
            value = await claim_due(session, now)
            await session.commit()
            return value

    claims = await asyncio.gather(claim(), claim())
    assert {item.application_id for item in claims} == {first, second}
    assert all(item.attempt == 1 for item in claims)
    assert await claim() is None
    async with session_factory() as session:
        value = await claim_due(session, now + timedelta(seconds=181))
        await session.commit()
        assert value.attempt == 2
        assert value.token not in {item.token for item in claims}


async def test_third_expired_claim_exhausted_without_fourth_attempt(flow, session_factory):
    from app.modules.applications.screening_repository import claim_due

    app_id = await queued_application(flow, session_factory)
    async with session_factory() as session:
        await session.execute(
            text("UPDATE applications SET ai_attempt_count=3 WHERE id=:i"), {"i": app_id}
        )
        await session.commit()
        claim = await claim_due(session, clock.utcnow())
        await session.commit()
        assert claim.exhausted and claim.attempt == 3
        application = await session.scalar(select(Application).where(Application.id == app_id))
        assert application.ai_attempt_count == 3
