"""Admin edits an employee account's name, company email and department (UC5.04)."""

import pytest
from apply_support import apply_cleanup, insert_department
from sqlalchemy import text
from test_account_admin import (
    ACCOUNTS_URL,
    EMPLOYEE_PASSWORD,
    LOGIN_URL,
    ORIGIN,
    admin_headers,
    auth_headers,
    create_account,
)
from test_probation_accounts import add_admin
from test_probation_tasks import Api, make_world

__all__ = ["apply_cleanup"]
pytestmark = pytest.mark.database


async def current(client, headers, account_id) -> dict:
    listed = await client.get(ACCOUNTS_URL, params={"limit": 100}, headers=headers)
    assert listed.status_code == 200, listed.text
    return next(item for item in listed.json()["items"] if item["id"] == str(account_id))


async def audit_metadata(session_factory, account_id) -> list[dict]:
    async with session_factory() as session:
        rows = await session.scalars(
            text(
                "SELECT metadata FROM audit_events WHERE action='account.updated'"
                " AND target_id=:t ORDER BY timestamp"
            ),
            {"t": str(account_id)},
        )
        return list(rows)


async def test_admin_updates_name_and_department(
    employee_account, admin_account, app_client, session_factory
) -> None:
    async with session_factory.begin() as session:
        department = await insert_department(session, "Phòng Sửa tài khoản")
    headers = await admin_headers(app_client)
    before = await current(app_client, headers, employee_account.id)

    updated = await app_client.patch(
        f"{ACCOUNTS_URL}/{employee_account.id}",
        json={
            "full_name": "Nguyễn Văn Mới",
            "department_id": department,
            "expected_updated_at": before["updated_at"],
        },
        headers=headers,
    )
    assert updated.status_code == 200, updated.text
    body = updated.json()
    assert body["account"]["full_name"] == "Nguyễn Văn Mới"
    assert body["account"]["department_id"] == department
    assert body["account"]["status"] == "ACTIVE"
    assert body["email_delivery"] is None

    [metadata] = await audit_metadata(session_factory, employee_account.id)
    assert metadata["changed_fields"] == ["department_id", "full_name"]
    assert metadata["changes"] == {"department_id": {"before": None, "after": department}}
    assert "Nguyễn Văn Mới" not in str(metadata)

    # Không đổi gì: thành công nhưng không ghi nhật ký.
    same = await app_client.patch(
        f"{ACCOUNTS_URL}/{employee_account.id}",
        json={
            "full_name": "Nguyễn Văn Mới",
            "expected_updated_at": body["account"]["updated_at"],
        },
        headers=headers,
    )
    assert same.status_code == 200, same.text
    assert len(await audit_metadata(session_factory, employee_account.id)) == 1

    # Lưu bằng bản cũ (người khác đã sửa) phải tải lại.
    stale = await app_client.patch(
        f"{ACCOUNTS_URL}/{employee_account.id}",
        json={"full_name": "Tên Khác", "expected_updated_at": before["updated_at"]},
        headers=headers,
    )
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "stale_account"


