import pytest
from screening_support import (
    ScriptedLLM,
    apply_cleanup,
    flow,
    flow_cleanup,
    flow_factory,
    queued_application,
)
from sqlalchemy import text

from app.modules.ai_usage.contracts import AiAccountingUnavailable, AiBudgetDenied
from app.modules.applications.models import Application
from app.modules.applications.worker import screen_due_batch
from app.modules.candidates.models import CvSubmission

pytestmark = pytest.mark.database
__all__ = ["apply_cleanup", "flow", "flow_cleanup", "flow_factory"]


@pytest.mark.parametrize("stage", ["parse", "score"])
@pytest.mark.parametrize("error_type", [AiBudgetDenied, AiAccountingUnavailable])
async def test_budget_waiting_preserves_pending_and_attempts(
    flow, session_factory, stage, error_type
):
    application_id = await queued_application(flow, session_factory)
    async with session_factory() as session:
        await session.execute(
            text("UPDATE applications SET ai_attempt_count=2 WHERE id=:i"), {"i": application_id}
        )
        await session.commit()

    class DeniedLLM(ScriptedLLM):
        blocked = True

        async def parse_cv(self, text):
            if self.blocked and stage == "parse":
                raise error_type()
            return await super().parse_cv(text)

        async def score_cv(self, text, profile, context):
            if self.blocked and stage == "score":
                raise error_type()
            return await super().score_cv(text, profile, context)

    llm = DeniedLLM()
    for _ in range(4):
        assert await screen_due_batch(session_factory, flow.storage, llm, flow.settings) == 0
        async with session_factory() as session:
            row = await session.get(Application, application_id)
            assert row.status == "SCORING"
            assert row.ai_status == "PENDING"
            assert row.ai_attempt_count == 2
            assert row.review_due_at is None
            assert row.ai_claim_token is None
            assert row.ai_budget_waiting_since is not None
            cv = await session.get(CvSubmission, row.submission_id)
            if stage == "score":
                assert cv.parse_status == "PARSED"
    llm.blocked = False
    assert await screen_due_batch(session_factory, flow.storage, llm, flow.settings) == 1
    async with session_factory() as session:
        row = await session.get(Application, application_id)
        assert row.ai_status == "SCORED"
        assert row.ai_budget_waiting_since is None
