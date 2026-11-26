"""A blocked terminal/retry/cache write must leave a recoverable lease."""

import asyncio

import pytest
from screening_support import (
    ScriptedLLM,
    apply_cleanup,
    flow,
    flow_cleanup,
    flow_factory,
    queued_application,
)
from sqlalchemy import select, text

from app.core import clock
from app.integrations.llm.screening import ScreeningProviderError
from app.modules.applications import screening_service
from app.modules.applications.models import Application
from app.modules.applications.screening_contracts import ReasonCode
from app.modules.applications.screening_repository import claim_due
from app.modules.applications.screening_service import ScreeningService
from app.modules.candidates.models import CvSubmission

pytestmark = pytest.mark.database
__all__ = ["apply_cleanup", "flow", "flow_cleanup", "flow_factory"]


@pytest.mark.parametrize("path", ["completion", "retry", "parse_failure", "exhausted"])
async def test_attempt_deadline_bounds_all_persistence_paths(
    flow, session_factory, monkeypatch, path
):
    app_id = await queued_application(flow, session_factory)
    async with session_factory() as session:
        if path == "exhausted":
            await session.execute(
                text("UPDATE applications SET ai_attempt_count=3 WHERE id=:i"), {"i": app_id}
            )
        original = await claim_due(session, clock.utcnow())
        await session.commit()
        row = await session.get(Application, app_id)
        cv_id = row.submission_id

    class InvalidParser(ScriptedLLM):
        async def parse_cv(self, content):
            return {"invalid": "profile"}

    llm = ScriptedLLM()
    if path == "parse_failure":
        llm = InvalidParser()
    if path == "retry":
        llm.errors.append(ScreeningProviderError(ReasonCode.PROVIDER_UNAVAILABLE, retryable=True))
    monkeypatch.setattr(screening_service, "ATTEMPT_TIMEOUT_SECONDS", 0.3)
    async with session_factory() as blocker:
        model, identifier = (
            (CvSubmission, cv_id) if path == "parse_failure" else (Application, app_id)
        )
        await blocker.scalar(select(model).where(model.id == identifier).with_for_update())
        service = ScreeningService(session_factory, flow.storage, llm, flow.settings)
        assert await asyncio.wait_for(service.process(original), 1) is False
        await blocker.commit()
    async with session_factory() as session:
        row = await session.get(Application, app_id)
        assert row.status == "SCORING" and row.ai_result is None and row.version == 1
        assert row.ai_claim_token == original.token