async def test_email_change_ends_sessions_and_sends_link_to_new_address(
    employee_account, admin_account, app_client, email_outbox
) -> None:
    headers = await admin_headers(app_client)
    employee_headers = await auth_headers(app_client, employee_account.email, EMPLOYEE_PASSWORD)
    before = await current(app_client, headers, employee_account.id)

    changed = await app_client.patch(
        f"{ACCOUNTS_URL}/{employee_account.id}",
        json={
            "email": "Moved.Employee@sis.hust.edu.vn",
            "expected_updated_at": before["updated_at"],
        },
        headers=headers,
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["account"]["email"] == "moved.employee@sis.hust.edu.vn"
    assert changed.json()["account"]["status"] == "PASSWORD_RESET_REQUIRED"
    assert changed.json()["email_delivery"] == "queued"

    assert (await app_client.get("/api/v1/auth/me", headers=employee_headers)).status_code == 401
    for email in (employee_account.email, "moved.employee@sis.hust.edu.vn"):
        login = await app_client.post(
            LOGIN_URL, json={"email": email, "password": EMPLOYEE_PASSWORD}, headers=ORIGIN
        )
        assert login.status_code == 401

    delivered = await email_outbox.drain()
    assert [message.to for message in delivered] == ["moved.employee@sis.hust.edu.vn"]
    completed = await app_client.post(
        "/api/v1/auth/password/complete",
        json={"token": email_outbox.last_token, "new_password": "moved-password-value1"},
        headers=ORIGIN,
    )
    assert completed.status_code == 204
    login = await app_client.post(
        LOGIN_URL,
        json={"email": "moved.employee@sis.hust.edu.vn", "password": "moved-password-value1"},
        headers=ORIGIN,
    )
    assert login.status_code == 200


async def test_email_change_for_pending_account_resends_invitation(
    admin_account, app_client, email_outbox
) -> None:
    headers = await admin_headers(app_client)
    created = await create_account(app_client, headers, email="pending.edit@sis.hust.edu.vn")
    assert created.status_code == 201
    await email_outbox.drain()
    account = created.json()["account"]

    changed = await app_client.patch(
        f"{ACCOUNTS_URL}/{account['id']}",
        json={
            "email": "pending.moved@sis.hust.edu.vn",
            "expected_updated_at": account["updated_at"],
        },
        headers=headers,
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["account"]["status"] == "PENDING_SETUP"
    delivered = await email_outbox.drain()
    assert [message.to for message in delivered] == ["pending.moved@sis.hust.edu.vn"]


async def test_update_rejects_invalid_requests(employee_account, admin_account, app_client) -> None:
    headers = await admin_headers(app_client)
    other = await create_account(app_client, headers, email="taken@sis.hust.edu.vn")
    assert other.status_code == 201
    target = await current(app_client, headers, employee_account.id)
    url = f"{ACCOUNTS_URL}/{employee_account.id}"
    stamp = target["updated_at"]

    duplicate = await app_client.patch(
        url, json={"email": "TAKEN@sis.hust.edu.vn", "expected_updated_at": stamp}, headers=headers
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "duplicate_email"
    for payload in (
        {"email": "person@gmail.com"},
        {"department_id": 10**12},
        {"full_name": "   "},
    ):
        response = await app_client.patch(
            url, json={**payload, "expected_updated_at": stamp}, headers=headers
        )
        assert response.status_code in (400, 422), (payload, response.text)

    admin_row = await current(app_client, headers, admin_account.id)
    admin_target = await app_client.patch(
        f"{ACCOUNTS_URL}/{admin_account.id}",
        json={"full_name": "Admin Mới", "expected_updated_at": admin_row["updated_at"]},
        headers=headers,
    )
    assert admin_target.status_code == 409
    assert admin_target.json()["error"]["code"] == "invalid_account_type"

    employee_headers = await auth_headers(app_client, employee_account.email, EMPLOYEE_PASSWORD)
    forbidden = await app_client.patch(
        url, json={"full_name": "Tự sửa", "expected_updated_at": stamp}, headers=employee_headers
    )
    assert forbidden.status_code == 403

    disabled = await app_client.post(
        f"{url}/disable", json={"reason": "nghỉ việc"}, headers=headers
    )
    assert disabled.status_code == 200
    after_disable = await current(app_client, headers, employee_account.id)
    rejected = await app_client.patch(
        url,
        json={"full_name": "Đã nghỉ", "expected_updated_at": after_disable["updated_at"]},
        headers=headers,
    )
    assert rejected.status_code == 409
    assert rejected.json()["error"]["code"] == "invalid_status_transition"


async def test_department_change_is_blocked_while_probation_is_ongoing(
    apply_cleanup, session_factory, settings
) -> None:
    api = Api(settings)
    world = await make_world(session_factory)
    admin = await add_admin(session_factory)
    async with session_factory.begin() as session:
        other = await insert_department(session, "Phòng Khác")

    async def stamp(account_id):
        async with session_factory() as session:
            value = await session.scalar(
                text("SELECT updated_at FROM accounts WHERE id=:a"), {"a": account_id}
            )
        return value.isoformat()

    for person in (world["manager"], world["trainee"]):
        blocked = await api(
            admin,
            "PATCH",
            f"{ACCOUNTS_URL}/{person}",
            json={"department_id": other, "expected_updated_at": await stamp(person)},
        )
        assert blocked.status_code == 409, blocked.text
        assert blocked.json()["error"]["code"] == "probation_in_progress"

    renamed = await api(
        admin,
        "PATCH",
        f"{ACCOUNTS_URL}/{world['manager']}",
        json={"full_name": "Quản Lý Đổi Tên", "expected_updated_at": await stamp(world["manager"])},
    )
    assert renamed.status_code == 200, renamed.text
