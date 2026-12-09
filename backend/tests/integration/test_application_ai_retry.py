import asyncio
from datetime import UTC, datetime

import pytest
from apply_support import apply_cleanup
from sqlalchemy import select
from test_application_review import api, application, login

from app.core.exceptions import AppError
from app.modules.ai_usage.contracts import AiBudgetDenied
from app.modules.applications.models import Application
from app.modules.applications.review_service import ApplicationReviewService
from app.modules.audit.models import AuditEvent

__all__ = ["api", "apply_cleanup"]
pytestmark = pytest.mark.database


class Admission:
    def __init__(self, error=None):
        self.error = error

    async def check_admission(self):
        if self.error:
            raise self.error


async def failed_application(session_factory):
    world, aid = await application(session_factory)
    async with session_factory.begin() as session:
        row = await session.get(Application, aid)
        row.ai_status = "NEEDS_REVIEW"
        row.ai_failure_reason = "invalid_ai_output"
        row.ai_attempt_count = 3
        row.criteria_set_id = world.criteria_set_id
        row.hr_note = "HR note remains"
        version, due = row.version, row.review_due_at
    return world, aid, version, due


async def test_retry_endpoint_requeues_and_audits_without_overwriting_notes(
    api, employee_account, apply_cleanup, session_factory
):
    headers = await login(api, employee_account)
    _, aid, version, due = await failed_application(session_factory)
    api._app.state.ai_usage_meter = Admission()
    response = await api.post(
        f"/api/v1/applications/{aid}/retry-ai", json={"version": version}, headers=headers
    )
    assert response.status_code == 202, response.text
    assert response.json()["ai_status"] == "PENDING"
    async with session_factory() as session:
        row = await session.get(Application, aid)
        assert row.status == "SCORING" and row.ai_attempt_count == 0
        assert row.ai_failure_reason is None and row.ai_claim_token is None
        assert row.ai_next_attempt_at is not None and row.version == version + 1
        assert row.hr_note == "HR note remains" and row.review_due_at == due
        event = await session.scalar(
            select(AuditEvent).where(AuditEvent.action == "application.ai_retry_requested")
        )
        assert event.actor_id == employee_account.id
    response = await api.post(
        f"/api/v1/applications/{aid}/retry-ai", json={"version": version}, headers=headers
    )
    assert response.status_code == 409


async def test_retry_requires_hr_and_rejects_unknown_payload(
    api, admin_account, employee_account, apply_cleanup, session_factory
):
    _, aid, version, _ = await failed_application(session_factory)
    response = await api.post(f"/api/v1/applications/{aid}/retry-ai", json={"version": version})
    assert response.status_code == 401
    headers = await login(api, admin_account, "administrator-password-value")
    response = await api.post(
        f"/api/v1/applications/{aid}/retry-ai", json={"version": version}, headers=headers
    )
    assert response.status_code == 403
    headers = await login(api, employee_account)
    response = await api.post(
        f"/api/v1/applications/{aid}/retry-ai",
        json={"version": version, "input_ceiling": 1},
        headers=headers,
    )
    assert response.status_code == 422


async def test_denied_budget_preserves_failed_application(
    api, employee_account, apply_cleanup, session_factory
):
    headers = await login(api, employee_account)
    _, aid, version, _ = await failed_application(session_factory)
    api._app.state.ai_usage_meter = Admission(AiBudgetDenied())
    response = await api.post(
        f"/api/v1/applications/{aid}/retry-ai", json={"version": version}, headers=headers
    )
    assert response.status_code == 409 and response.json()["error"]["code"] == "ai_budget_exceeded"
    async with session_factory() as session:
        row = await session.get(Application, aid)
        assert row.status == "PENDING_HR_REVIEW" and row.ai_attempt_count == 3
        assert row.version == version


@pytest.mark.parametrize(
    "status,ai_status",
    [("PENDING_HR_REVIEW", "SCORED"), ("REJECTED", "FAILED"), ("SCORING", "PENDING")],
)
async def test_retry_refuses_already_scored_decided_or_in_progress(
    api, employee_account, apply_cleanup, session_factory, status, ai_status
):
    headers = await login(api, employee_account)
    _, aid, version, _ = await failed_application(session_factory)
    async with session_factory.begin() as session:
        row = await session.get(Application, aid)
        row.status, row.ai_status = status, ai_status
        if ai_status == "SCORED":
            row.ai_total_score, row.ai_result, row.ai_failure_reason = 70, {}, None
        if status == "REJECTED":
            row.decided_by, row.decided_at = employee_account.id, datetime.now(UTC)
            row.reject_reason_code = "NOT_QUALIFIED"
    api._app.state.ai_usage_meter = Admission()
    response = await api.post(
        f"/api/v1/applications/{aid}/retry-ai", json={"version": version}, headers=headers
    )
    assert response.status_code == 409


async def test_concurrent_retry_only_requeues_once(
    api, employee_account, apply_cleanup, session_factory
):
    _, aid, version, _ = await failed_application(session_factory)

    async def attempt():
        async with session_factory() as session:
            try:
                return await ApplicationReviewService(session, Admission()).retry_ai(
                    employee_account.id, aid, version
                )
            except AppError as exc:
                return exc

    results = await asyncio.gather(attempt(), attempt())
    assert sum(isinstance(result, dict) for result in results) == 1
    assert (
        sum(isinstance(result, AppError) and result.status_code == 409 for result in results) == 1
    )
