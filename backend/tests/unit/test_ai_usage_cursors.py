from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.modules.ai_usage.reporting import decode_call_cursor, encode_call_cursor
from app.modules.ai_usage.schemas import AiUsageFilters


def test_cursor_is_bound_to_filters():
    filters = AiUsageFilters()
    now, identifier = datetime.now(UTC), uuid4()
    value = encode_call_cursor(now, identifier, filters)
    assert decode_call_cursor(value, filters) == (now, identifier)
    with pytest.raises(ValueError):
        decode_call_cursor(value, filters.model_copy(update={"model": "different-model"}))


@pytest.mark.parametrize("value", ["bad", "", "e30=", "a" * 10000])
def test_invalid_cursor_rejected(value):
    with pytest.raises(ValueError):
        decode_call_cursor(value, AiUsageFilters())
