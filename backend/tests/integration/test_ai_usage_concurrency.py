import asyncio
from decimal import Decimal

import pytest
from ai_usage_support import admit, read_period

from app.modules.ai_usage.contracts import AiBudgetDenied, Reservation
from app.modules.ai_usage.metering import MeteringService
from app.modules.ai_usage.models import AiUsagePolicy

pytestmark = pytest.mark.database


async def test_separate_process_services_compete_for_one_reservation(usage_env):
    async with usage_env.sessions() as session:
        policy = await session.get(AiUsagePolicy, 1)
        policy.monthly_limit_usd = Decimal(".3342336")
        await session.commit()
    results = await asyncio.gather(
        *[admit(MeteringService(usage_env.sessions), usage_env) for _ in range(4)],
        return_exceptions=True,
    )
    admitted = [result for result in results if isinstance(result, Reservation)]
    assert len(admitted) == 1, results
    assert sum(isinstance(result, AiBudgetDenied) for result in results) == 3
    period = await read_period(usage_env.sessions, admitted[0].period_start)
    assert period.reserved_usd == period.limit_usd
