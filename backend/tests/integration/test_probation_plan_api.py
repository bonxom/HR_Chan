"""Probation plan agent: draft from recruitment data, then assign the approved batch."""

import json
from datetime import UTC, datetime, timedelta

import pytest
from apply_support import apply_cleanup, insert_criteria_set, outbox_rows
from sqlalchemy import text
from test_probation_offer import Store, principal
from test_probation_tasks import (
    COMPANY_TZ_OFFSET,
    MANAGER,
    as_manager,
    as_trainee,
    due,
    make_world,
)

from app.integrations.llm.screening import ScreeningProviderError
from app.modules.applications.screening_contracts import ReasonCode
from app.modules.notifications.payloads import QUEUED_PREFIX

__all__ = ["apply_cleanup"]
pytestmark = pytest.mark.database


def _task(title, focus=None):
    return {
        "title": title,
        "description": f"Mô tả {title}",
        "acceptance_criteria": ["Có sản phẩm bàn giao", "Trình bày được với quản lý"],
        "focus_area": focus,
    }


PLAN = {
    "week_1_2": [_task("Làm quen hệ thống"), _task("Cài môi trường")],
    "month_1": [_task("Viết API đầu tiên", "Docker")],
    "month_2": [_task("Tự xử lý một tính năng")],
}


class FakeLlm:
    model = "fake-plan-model"

    def __init__(self, reply=PLAN):
        self.reply = reply
        self.calls: list[tuple[dict, float | None]] = []

    async def probation_plan(self, context, *, timeout=None):
        from app.integrations.llm.metering import current_ai_call_context

        assert current_ai_call_context().execution_source == "API"
        self.calls.append((context, timeout))
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply

    async def aclose(self):
        pass


class Api:
    def __init__(self, settings, llm):
        self.settings = settings
        self.llm = llm

    async def __call__(self, who, method, path, **kwargs):
        from httpx import ASGITransport, AsyncClient

        from app.core.security import get_current_principal
        from app.main import create_app

        app = create_app(self.settings, storage=Store(), screening_llm=self.llm)
        app.dependency_overrides[get_current_principal] = lambda: who
        async with app.router.lifespan_context(app):
            async with AsyncClient(transport=ASGITransport(app), base_url="http://t") as client:
                return await client.request(method, MANAGER + path, **kwargs)


@pytest.fixture
def fake_llm():
    return FakeLlm()


@pytest.fixture
def api(settings, fake_llm):
    return Api(settings, fake_llm)


def _criterion(cid, name, score, quote):
    return {
        "criterion_id": cid,
        "name": name,
        "description": name,
        "weight": 50,
        "is_mandatory": False,
        "min_score": None,
        "score": score,
        "contribution": score / 2,
        "explanation": f"Nguyễn Văn Ứng Viên – {name}",
        "evidence_quote": quote,
        "meets_mandatory": None,
    }


async def add_recruitment_data(session_factory, world):
    """Screening result (Docker weak) and an interview rating SQL 2/5 with a comment."""
    async with session_factory.begin() as session:
        job = await session.scalar(
            text("SELECT job_id FROM applications WHERE id=:a"), {"a": world["application"]}
        )
        criteria_set = await insert_criteria_set(session, job_id=job, created_by=world["hr"])
        ids = {}
        for name, weight in (("Python", 40), ("Docker", 30), ("SQL", 30)):
            ids[name] = await session.scalar(
                text(
                    "INSERT INTO criteria(criteria_set_id,name,description,weight,is_mandatory)"
                    " VALUES (:s,:n,:d,:w,false) RETURNING id"
                ),
                {"s": criteria_set, "n": name, "d": name, "w": weight},
            )
        ai_result = {
            "model": "m",
            "scored_at": "2026-12-01T00:00:00Z",
            "criteria_set_id": criteria_set,
            "criteria_version_no": 1,
            "job_threshold": 60,
            "recommendation": "CONSIDER",
            "reason_codes": [],
            "criteria": [
                _criterion(ids["Python"], "Python", 85, "5 năm Python"),
                _criterion(ids["Docker"], "Docker", 40, None),
            ],
        }
        await session.execute(
            text("UPDATE applications SET ai_result=CAST(:r AS jsonb) WHERE id=:a"),
            {"r": json.dumps(ai_result), "a": world["application"]},
        )
        interview = await session.scalar(
            text(
                "INSERT INTO interviews (application_id, interviewer_id, start_at, end_at,"
                " status, auto_scheduled, created_by) VALUES (:a, :i, now() - interval '20 days',"
                " now() - interval '20 days' + interval '1 hour', 'COMPLETED', false, :i)"
                " RETURNING id"
            ),
            {"a": world["application"], "i": world["hr"]},
        )
        await session.execute(
            text(
                "INSERT INTO interview_results (interview_id, result, no_show, evaluation,"
                " comment, entered_by) VALUES (:i, 'PASS', false, CAST(:e AS jsonb), :c, :by)"
            ),
            {
                "i": interview,
                "e": json.dumps({str(ids["Python"]): 4, str(ids["SQL"]): 2}),
                "c": "Nguyễn Văn Ứng Viên cần học thêm SQL, gọi 0912345678",
                "by": world["hr"],
            },
        )


