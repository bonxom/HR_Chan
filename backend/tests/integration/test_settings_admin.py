"""Admin system settings and holidays (UC5.12, UC5.13, UC5.15, UC5.16; BR45, BR47)."""

import asyncio
from datetime import date, datetime, timedelta

import pytest
from application_flow_support import (
    apply_cleanup,
    error_code,
    field_errors,
    flow,
    flow_cleanup,
    flow_factory,
    insert_open_job,
    last_otp,
    request_otp,
    submit,
    upload_ok,
)
from apply_support import build_world, insert_application
from sqlalchemy import text
from test_account_admin import EMPLOYEE_PASSWORD, admin_headers, auth_headers
from test_departments_admin import audit_rows

from app.core.interview_scheduler import COMPANY_TZ
from app.modules.settings import repository, service

pytestmark = pytest.mark.database

__all__ = ["apply_cleanup", "flow", "flow_cleanup", "flow_factory"]

URL = "/api/v1/admin/settings"
HOLIDAYS = "/api/v1/admin/holidays"
POLICY = "/api/v1/public/application-policy"

LIMITS = {
    "interview_duration_minutes": (15, 180, 60),
    "interview_gap_days": (1, 5, 1),
    "max_reschedule_requests": (0, 5, 2),
    "response_deadline_days": (1, 5, 2),
    "hr_review_days": (1, 10, 5),
    "otp_ttl_minutes": (1, 15, 5),
    "submission_ttl_hours": (1, 72, 24),
    "talent_pool_months": (1, 24, 12),
    "session_idle_minutes": (5, 120, 30),
    "auto_invite_threshold": (0, 100, 70),
    "job_suggestion_limit": (1, 10, 5),
}


@pytest.fixture(autouse=True)
async def baseline(clean_database, session_factory):
    """The threshold row is not part of the shared baseline; holidays survive the cleanup."""
    async with session_factory.begin() as session:
        await session.execute(
            text(
                "INSERT INTO system_settings(key,value,default_value,min_value,max_value,unit)"
                " VALUES ('auto_invite_threshold',70,70,0,100,'điểm') ON CONFLICT DO NOTHING"
            )
        )
        existing = set(await session.scalars(text("SELECT holiday_date FROM holidays")))
    yield
    async with session_factory.begin() as session:
        for day in set(await session.scalars(text("SELECT holiday_date FROM holidays"))) - existing:
            await session.execute(text("DELETE FROM holidays WHERE holiday_date=:d"), {"d": day})


async def current(client, headers) -> dict:
    response = await client.get(URL, headers=headers)
    assert response.status_code == 200, response.text
    return {item["key"]: item for item in response.json()["items"]}


async def patch(client, headers, values: dict, items: dict | None = None):
    items = items or await current(client, headers)
    return await client.patch(
        URL,
        headers=headers,
        json={
            "changes": [
                {"key": key, "value": value, "expected_updated_at": items[key]["updated_at"]}
                for key, value in values.items()
            ]
        },
    )


# ---- đọc và quyền -----------------------------------------------------------------------


async def test_admin_reads_every_parameter_with_default_and_range(admin_account, app_client):
    items = await current(app_client, await admin_headers(app_client))
    assert set(items) == {"working_hours", *LIMITS}
    for key, (low, high, default) in LIMITS.items():
        item = items[key]
        assert (item["min"], item["max"], item["default"]) == (low, high, default)
        assert item["value"] == default
        assert item["updated_by"] is None
    hours = items["working_hours"]
    assert hours["value"] == hours["default"] == {"start": "08:00", "end": "17:30"}
    assert hours["min"] is hours["max"] is None


async def test_settings_and_holidays_are_admin_only(active_account_factory, app_client):
    account = await active_account_factory("hr.settings@sis.hust.edu.vn", ["HR"])
    headers = await auth_headers(app_client, account.email, EMPLOYEE_PASSWORD)
    day = (date.today() + timedelta(days=30)).isoformat()
    requests = [
        ("GET", URL, None),
        ("PATCH", URL, {"changes": []}),
        ("GET", HOLIDAYS, None),
        ("POST", HOLIDAYS, {"date": day, "name": "Nghỉ"}),
        ("DELETE", f"{HOLIDAYS}/{day}", None),
    ]
    for method, url, body in requests:
        assert (await app_client.request(method, url, json=body)).status_code == 401
        denied = await app_client.request(method, url, json=body, headers=headers)
        assert denied.status_code == 403, (method, url, denied.text)


