"""Admin exports activity logs to Excel/PDF with the current filters (UC5.11)."""

import io
import json
import uuid

import openpyxl
import pytest
from sqlalchemy import text
from test_account_admin import (
    ACCOUNTS_URL,
    EMPLOYEE_PASSWORD,
    admin_headers,
    auth_headers,
)

from app.modules.audit import service as audit_service

pytestmark = pytest.mark.database

URL = "/api/v1/audit-events/export"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def sheet_text(content: bytes) -> str:
    workbook = openpyxl.load_workbook(io.BytesIO(content))
    return "\n".join(
        " | ".join("" if cell is None else str(cell) for cell in row)
        for sheet in workbook.worksheets
        for row in sheet.iter_rows(values_only=True)
    )


async def seed(app_client, session_factory, employee_account) -> dict[str, str]:
    headers = await admin_headers(app_client)
    locked = await app_client.post(
        f"{ACCOUNTS_URL}/{employee_account.id}/lock",
        json={"reason": "kiểm tra bảo mật"},
        headers=headers,
    )
    assert locked.status_code == 200
    async with session_factory.begin() as session:
        await session.execute(
            text(
                "INSERT INTO audit_events (id, action, outcome, target_type, target_id, metadata)"
                " VALUES (:i, 'job.updated', 'SUCCESS', 'job_posting', '42', CAST(:m AS jsonb))"
            ),
            {"i": uuid.uuid4(), "m": json.dumps({"changes": {"description": "NỘI DUNG KÍN"}})},
        )
    return headers


async def exported_rows(session_factory) -> list[dict]:
    async with session_factory() as session:
        return list(
            await session.scalars(
                text(
                    "SELECT metadata FROM audit_events"
                    " WHERE action='audit.exported' ORDER BY timestamp"
                )
            )
        )


async def test_admin_exports_filtered_logs_to_excel_and_pdf(
    employee_account, admin_account, app_client, session_factory
) -> None:
    headers = await seed(app_client, session_factory, employee_account)

    excel = await app_client.get(
        URL, params={"format": "xlsx", "action": "account.locked"}, headers=headers
    )
    assert excel.status_code == 200, excel.text
    assert excel.headers["content-type"] == XLSX
    assert "attachment" in excel.headers["content-disposition"]
    content = sheet_text(excel.content)
    assert "account.locked" in content
    assert "kiểm tra bảo mật" in content
    assert str(employee_account.id) in content
    assert "Test Administrator" in content  # người xuất
    assert "account.created" not in content  # đúng bộ lọc

    everything = await app_client.get(URL, params={"format": "xlsx"}, headers=headers)
    assert everything.status_code == 200
    all_text = sheet_text(everything.content)
    assert "job.updated" in all_text
    assert "NỘI DUNG KÍN" not in all_text  # metadata ẩn như màn hình xem

    pdf = await app_client.get(URL, params={"format": "pdf"}, headers=headers)
    assert pdf.status_code == 200
    assert pdf.headers["content-type"] == "application/pdf"
    assert pdf.content.startswith(b"%PDF")

    records = await exported_rows(session_factory)
    assert [(r["export_format"], r["result_count"]) for r in records][:1] == [("xlsx", 1)]
    assert {r["export_format"] for r in records} == {"xlsx", "pdf"}


async def test_export_rejects_empty_and_oversized_results(
    employee_account, admin_account, app_client, session_factory, monkeypatch
) -> None:
    headers = await seed(app_client, session_factory, employee_account)

    empty = await app_client.get(
        URL, params={"format": "xlsx", "action": "khong.ton.tai"}, headers=headers
    )
    assert empty.status_code == 404
    assert empty.json()["error"]["code"] == "no_audit_events"

    monkeypatch.setattr(audit_service, "EXPORT_MAX_ROWS", 1)
    too_many = await app_client.get(URL, params={"format": "pdf"}, headers=headers)
    assert too_many.status_code == 422
    assert too_many.json()["error"]["code"] == "audit_export_too_large"
    assert await exported_rows(session_factory) == []


async def test_only_admin_exports_logs(employee_account, app_client) -> None:
    headers = await auth_headers(app_client, employee_account.email, EMPLOYEE_PASSWORD)
    response = await app_client.get(URL, params={"format": "xlsx"}, headers=headers)
    assert response.status_code == 403
