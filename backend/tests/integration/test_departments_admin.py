"""Admin adds and renames departments (minimal department management, 15/12)."""

from uuid import uuid4

import pytest
from apply_support import insert_department
from sqlalchemy import text
from test_account_admin import EMPLOYEE_PASSWORD, admin_headers, auth_headers

pytestmark = pytest.mark.database

URL = "/api/v1/admin/departments"


def unique(name: str) -> str:
    # Bảng phòng ban không được dọn giữa các lần chạy test: dùng tên riêng mỗi lần.
    return f"{name} {uuid4().hex[:6]}"


async def audit_rows(session_factory, action) -> list[tuple[str, dict]]:
    async with session_factory() as session:
        rows = await session.execute(
            text("SELECT target_id, metadata FROM audit_events WHERE action=:a ORDER BY timestamp"),
            {"a": action},
        )
        return [(row.target_id, row.metadata) for row in rows]


async def test_admin_lists_creates_and_renames_departments(
    admin_account, app_client, session_factory
) -> None:
    async with session_factory.begin() as session:
        inactive = await insert_department(session, "Phòng Đã Ngừng")
        await session.execute(
            text("UPDATE departments SET is_active=false WHERE id=:d"), {"d": inactive}
        )
    headers = await admin_headers(app_client)
    data, data_ai = unique("Phòng Dữ liệu"), unique("Phòng Dữ liệu & AI")

    created = await app_client.post(URL, json={"name": f"  {data}  "}, headers=headers)
    assert created.status_code == 201, created.text
    department = created.json()
    assert department["name"] == data
    assert department["is_active"] is True

    active_only = (await app_client.get(URL, headers=headers)).json()["items"]
    assert {"id": department["id"], "name": data} in active_only
    assert all(item["id"] != inactive for item in active_only)
    everything = (
        await app_client.get(URL, params={"include_inactive": "true"}, headers=headers)
    ).json()["items"]
    assert {"id": inactive, "name": "Phòng Đã Ngừng", "is_active": False} in everything

    renamed = await app_client.patch(
        f"{URL}/{department['id']}", json={"name": data_ai}, headers=headers
    )
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["name"] == data_ai
    same = await app_client.patch(
        f"{URL}/{department['id']}", json={"name": data_ai}, headers=headers
    )
    assert same.status_code == 200

    assert await audit_rows(session_factory, "department.created") == [
        (str(department["id"]), {"changes": {"name": {"before": None, "after": data}}})
    ]
    assert await audit_rows(session_factory, "department.renamed") == [
        (
            str(department["id"]),
            {"changes": {"name": {"before": data, "after": data_ai}}},
        )
    ]


async def test_department_names_are_validated_and_unique(admin_account, app_client) -> None:
    headers = await admin_headers(app_client)
    accounting = unique("Phòng Kế toán")
    first = await app_client.post(URL, json={"name": accounting}, headers=headers)
    second = await app_client.post(URL, json={"name": unique("Phòng Nhân sự")}, headers=headers)
    assert first.status_code == second.status_code == 201

    duplicate = await app_client.post(URL, json={"name": accounting.upper()}, headers=headers)
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "duplicate_department"
    clash = await app_client.patch(
        f"{URL}/{second.json()['id']}", json={"name": f" {accounting.lower()} "}, headers=headers
    )
    assert clash.status_code == 409
    for name in ("", "   ", "x" * 151):
        invalid = await app_client.post(URL, json={"name": name}, headers=headers)
        assert invalid.status_code in (400, 422), name
    missing = await app_client.patch(f"{URL}/999999999", json={"name": "Phòng Ma"}, headers=headers)
    assert missing.status_code == 404


async def test_only_admin_manages_departments(employee_account, app_client) -> None:
    headers = await auth_headers(app_client, employee_account.email, EMPLOYEE_PASSWORD)
    assert (await app_client.get(URL, headers=headers)).status_code == 403
    assert (
        await app_client.post(URL, json={"name": "Phòng X"}, headers=headers)
    ).status_code == 403
    assert (
        await app_client.patch(f"{URL}/1", json={"name": "Phòng Y"}, headers=headers)
    ).status_code == 403