# ---- lưu tham số ------------------------------------------------------------------------


async def test_save_several_values_records_actor_time_and_audit(
    admin_account, app_client, session_factory
):
    headers = await admin_headers(app_client)
    before = await current(app_client, headers)
    saved = await patch(
        app_client,
        headers,
        {"otp_ttl_minutes": 10, "hr_review_days": 5, "talent_pool_months": 6},
        before,
    )
    assert saved.status_code == 200, saved.text
    after = {item["key"]: item for item in saved.json()["items"]}
    assert (after["otp_ttl_minutes"]["value"], after["talent_pool_months"]["value"]) == (10, 6)
    assert after["otp_ttl_minutes"]["updated_by"] == admin_account.full_name
    assert after["otp_ttl_minutes"]["updated_at"] != before["otp_ttl_minutes"]["updated_at"]
    # Giá trị không đổi thì không ghi lại người/giờ sửa.
    assert after["hr_review_days"] == before["hr_review_days"]
    assert await audit_rows(session_factory, "settings.updated") == [
        (
            None,
            {
                "changes": {
                    "otp_ttl_minutes": {"before": 5, "after": 10},
                    "talent_pool_months": {"before": 12, "after": 6},
                }
            },
        )
    ]
    async with session_factory() as session:
        assert await repository.get_int(session, repository.OTP_TTL_MINUTES) == 10


@pytest.mark.parametrize("key", list(LIMITS))
async def test_each_parameter_accepts_its_bounds_and_rejects_outside(
    admin_account, app_client, key
):
    headers = await admin_headers(app_client)
    low, high, default = LIMITS[key]
    for value in (low, high, default):
        saved = await patch(app_client, headers, {key: value})
        assert saved.status_code == 200, saved.text
    for value in (low - 1, high + 1, low + 0.5 if key != "auto_invite_threshold" else 70.123):
        rejected = await patch(app_client, headers, {key: value})
        assert list(field_errors(rejected)) == [key]
    assert (await current(app_client, headers))[key]["value"] == default


async def test_bounds_come_from_the_database(admin_account, app_client, session_factory):
    async with session_factory.begin() as session:
        await session.execute(
            text("UPDATE system_settings SET max_value=20 WHERE key='otp_ttl_minutes'")
        )
    headers = await admin_headers(app_client)
    assert (await patch(app_client, headers, {"otp_ttl_minutes": 20})).status_code == 200
    assert (await patch(app_client, headers, {"otp_ttl_minutes": 21})).status_code == 422


async def test_threshold_accepts_two_decimals(admin_account, app_client):
    headers = await admin_headers(app_client)
    saved = await patch(app_client, headers, {"auto_invite_threshold": 72.25})
    assert saved.status_code == 200, saved.text
    assert (await current(app_client, headers))["auto_invite_threshold"]["value"] == 72.25


async def test_invalid_payloads(admin_account, app_client):
    headers = await admin_headers(app_client)
    items = await current(app_client, headers)
    for values in (
        {"otp_ttl_minutes": True},
        {"otp_ttl_minutes": "10"},
        {"otp_ttl_minutes": {"start": "08:00", "end": "17:00"}},
        {"working_hours": 8},
    ):
        assert (await patch(app_client, headers, values, items)).status_code == 422, values
    stamp = items["otp_ttl_minutes"]["updated_at"]
    change = {"key": "otp_ttl_minutes", "value": 6, "expected_updated_at": stamp}
    for changes in ([], [change, change], [{**change, "key": "reschedule_handle_days"}]):
        rejected = await app_client.patch(URL, headers=headers, json={"changes": changes})
        assert rejected.status_code == 422, changes


async def test_one_invalid_value_saves_nothing(admin_account, app_client, session_factory):
    headers = await admin_headers(app_client)
    before = await current(app_client, headers)
    rejected = await patch(app_client, headers, {"otp_ttl_minutes": 10, "hr_review_days": 99})
    assert list(field_errors(rejected)) == ["hr_review_days"]
    assert await current(app_client, headers) == before
    assert await audit_rows(session_factory, "settings.updated") == []


