"""Probation round D2: probation effectiveness report and export (UC1.14, UC1.15)."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from io import BytesIO

import openpyxl
import pytest
from apply_support import apply_cleanup, insert_department
from pypdf import PdfReader
from sqlalchemy import text
from test_probation_offer import principal
from test_probation_tasks import COMPANY_TZ_OFFSET, Api, make_world

__all__ = ["apply_cleanup"]
pytestmark = pytest.mark.database

REPORT = "/api/v1/reports/probation"


@pytest.fixture
def api(settings):
    return Api(settings)


def today():
    return (datetime.now(UTC) + COMPANY_TZ_OFFSET).date()


async def add_task(
    session_factory, world, *, due_days, submitted_days=None, result=None, deleted=False
):
    """A task due ``due_days`` from now; optionally submitted ``submitted_days`` from now."""
    now = datetime.now(UTC)
    async with session_factory.begin() as session:
        task = await session.scalar(
            text(
                "INSERT INTO probation_tasks (probation_id, title, due_at, created_by,"
                " deleted_at, delete_reason) VALUES (:p, 'Task', :d, :m, :da, :dr) RETURNING id"
            ),
            {
                "p": world["probation"],
                "d": now + timedelta(days=due_days),
                "m": world["manager"],
                "da": now if deleted else None,
                "dr": "Giao nhầm" if deleted else None,
            },
        )
        if submitted_days is not None:
            await session.execute(
                text(
                    "INSERT INTO task_submissions (task_id, content_link, submitted_at, result,"
                    " review_comment, reviewed_by, reviewed_at) VALUES (:t, 'https://x', :s,"
                    " CAST(:r AS pass_fail), :c, :rb, :ra)"
                ),
                {
                    "t": task,
                    "s": now + timedelta(days=submitted_days),
                    "r": result,
                    "c": "Nhận xét" if result else None,
                    "rb": world["manager"] if result else None,
                    "ra": now if result else None,
                },
            )


async def seed(session_factory):
    t = today()
    passed = await make_world(session_factory, start=t - timedelta(days=65), status="PASSED")
    failed = await make_world(session_factory, start=t - timedelta(days=63), status="FAILED")
    overdue = await make_world(session_factory, start=t - timedelta(days=61))
    running = await make_world(session_factory, start=t - timedelta(days=10), days=30)
    async with session_factory.begin() as session:
        dept_a = await session.scalar(
            text("SELECT department_id FROM probations WHERE id=:p"), {"p": passed["probation"]}
        )
        # make_world reuses one department; move two probations to a second one.
        dept_b = await insert_department(session, "Phòng Vận hành")
        await session.execute(
            text("UPDATE probations SET department_id=:d WHERE id = ANY(:p)"),
            {"d": dept_b, "p": [overdue["probation"], running["probation"]]},
        )
        job_of_passed = await session.scalar(
            text(
                "SELECT a.job_id FROM probations p JOIN applications a ON a.id = p.application_id"
                " WHERE p.id=:p"
            ),
            {"p": passed["probation"]},
        )
    await add_task(session_factory, passed, due_days=-20, submitted_days=-21, result="PASS")
    await add_task(session_factory, passed, due_days=-20, submitted_days=-19, result="PASS")
    await add_task(session_factory, passed, due_days=-20)
    await add_task(session_factory, passed, due_days=-20, deleted=True)
    await add_task(session_factory, failed, due_days=-20, submitted_days=-21, result="FAIL")
    return dict(
        hr=passed["hr"], manager=passed["manager"], dept_a=dept_a, dept_b=dept_b, job=job_of_passed
    )


def window(**extra):
    t = today()
    return {
        "from_date": (t - timedelta(days=30)).isoformat(),
        "to_date": (t + timedelta(days=30)).isoformat(),
        **extra,
    }


async def test_report_numbers(api, apply_cleanup, session_factory):
    ids = await seed(session_factory)
    hr = principal(ids["hr"], "HR")
    response = await api(hr, "GET", REPORT, params=window())
    assert response.status_code == 200, response.text
    assert "Lê Thử Việc" not in response.text
    body = response.json()
    summary = body["summary"]
    assert {
        k: summary[k]
        for k in (
            "total_probations",
            "ongoing_count",
            "passed_count",
            "failed_count",
            "overdue_unconcluded_count",
        )
    } == {
        "total_probations": 4,
        "ongoing_count": 2,
        "passed_count": 1,
        "failed_count": 1,
        "overdue_unconcluded_count": 1,
    }
    assert Decimal(summary["pass_rate"]) == Decimal("50.00")
    assert summary["pass_rate_sample"] == {"sample_count": 2, "is_small_sample": True}
    assert Decimal(summary["avg_duration_days"]) == Decimal("53.50")
    tasks = body["tasks"]
    assert {
        k: tasks[k]
        for k in (
            "total_tasks",
            "submitted_count",
            "on_time_count",
            "late_count",
            "not_submitted_count",
            "passed_count",
            "failed_count",
        )
    } == {
        "total_tasks": 4,
        "submitted_count": 3,
        "on_time_count": 2,
        "late_count": 1,
        "not_submitted_count": 1,
        "passed_count": 2,
        "failed_count": 1,
    }
    assert Decimal(tasks["avg_tasks_per_probation"]) == Decimal("1.00")
    assert Decimal(tasks["on_time_rate"]) == Decimal("66.67")
    assert Decimal(tasks["task_pass_rate"]) == Decimal("66.67")
    rows = {row["department_id"]: row for row in body["by_department"]}
    assert set(rows) == {ids["dept_a"], ids["dept_b"]}
    assert (
        rows[ids["dept_a"]]["total_probations"],
        rows[ids["dept_a"]]["passed_count"],
        rows[ids["dept_a"]]["failed_count"],
    ) == (2, 1, 1)
    assert Decimal(rows[ids["dept_a"]]["pass_rate"]) == Decimal("50.00")
    assert Decimal(rows[ids["dept_a"]]["task_pass_rate"]) == Decimal("66.67")
    assert rows[ids["dept_b"]]["pass_rate"] is None
    assert rows[ids["dept_b"]]["task_pass_rate"] is None


async def test_report_filters_and_access(api, apply_cleanup, session_factory):
    ids = await seed(session_factory)
    hr = principal(ids["hr"], "HR")
    by_dept = await api(hr, "GET", REPORT, params=window(department_id=ids["dept_a"]))
    assert by_dept.json()["summary"]["total_probations"] == 2
    assert by_dept.json()["filters"]["department_name"]
    by_job = await api(hr, "GET", REPORT, params=window(job_id=ids["job"]))
    assert by_job.json()["summary"]["total_probations"] == 1
    t = today()
    empty = await api(
        hr,
        "GET",
        REPORT,
        params={
            "from_date": (t + timedelta(days=200)).isoformat(),
            "to_date": (t + timedelta(days=210)).isoformat(),
        },
    )
    assert empty.status_code == 200
    assert empty.json()["summary"]["total_probations"] == 0
    assert empty.json()["summary"]["pass_rate"] is None
    assert empty.json()["by_department"] == []
    bad = await api(hr, "GET", REPORT, params={"from_date": t.isoformat()})
    assert bad.status_code == 422
    assert (await api(principal(ids["manager"], "DEPT_MANAGER"), "GET", REPORT)).status_code == 403
    assert (
        await api(
            principal(ids["manager"], "DEPT_MANAGER"),
            "GET",
            f"{REPORT}/export",
            params={"format": "xlsx"},
        )
    ).status_code == 403


async def test_report_export_xlsx_pdf_and_audit(api, apply_cleanup, session_factory):
    ids = await seed(session_factory)
    hr = principal(ids["hr"], "HR")
    xlsx = await api(hr, "GET", f"{REPORT}/export", params=window(format="xlsx"))
    assert xlsx.status_code == 200, xlsx.text
    workbook = openpyxl.load_workbook(BytesIO(xlsx.content))
    cells = [str(c.value) for ws in workbook for row in ws.iter_rows() for c in row if c.value]
    assert "Báo cáo hiệu quả thử việc" in cells
    assert not any("Lê Thử Việc" in value for value in cells)
    pdf = await api(hr, "GET", f"{REPORT}/export", params=window(format="pdf"))
    assert pdf.status_code == 200, pdf.text
    pdf_text = "".join(page.extract_text() for page in PdfReader(BytesIO(pdf.content)).pages)
    assert "thử việc" in pdf_text
    async with session_factory() as session:
        exported = await session.scalar(
            text(
                "SELECT count(*) FROM audit_events WHERE action='report.exported'"
                " AND target_id='probation'"
            )
        )
    assert exported == 2
    t = today()
    empty = await api(
        hr,
        "GET",
        f"{REPORT}/export",
        params={
            "format": "xlsx",
            "from_date": (t + timedelta(days=200)).isoformat(),
            "to_date": (t + timedelta(days=210)).isoformat(),
        },
    )
    assert empty.status_code == 409
