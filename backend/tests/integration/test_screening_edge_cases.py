"""Failure and compatibility cases exercised through real screening transactions."""

import hashlib

import pytest
from cv_samples import make_docx, make_pdf
from screening_support import (
    ScriptedLLM,
    apply_cleanup,
    flow,
    flow_cleanup,
    flow_factory,
    frozen_clock,
    queued_application,
)
from sqlalchemy import text

from app.modules.applications.models import Application
from app.modules.candidates.models import CvSubmission

pytestmark = pytest.mark.database
__all__ = ["apply_cleanup", "flow", "flow_cleanup", "flow_factory", "frozen_clock"]


async def replace_cv(flow, session_factory, app_id, data):
    from app.modules.candidates.envelope import pack, unpack

    async with session_factory() as session:
        app = await session.get(Application, app_id)
        cv = await session.get(CvSubmission, app.submission_id)
        _, contact = unpack(await flow.storage.get(cv.cv_storage_key))
        cv.cv_storage_key = await flow.storage.put(pack(data, contact))
        cv.cv_sha256 = hashlib.sha256(data).hexdigest()
        await session.commit()


@pytest.mark.parametrize(
    ("kind", "expected"),
    [
        ("bad_envelope", "cv_unavailable"),
        ("bad_document", "cv_unreadable"),
        ("long_document", "cv_too_long"),
        ("infected", "cv_unavailable"),
    ],
)
async def test_cv_read_failures_are_terminal_hr_results(flow, session_factory, kind, expected):
    from app.modules.applications.worker import screen_due_batch

    app_id = await queued_application(flow, session_factory)
    if kind == "bad_document":
        await replace_cv(flow, session_factory, app_id, b"broken document")
    if kind == "long_document":
        await replace_cv(flow, session_factory, app_id, make_pdf("Python developer " * 4000))
    async with session_factory() as session:
        app = await session.get(Application, app_id)
        cv = await session.get(CvSubmission, app.submission_id)
        if kind == "bad_envelope":
            cv.cv_storage_key = await flow.storage.put(b"not an envelope")
        if kind == "infected":
            cv.cv_scan_status = "INFECTED"
        await session.commit()
    await screen_due_batch(session_factory, flow.storage, ScriptedLLM(), flow.settings)
    async with session_factory() as session:
        row = await session.get(Application, app_id)
        assert row.ai_failure_reason == expected and row.status == "PENDING_HR_REVIEW"


async def test_docx_and_old_profile_are_read_and_reparsed(flow, session_factory):
    from app.modules.applications.worker import screen_due_batch

    app_id = await queued_application(flow, session_factory)
    await replace_cv(
        flow, session_factory, app_id, make_docx("Python developer with SQL experience.")
    )
    async with session_factory() as session:
        row = await session.get(Application, app_id)
        cv = await session.get(CvSubmission, row.submission_id)
        cv.parsed_data = {"skills": ["unversioned legacy value"]}
        cv.parse_status = "PARTIAL"
        await session.commit()
    llm = ScriptedLLM()
    await screen_due_batch(session_factory, flow.storage, llm, flow.settings)
    assert llm.parse_calls == 1
    async with session_factory() as session:
        row = await session.get(Application, app_id)
        assert row.ai_status == "SCORED"
        cv = await session.get(CvSubmission, row.submission_id)
        assert cv.parse_status == "PARSED" and cv.parsed_data["schema_version"] == 1


@pytest.mark.parametrize("kind", ["permanent", "invalid_profile"])
async def test_permanent_provider_and_invalid_parser_fail_without_retry(
    flow, session_factory, kind
):
    from app.integrations.llm.screening import ScreeningProviderError
    from app.modules.applications.screening_contracts import ReasonCode
    from app.modules.applications.worker import screen_due_batch

    class InvalidParser(ScriptedLLM):
        async def parse_cv(self, content):
            return {"invented": "value"}

    app_id = await queued_application(flow, session_factory)
    llm = ScriptedLLM(errors=[ScreeningProviderError(ReasonCode.PROVIDER_REJECTED)])
    if kind == "invalid_profile":
        llm = InvalidParser()
    await screen_due_batch(session_factory, flow.storage, llm, flow.settings)
    async with session_factory() as session:
        row = await session.get(Application, app_id)
        assert row.ai_attempt_count == 1 and row.status == "PENDING_HR_REVIEW"
        assert row.ai_status == ("FAILED" if kind == "permanent" else "NEEDS_REVIEW")
        assert row.ai_failure_reason == (
            "provider_rejected" if kind == "permanent" else "invalid_ai_output"
        )
        cv = await session.get(CvSubmission, row.submission_id)
        assert cv.parse_status == ("PARSED" if kind == "permanent" else "FAILED")


async def test_attempt_timeout_retries_and_missing_set_requires_review(
    flow, session_factory, monkeypatch
):
    import asyncio

    from app.modules.applications import screening_service
    from app.modules.applications.worker import screen_due_batch

    class SlowParser(ScriptedLLM):
        async def parse_cv(self, content):
            await asyncio.Event().wait()

    app_id = await queued_application(flow, session_factory)
    # Nửa ngân sách dành cho ghi DB; quá nhỏ (vd. 0.03s) thì máy chậm không kịp lưu lượt
    # thử lại và test chập chờn. 1s vẫn đủ ngắn để kiểm tra nhánh timeout -> retry.
    monkeypatch.setattr(screening_service, "ATTEMPT_TIMEOUT_SECONDS", 1.0)
    assert await screen_due_batch(session_factory, flow.storage, SlowParser(), flow.settings) == 0
    async with session_factory() as session:
        row = await session.get(Application, app_id)
        assert row.status == "SCORING" and row.ai_next_attempt_at is not None
        row.criteria_set_id = None
        row.ai_next_attempt_at = None
        await session.commit()
    assert await screen_due_batch(session_factory, flow.storage, ScriptedLLM(), flow.settings) == 1
    async with session_factory() as session:
        row = await session.get(Application, app_id)
        assert row.ai_status == "NEEDS_REVIEW" and row.ai_failure_reason == "criteria_unavailable"


async def test_closed_job_and_new_current_version_keep_submission_criteria(flow, session_factory):
    from app.modules.applications.worker import screen_due_batch

    app_id = await queued_application(flow, session_factory)
    async with session_factory() as session:
        row = await session.get(Application, app_id)
        await session.execute(
            text(
                "UPDATE job_postings SET status='CLOSED', closed_at=now(), "
                "current_criteria_set_id=(SELECT min(id) FROM criteria_sets WHERE job_id=:j) "
                "WHERE id=:j"
            ),
            {"j": row.job_id},
        )
        await session.commit()
    await screen_due_batch(session_factory, flow.storage, ScriptedLLM(), flow.settings)
    async with session_factory() as session:
        row = await session.get(Application, app_id)
        assert row.ai_status == "SCORED" and row.ai_result["criteria_version_no"] == 2