async def test_stale_save_is_refused_and_concurrent_saves_have_one_winner(
    admin_account, app_client, session_factory
):
    headers = await admin_headers(app_client)
    stale = await current(app_client, headers)
    results = await asyncio.gather(
        patch(app_client, headers, {"otp_ttl_minutes": 7, "hr_review_days": 3}, stale),
        patch(app_client, headers, {"hr_review_days": 4, "otp_ttl_minutes": 8}, stale),
    )
    assert sorted(response.status_code for response in results) == [200, 409]
    loser = next(response for response in results if response.status_code == 409)
    assert error_code(loser) == "stale_settings"
    values = await current(app_client, headers)
    assert (values["otp_ttl_minutes"]["value"], values["hr_review_days"]["value"]) in (
        (7, 3),
        (8, 4),
    )
    assert len(await audit_rows(session_factory, "settings.updated")) == 1


async def test_working_hours_must_fit_one_interview(admin_account, app_client, session_factory):
    headers = await admin_headers(app_client)
    for hours in (
        {"start": "17:00", "end": "08:00"},
        {"start": "08:00", "end": "08:00"},
        {"start": "08:00", "end": "08:59"},
        {"start": "8:00", "end": "17:00"},
        {"start": "08:00", "end": "24:00"},
    ):
        rejected = await patch(app_client, headers, {"working_hours": hours})
        assert rejected.status_code == 422, hours
    short = {"start": "09:00", "end": "10:00"}
    assert (await patch(app_client, headers, {"working_hours": short})).status_code == 200
    # Đổi riêng thời lượng cũng phải vừa giờ làm việc đang lưu; đổi cùng lúc thì xét giá trị mới.
    rejected = await patch(app_client, headers, {"interview_duration_minutes": 90})
    assert list(field_errors(rejected)) == ["interview_duration_minutes"]
    both = await patch(
        app_client,
        headers,
        {"interview_duration_minutes": 90, "working_hours": {"start": "09:00", "end": "10:30"}},
    )
    assert both.status_code == 200, both.text
    async with session_factory() as session:
        closing = await session.scalar(
            text("SELECT (working_deadline(now(),1) AT TIME ZONE 'Asia/Ho_Chi_Minh')::time::text")
        )
    assert closing == "10:30:00"


# ---- ngày nghỉ --------------------------------------------------------------------------


def next_weekday(days: int) -> date:
    day = service.company_today() + timedelta(days=days)
    while day.weekday() >= 5:
        day += timedelta(days=1)
    return day


async def test_holiday_create_list_delete_with_audit(admin_account, app_client, session_factory):
    headers = await admin_headers(app_client)
    day = next_weekday(40)
    created = await app_client.post(
        HOLIDAYS, json={"date": day.isoformat(), "name": "  Nghỉ   công ty "}, headers=headers
    )
    assert created.status_code == 201, created.text
    assert created.json() == {
        "date": day.isoformat(),
        "name": "Nghỉ công ty",
        "affected_interviews": {"count": 0, "start_times": []},
    }
    listed = await app_client.get(HOLIDAYS, params={"year": day.year}, headers=headers)
    assert {"date": day.isoformat(), "name": "Nghỉ công ty"} in listed.json()["items"]
    other_year = await app_client.get(HOLIDAYS, params={"year": day.year + 1}, headers=headers)
    assert day.isoformat() not in [item["date"] for item in other_year.json()["items"]]

    duplicate = await app_client.post(
        HOLIDAYS, json={"date": day.isoformat(), "name": "Khác"}, headers=headers
    )
    assert (duplicate.status_code, error_code(duplicate)) == (409, "duplicate_holiday")

    assert (await app_client.delete(f"{HOLIDAYS}/{day}", headers=headers)).status_code == 204
    missing = await app_client.delete(f"{HOLIDAYS}/{day}", headers=headers)
    assert (missing.status_code, error_code(missing)) == (404, "holiday_not_found")
    assert await audit_rows(session_factory, "holiday.created") == [
        (day.isoformat(), {"changes": {"name": {"before": None, "after": "Nghỉ công ty"}}})
    ]
    assert await audit_rows(session_factory, "holiday.deleted") == [
        (day.isoformat(), {"changes": {"name": {"before": "Nghỉ công ty", "after": None}}})
    ]


