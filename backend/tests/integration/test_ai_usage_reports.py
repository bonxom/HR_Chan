import pytest
from ai_usage_support import admit

from app.modules.ai_usage.contracts import TransportStatus
from app.modules.ai_usage.metering import MeteringService
from app.modules.ai_usage.reporting import AiUsageReportingService
from app.modules.ai_usage.rules import normalize_usage
from app.modules.ai_usage.schemas import AiUsageFilters

pytestmark = pytest.mark.database


async def test_reports_separate_unknown_cost_and_cache_coverage(usage_env):
    meter = MeteringService(usage_env.sessions)
    first, second = await admit(meter, usage_env), await admit(meter, usage_env)
    assert await meter.mark_dispatched(first)
    assert await meter.mark_dispatched(second)
    await meter.settle(
        first,
        usage=normalize_usage(
            {"prompt_tokens": 10, "completion_tokens": 2}, writes_are_separate=False
        ),
        transport_status=TransportStatus.SUCCEEDED,
        error_code=None,
        duration_ms=10,
    )
    await meter.settle(
        second,
        usage=None,
        transport_status=TransportStatus.UNKNOWN,
        error_code="provider_timeout",
        duration_ms=60000,
    )
    report = await AiUsageReportingService(usage_env.sessions).summary(AiUsageFilters())
    assert report.totals.dispatched_calls == 2
    assert report.totals.unknown_usage_count == 1
    assert report.totals.input_tokens == 10
    assert report.totals.cache_read_tokens is None
    assert report.totals.provisional_charged_usd == second.reserved_usd
    assert len(report.daily) == len(report.by_operation) == 1
    calls = await AiUsageReportingService(usage_env.sessions).calls(AiUsageFilters(), None, 1)
    assert len(calls.items) == 1 and calls.next_cursor
    more = await AiUsageReportingService(usage_env.sessions).calls(
        AiUsageFilters(), calls.next_cursor, 1
    )
    assert more.items[0].id != calls.items[0].id