@pytest.fixture
async def world(apply_cleanup, session_factory):
    built = await make_world(session_factory)
    await add_recruitment_data(session_factory, built)
    return built


async def test_draft_builds_context_from_recruitment_round(api, world, fake_llm):
    response = await api(as_manager(world), "POST", f"/probations/{world['probation']}/plan-draft")
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "private, no-store"
    body = response.json()
    assert [p["key"] for p in body["phases"]] == ["week_1_2", "month_1", "month_2"]
    assert [p["label"] for p in body["phases"]] == ["Tuần 1–2", "Tháng 1", "Tháng 2"]
    assert [t["title"] for t in body["phases"][0]["tasks"]] == [
        "Làm quen hệ thống",
        "Cài môi trường",
    ]
    assert body["phases"][1]["tasks"][0]["focus_area"] == "Docker"
    for phase in body["phases"]:
        for task in phase["tasks"]:
            assert task["acceptance_criteria"]
            due_local = datetime.fromisoformat(task["due_at"]).astimezone(UTC) + COMPANY_TZ_OFFSET
            assert due_local.date() <= world["end_date"]
    assert [(f["name"], f["source"]) for f in body["focus_areas"]] == [
        ("Docker", "screening"),
        ("SQL", "interview"),
    ]
    assert body["focus_available"] is True
    assert body["model"] == "fake-plan-model"

    [(context, timeout)] = fake_llm.calls
    assert timeout <= 60
    assert context["job"]["title"] == "Lập trình viên Backend"
    assert context["job"]["department"] == "Phòng Kỹ thuật"
    assert context["probation"]["duration_days"] == 61
    assert context["strong_areas"] == ["Python"]
    flat = json.dumps(context, ensure_ascii=False)
    for secret in ("Nguyễn Văn Ứng Viên", "Lê Thử Việc", "0912345678", world["trainee_email"]):
        assert secret not in flat
    assert "cần học thêm SQL" in flat


async def test_draft_access_and_errors(api, world, settings, session_factory):
    path = f"/probations/{world['probation']}/plan-draft"
    other = principal(world["other_manager"], "DEPT_MANAGER")
    assert (await api(other, "POST", path)).status_code == 404
    assert (await api(as_trainee(world), "POST", path)).status_code == 403

    concluded = await make_world(session_factory, status="PASSED")
    refused = await api(
        as_manager(concluded), "POST", f"/probations/{concluded['probation']}/plan-draft"
    )
    assert (refused.status_code, refused.json()["error"]["code"]) == (409, "probation_concluded")

    unconfigured = await Api(settings, None)(as_manager(world), "POST", path)
    assert (unconfigured.status_code, unconfigured.json()["error"]["code"]) == (
        503,
        "ai_not_configured",
    )


async def test_draft_with_no_time_left(api, session_factory, apply_cleanup):
    today = (datetime.now(UTC) + COMPANY_TZ_OFFSET).date()
    ended = await make_world(session_factory, start=today - timedelta(days=70), days=60)
    response = await api(as_manager(ended), "POST", f"/probations/{ended['probation']}/plan-draft")
    assert (response.status_code, response.json()["error"]["code"]) == (
        409,
        "probation_no_time_left",
    )