async def test_holiday_validation(admin_account, app_client):
    headers = await admin_headers(app_client)
    yesterday = service.company_today() - timedelta(days=1)
    past = await app_client.post(
        HOLIDAYS, json={"date": yesterday.isoformat(), "name": "Đã qua"}, headers=headers
    )
    assert list(field_errors(past)) == ["date"]
    for name in ("   ", "x" * 151):
        invalid = await app_client.post(
            HOLIDAYS, json={"date": next_weekday(40).isoformat(), "name": name}, headers=headers
        )
        assert list(field_errors(invalid)) == ["name"]


async def test_holiday_on_a_booked_day_keeps_interviews_and_reports_times_only(
    admin_account, app_client, session_factory
):
    world = await build_world(session_factory)
    day = next_weekday(20)
    start = datetime(day.year, day.month, day.day, 9, tzinfo=COMPANY_TZ)
    async with session_factory.begin() as session:
        application = await insert_application(
            session,
            world.candidate_id,
            world.job_id,
            world.submission_id,
            status="INTERVIEW_INVITED",
        )
        for offset, status in ((0, "CONFIRMED"), (2, "CANCELLED")):
            await session.execute(
                text(
                    "INSERT INTO interviews(application_id,interviewer_id,start_at,end_at,status,"
                    "auto_scheduled,created_by) VALUES(:app,:hr,:start,:end,"
                    "CAST(:status AS interview_status),false,:hr)"
                ),
                {
                    "app": application,
                    "hr": world.hr_id,
                    "start": start + timedelta(hours=offset),
                    "end": start + timedelta(hours=offset + 1),
                    "status": status,
                },
            )
    headers = await admin_headers(app_client)
    created = await app_client.post(
        HOLIDAYS, json={"date": day.isoformat(), "name": "Nghỉ bù"}, headers=headers
    )
    assert created.status_code == 201, created.text
    affected = created.json()["affected_interviews"]
    assert affected["count"] == 1
    assert [datetime.fromisoformat(value) for value in affected["start_times"]] == [start]
    assert "Nguyễn Văn Ứng Viên" not in created.text
    async with session_factory() as session:
        statuses = await session.scalars(text("SELECT status::text FROM interviews ORDER BY id"))
        assert list(statuses) == ["CONFIRMED", "CANCELLED"]


# ---- thời hạn lưu hồ sơ ứng viên đã thấy --------------------------------------------------


async def test_public_policy_returns_only_the_retention_period(app_client, session_factory):
    async with session_factory.begin() as session:
        await session.execute(
            text("UPDATE system_settings SET value=6 WHERE key='talent_pool_months'")
        )
    response = await app_client.get(POLICY)
    assert response.status_code == 200
    assert response.json() == {"retention_months": 6}
    assert response.headers["cache-control"] == "no-store"


async def test_submit_requires_the_retention_period_the_candidate_saw(flow, session_factory):
    job = await insert_open_job(session_factory)
    submission = await upload_ok(flow.client)
    assert (await request_otp(flow.client, submission, job.id)).status_code == 200
    code = last_otp(flow.email)
    missing = await submit(flow.client, submission, job.id, code, retention_months=None)
    assert missing.status_code == 422
    async with session_factory.begin() as session:
        await session.execute(
            text("UPDATE system_settings SET value=24 WHERE key='talent_pool_months'")
        )

    changed = await submit(flow.client, submission, job.id, code, retention_months=12)
    assert (changed.status_code, error_code(changed)) == (409, "consent_changed")
    async with session_factory() as session:
        for table in ("applications", "talent_pool_consents"):
            assert await session.scalar(text(f"SELECT count(*) FROM {table}")) == 0

    # Mã OTP chưa bị dùng: đồng ý lại với thời hạn mới thì nộp được ngay.
    created = await submit(flow.client, submission, job.id, code, retention_months=24)
    assert created.status_code == 201, created.text
    async with session_factory() as session:
        months = await session.scalar(
            text(
                "SELECT extract(year FROM age(expires_at AT TIME ZONE 'Asia/Ho_Chi_Minh',"
                " consented_at AT TIME ZONE 'Asia/Ho_Chi_Minh')) * 12 FROM talent_pool_consents"
            )
        )
    assert months == 24
