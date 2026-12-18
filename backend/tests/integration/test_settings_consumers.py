"""Every configurable parameter is read from the database when it is used (BR45, BR47).

New values apply to operations after the change; issued OTPs, uploads and response links
keep their original expiry. The session idle limit applies to open sessions at once.
"""

from datetime import datetime, timedelta

import pytest
from application_flow_support import (
    apply_cleanup,
    error_code,
    flow,
    flow_cleanup,
    flow_factory,
    frozen_clock,
    insert_open_job,
    last_otp,
    request_otp,
    scalar,
    stored_files,
    submit,
    upload,
    upload_ok,
)
from job_match_support import FakeEmbedder, FakeJobMatchLlm
from sqlalchemy import text
from test_auth_sessions import ORIGIN, csrf_proof, login
from test_interview_invitation import NOW, START, invitation_world, invoke
from test_job_matching_api import app_with, post, posting

from app.core.config import Settings
from app.core.exceptions import AppError
from app.core.interview_scheduler import COMPANY_TZ, InterviewScheduler
from app.integrations.google_workspace.client import FakeGoogleWorkspace
from app.modules.accounts.models import Account
from app.modules.job_matching.indexing import index_open_jobs
from app.modules.probation.offer_service import ProbationOfferService

pytestmark = pytest.mark.database

__all__ = [
    "apply_cleanup",
    "flow",
    "flow_cleanup",
    "flow_factory",
    "frozen_clock",
    "invitation_world",
]


async def configure(session_factory, key: str, value) -> None:
    async with session_factory.begin() as session:
        result = await session.execute(
            text("UPDATE system_settings SET value=:v WHERE key=:k"), {"k": key, "v": value}
        )
        assert result.rowcount == 1


async def remove(session_factory, key: str) -> None:
    async with session_factory.begin() as session:
        await session.execute(text("DELETE FROM system_settings WHERE key=:k"), {"k": key})


def local(*args) -> datetime:
    return datetime(*args, tzinfo=COMPANY_TZ)


# ---- phỏng vấn --------------------------------------------------------------------------


async def test_interview_duration_drives_slots_validation_and_invitation(
    invitation_world, session_factory, settings
):
    world, application_id = invitation_world
    await configure(session_factory, "interview_duration_minutes", 90)
    async with session_factory() as session:
        interviewer = await session.get(Account, world.hr_id)
        scheduler = InterviewScheduler(session, FakeGoogleWorkspace())
        slot = (await scheduler.suggest(interviewer, NOW.date(), START.date(), NOW))[0]
        assert slot["end_at"] - slot["start_at"] == timedelta(minutes=90)
        # Đóng cửa 17:30: 16:00 vừa đủ 90 phút, 16:30 thì không.
        await scheduler.validate(interviewer, local(2026, 11, 30, 16, 0), NOW)
        with pytest.raises(AppError) as error:
            await scheduler.validate(interviewer, local(2026, 11, 30, 16, 30), NOW)
        assert error.value.code == "invalid_slot"

    await invoke(session_factory, settings, FakeGoogleWorkspace(), world, application_id)
    minutes = "SELECT extract(epoch FROM end_at - start_at) / 60 FROM interviews"
    assert await scalar(session_factory, minutes) == 90
    # Buổi đã đặt giữ nguyên khi thời lượng đổi sau đó.
    await configure(session_factory, "interview_duration_minutes", 30)
    assert await scalar(session_factory, minutes) == 90


async def test_interview_gap_counts_working_days_but_not_for_probation_start(
    invitation_world, session_factory, settings
):
    await configure(session_factory, "interview_gap_days", 3)
    async with session_factory() as session:
        scheduler = InterviewScheduler(session, None)
        _, _, holidays = await scheduler.calendar()
        # Hạn phản hồi thứ Sáu 27/11: ngày làm việc thứ ba sau hạn là thứ Tư 02/12.
        assert (await scheduler.deadline(NOW)).astimezone(COMPANY_TZ).date().isoformat() == (
            "2026-11-27"
        )
        assert (await scheduler.earliest(NOW, holidays)).isoformat() == "2026-12-02"
        # Ngày bắt đầu thử việc có quy tắc riêng: 1 ngày làm việc sau hạn phản hồi.
        earliest, _ = await ProbationOfferService(session, settings)._earliest(NOW)
        assert earliest.isoformat() == "2026-11-30"


def test_moved_parameters_are_no_longer_environment_settings():
    assert "interview_duration_minutes" not in Settings.model_fields
    assert "session_idle_seconds" not in Settings.model_fields


async def test_missing_interview_setting_is_a_configuration_error(
    invitation_world, session_factory
):
    world, _ = invitation_world
    await remove(session_factory, "interview_duration_minutes")
    async with session_factory() as session:
        interviewer = await session.get(Account, world.hr_id)
        with pytest.raises(AppError) as error:
            await InterviewScheduler(session, FakeGoogleWorkspace()).validate(
                interviewer, START, NOW
            )
    assert (error.value.status_code, error.value.code) == (503, "configuration_error")


# ---- ứng tuyển --------------------------------------------------------------------------