@pytest.mark.parametrize(
    ("reply", "status", "code"),
    [
        ({"week_1_2": []}, 502, "ai_invalid_output"),
        (ScreeningProviderError(ReasonCode.INVALID_AI_OUTPUT), 502, "ai_invalid_output"),
        (ScreeningProviderError(ReasonCode.PROVIDER_UNAVAILABLE, True), 503, "ai_unavailable"),
    ],
)
async def test_draft_provider_failures(settings, world, reply, status, code):
    response = await Api(settings, FakeLlm(reply))(
        as_manager(world), "POST", f"/probations/{world['probation']}/plan-draft"
    )
    assert (response.status_code, response.json()["error"]["code"]) == (status, code)


async def test_draft_is_rate_limited(api, world):
    path = f"/probations/{world['probation']}/plan-draft"
    for _ in range(10):
        assert (await api(as_manager(world), "POST", path)).status_code == 200
    blocked = await api(as_manager(world), "POST", path)
    assert (blocked.status_code, blocked.json()["error"]["code"]) == (429, "rate_limited")
    assert blocked.headers["retry-after"]


def _batch(*tasks):
    return {"tasks": list(tasks)}


def _item(title, days=5, criteria=("Có báo cáo",)):
    return {
        "title": title,
        "description": f"Làm {title}",
        "acceptance_criteria": list(criteria),
        "due_at": due(days),
    }


async def test_batch_creates_all_tasks_with_one_email(api, world, session_factory):
    response = await api(
        as_manager(world),
        "POST",
        f"/probations/{world['probation']}/tasks/batch",
        json=_batch(_item("Task A", 3, ["Tiêu chí 1", "Tiêu chí 2"]), _item("Task B", 8)),
    )
    assert response.status_code == 201, response.text
    items = response.json()["items"]
    assert [item["title"] for item in items] == ["Task A", "Task B"]
    assert items[0]["description"] == (
        "Làm Task A\n\nTiêu chí nghiệm thu:\n- Tiêu chí 1\n- Tiêu chí 2"
    )
    [email] = await outbox_rows(session_factory, "PROBATION_PLAN_ASSIGNED")
    assert email.to_email == world["trainee_email"]
    assert "2 task" in email.subject
    lines = json.loads(email.body.removeprefix(QUEUED_PREFIX))["redacted"]["text"].splitlines()
    assert any(line.startswith("- Task A, hạn ") for line in lines)
    assert any(line.startswith("- Task B, hạn ") for line in lines)
    assert await outbox_rows(session_factory, "PROBATION_TASK_ASSIGNED") == []
    async with session_factory() as session:
        audits = await session.scalar(
            text("SELECT count(*) FROM audit_events WHERE action='probation.task_created'")
        )
    assert audits == 2


async def test_batch_is_all_or_nothing(api, world, session_factory):
    response = await api(
        as_manager(world),
        "POST",
        f"/probations/{world['probation']}/tasks/batch",
        json=_batch(_item("Task hợp lệ"), _item("Task quá hạn", days=-2)),
    )
    assert (response.status_code, response.json()["error"]["code"]) == (422, "invalid_task")
    assert response.json()["error"]["message"].startswith("Task 2:")
    async with session_factory() as session:
        count = await session.scalar(
            text("SELECT count(*) FROM probation_tasks WHERE probation_id=:p"),
            {"p": world["probation"]},
        )
    assert count == 0
    assert await outbox_rows(session_factory, "PROBATION_PLAN_ASSIGNED") == []


async def test_batch_validation_and_access(api, world):
    path = f"/probations/{world['probation']}/tasks/batch"
    assert (await api(as_manager(world), "POST", path, json=_batch())).status_code == 422
    too_many = _batch(*[_item(f"T{i}") for i in range(21)])
    assert (await api(as_manager(world), "POST", path, json=too_many)).status_code == 422
    long = _item("Dài")
    long["description"] = "x" * 4990
    refused = await api(as_manager(world), "POST", path, json=_batch(long))
    assert (refused.status_code, refused.json()["error"]["code"]) == (422, "invalid_task")
    other = principal(world["other_manager"], "DEPT_MANAGER")
    assert (await api(other, "POST", path, json=_batch(_item("X")))).status_code == 404
