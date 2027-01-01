from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.modules.probation.provisioning_service import allocate_trainee_alias


@pytest.mark.asyncio
async def test_alias_allocator_skips_existing_seed(monkeypatch):
    from app.modules.probation import provisioning_service

    session = AsyncMock()
    session.scalar.side_effect = [1, 2]
    monkeypatch.setattr(
        provisioning_service.accounts, "get_by_email", AsyncMock(side_effect=[object(), None])
    )
    settings = SimpleNamespace(
        company_email_base="company@gmail.com", email_provisioning_mode="gmail-alias"
    )
    assert await allocate_trainee_alias(session, settings) == "company+nv002@gmail.com"