async def test_otp_lifetime_applies_to_new_codes_only(flow, session_factory, frozen_clock):
    job = await insert_open_job(session_factory)
    submission = await upload_ok(flow.client)
    first = await request_otp(flow.client, submission, job.id)
    assert first.status_code == 200, first.text
    assert datetime.fromisoformat(first.json()["expires_at"]) == frozen_clock.now + timedelta(
        minutes=5
    )

    await configure(session_factory, "otp_ttl_minutes", 1)
    # Mã đã phát hành giữ hạn 5 phút dù hạn mới chỉ 1 phút.
    frozen_clock.advance(minutes=4)
    created = await submit(flow.client, submission, job.id, last_otp(flow.email))
    assert created.status_code == 201, created.text

    other = await insert_open_job(session_factory, title="Tin khác")
    second = await request_otp(flow.client, submission, other.id)
    assert second.status_code == 200, second.text
    assert datetime.fromisoformat(second.json()["expires_at"]) == frozen_clock.now + timedelta(
        minutes=1
    )
    assert "trong 1 phút" in flow.email.attempted[-1].text_body
    frozen_clock.advance(seconds=61)
    expired = await submit(flow.client, submission, other.id, last_otp(flow.email))
    assert expired.status_code == 422


async def test_submission_lifetime_applies_to_new_uploads_only(flow, session_factory, frozen_clock):
    job = await insert_open_job(session_factory)
    kept = await upload_ok(flow.client)
    await configure(session_factory, "submission_ttl_hours", 2)
    short = await upload_ok(flow.client, email="khac@example.test")
    assert datetime.fromisoformat(kept["expires_at"]) == frozen_clock.now + timedelta(hours=24)
    assert datetime.fromisoformat(short["expires_at"]) == frozen_clock.now + timedelta(hours=2)

    frozen_clock.advance(hours=3)
    expired = await request_otp(flow.client, short, job.id)
    assert (expired.status_code, error_code(expired)) == (403, "invalid_submission")
    assert (await request_otp(flow.client, kept, job.id)).status_code == 200


async def test_missing_submission_lifetime_stores_nothing(flow, session_factory):
    await remove(session_factory, "submission_ttl_hours")
    response = await upload(flow.client)
    assert (response.status_code, error_code(response)) == (503, "configuration_error")
    assert stored_files(flow.minio) == []
    assert await scalar(session_factory, "SELECT count(*) FROM cv_submissions") == 0


async def test_job_suggestion_limit(flow_factory, session_factory):
    for index in range(4):
        await posting(session_factory, f"Backend {index}", "Python, PostgreSQL, backend")
    embedder = FakeEmbedder()
    assert await index_open_jobs(session_factory, embedder) == 4
    app = await app_with(flow_factory, llm=FakeJobMatchLlm(), embedder=embedder)
    submission = await upload_ok(app.client)

    for limit, expected in ((2, 2), (10, 4)):
        await configure(session_factory, "job_suggestion_limit", limit)
        response = await post(app, submission)
        assert response.status_code == 200, response.text
        assert response.json()["status"] == "ok"
        assert len(response.json()["items"]) == expected


# ---- phiên đăng nhập --------------------------------------------------------------------


async def open_session(client) -> dict:
    response = await login(client, "employee@sis.hust.edu.vn")
    assert response.status_code == 200, response.text
    return {
        **ORIGIN,
        "X-CSRF-Token": await csrf_proof(client),
        "Authorization": f"Bearer {response.json()['access_token']}",
    }


async def idle_for(session_factory, minutes: int) -> None:
    async with session_factory.begin() as session:
        await session.execute(
            text("UPDATE auth_sessions SET last_activity_at = now() - make_interval(mins => :m)"),
            {"m": minutes},
        )


async def test_idle_limit_applies_to_open_sessions_at_once(
    employee_account, app_client, session_factory
):
    headers = await open_session(app_client)
    await idle_for(session_factory, 20)
    assert (await app_client.get("/api/v1/auth/me", headers=headers)).status_code == 200

    await configure(session_factory, "session_idle_minutes", 10)
    assert (await app_client.get("/api/v1/auth/me", headers=headers)).status_code == 401
    assert (await app_client.post("/api/v1/auth/refresh", headers=headers)).status_code == 401

    await configure(session_factory, "session_idle_minutes", 60)
    await idle_for(session_factory, 45)
    assert (await app_client.get("/api/v1/auth/me", headers=headers)).status_code == 200
    assert (await app_client.post("/api/v1/auth/activity", headers=headers)).status_code == 204
    refreshed = await app_client.post("/api/v1/auth/refresh", headers=headers)
    assert refreshed.status_code == 200, refreshed.text


async def test_missing_idle_setting_falls_back_to_thirty_minutes(
    employee_account, app_client, session_factory
):
    await remove(session_factory, "session_idle_minutes")
    headers = await open_session(app_client)
    await idle_for(session_factory, 29)
    assert (await app_client.get("/api/v1/auth/me", headers=headers)).status_code == 200
    await idle_for(session_factory, 31)
    assert (await app_client.get("/api/v1/auth/me", headers=headers)).status_code == 401
