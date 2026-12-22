"""Probation plan agent: draft from the manager's files, then assign with references."""

import io
import json
import zipfile
from datetime import UTC, datetime, timedelta

import pytest
from apply_support import apply_cleanup, outbox_rows
from cv_samples import make_docx, make_image_only_pdf, make_pdf
from sqlalchemy import text
from test_probation_offer import Store, principal
from test_probation_tasks import (
    COMPANY_TZ_OFFSET,
    MANAGER,
    TRAINEE,
    FakeScanner,
    MemoryStorage,
    as_manager,
    as_trainee,
    due,
    make_world,
)

from app.integrations.antivirus.client import ScanVerdict
from app.integrations.llm.screening import ScreeningProviderError
from app.modules.applications.screening_contracts import ReasonCode
from app.modules.notifications.payloads import QUEUED_PREFIX

__all__ = ["apply_cleanup"]
pytestmark = pytest.mark.database

PLAN_TEXT = "Ke hoach thu viec cho Le Thu Viec: hoc FastAPI, viet API danh sach"
PLAN_DOCX = make_docx(PLAN_TEXT)
GUIDE_PDF = make_pdf("Huong dan API noi bo")
STYLE_DOCX = make_docx("Quy uoc dat ten bien")


def _xlsx():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("xl/workbook.xml", "<x/>")
    return buffer.getvalue()


def _task(title, start="2000-01-01", due_on="2000-01-02", refs=()):
    return {
        "title": title,
        "description": f"Mô tả {title}",
        "acceptance_criteria": ["Có sản phẩm bàn giao", "Trình bày được với quản lý"],
        "start_date": start,
        "due_date": due_on,
        "reference_indexes": list(refs),
    }


PLAN = {"tasks": [_task("Đọc tài liệu API", refs=[0]), _task("Viết API đầu tiên", refs=[0, 9])]}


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
        self.storage = MemoryStorage()
        self.scanner = FakeScanner()

    async def __call__(self, who, method, path, **kwargs):
        from httpx import ASGITransport, AsyncClient

        from app.core.security import get_current_principal
        from app.main import create_app

        app = create_app(
            self.settings,
            storage=Store(),
            screening_llm=self.llm,
            scanner=self.scanner,
            probation_storage=self.storage,
        )
        app.dependency_overrides[get_current_principal] = lambda: who
        async with app.router.lifespan_context(app):
            async with AsyncClient(transport=ASGITransport(app), base_url="http://t") as client:
                return await client.request(method, path, **kwargs)


@pytest.fixture
def fake_llm():
    return FakeLlm()


@pytest.fixture
def api(settings, fake_llm):
    return Api(settings, fake_llm)


@pytest.fixture
async def world(apply_cleanup, session_factory):
    world = await make_world(session_factory)
    async with session_factory.begin() as session:
        await session.execute(
            text("UPDATE accounts SET full_name='Le Thu Viec' WHERE id=:t"), {"t": world["trainee"]}
        )
    return world


def _files(plan=("ke-hoach.docx", PLAN_DOCX), references=(("api.pdf", GUIDE_PDF),)):
    parts = [("plan_file", (plan[0], plan[1], "application/octet-stream"))] if plan else []
    parts += [("reference_files", (n, d, "application/octet-stream")) for n, d in references]
    return parts


async def draft(api, world, *, who=None, deadline=None, **files):
    return await api(
        who or as_manager(world),
        "POST",
        f"{MANAGER}/probations/{world['probation']}/plan-draft",
        data={"deadline": (deadline or world["end_date"]).isoformat()},
        files=_files(**files),
    )


def _code(response):
    return response.status_code, response.json()["error"]["code"]


def _today():
    return (datetime.now(UTC) + COMPANY_TZ_OFFSET).date()


async def test_draft_reads_files_and_schedules_tasks(api, world, fake_llm):
    response = await draft(api, world)
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "private, no-store"
    body = response.json()
    assert body["deadline"] == world["end_date"].isoformat()
    assert [(f["name"], f["kind"], f["truncated"]) for f in body["files"]] == [
        ("ke-hoach.docx", "plan", False),
        ("api.pdf", "reference", False),
    ]
    first, second = body["tasks"]
    assert first["starts_on"] == body["first_day"]
    assert first["due_at"].endswith("T17:00:00+07:00")
    assert (first["reference_indexes"], second["reference_indexes"]) == ([0], [0])
    assert body["model"] == "fake-plan-model"

    [(context, timeout)] = fake_llm.calls
    assert timeout <= 90
    assert "hoc FastAPI" in context["plan"]["text"]
    assert context["references"] == [
        {"index": 0, "name": "api.pdf", "text": "Huong dan API noi bo"}
    ]
    assert context["schedule"]["deadline"] == world["end_date"].isoformat()
    assert "Le Thu Viec" not in json.dumps(context, ensure_ascii=False)
    assert world["trainee_email"] not in json.dumps(context)
    assert api.storage.blobs == {}


async def test_draft_access_deadline_and_file_errors(api, world, settings, session_factory):
    other = principal(world["other_manager"], "DEPT_MANAGER")
    assert (await draft(api, world, who=other)).status_code == 404
    assert (await draft(api, world, who=as_trainee(world))).status_code == 403
    for deadline in (world["end_date"] + timedelta(days=1), _today() - timedelta(days=1)):
        assert _code(await draft(api, world, deadline=deadline)) == (422, "invalid_deadline")

    four = tuple((f"r{i}.pdf", GUIDE_PDF) for i in range(4))
    assert _code(await draft(api, world, references=four)) == (422, "too_many_references")
    assert (await draft(api, world, plan=None)).status_code == 422
    for plan in (("a.txt", b"plain text"), ("scan.pdf", make_image_only_pdf())):
        response = await draft(api, world, plan=plan)
        assert response.status_code == 422, response.text
        assert response.json()["error"]["message"].startswith(plan[0])
    xlsx = await draft(api, world, references=(("bang.xlsx", _xlsx()),))
    assert _code(xlsx) == (422, "invalid_file")
    api.scanner.verdict = ScanVerdict.INFECTED
    assert _code(await draft(api, world)) == (422, "file_infected")
    api.scanner.verdict = ScanVerdict.CLEAN
    assert api.llm.calls == []

    concluded = await make_world(session_factory, status="PASSED")
    assert _code(await draft(api, concluded)) == (409, "probation_concluded")
    assert _code(await draft(Api(settings, None), world)) == (503, "ai_not_configured")


async def test_draft_with_no_time_left(api, session_factory, apply_cleanup):
    world = await make_world(session_factory, start=_today() - timedelta(days=70), days=60)
    assert _code(await draft(api, world)) == (409, "probation_no_time_left")


@pytest.mark.parametrize(
    ("reply", "status", "code"),
    [
        (ScreeningProviderError(ReasonCode.INVALID_AI_OUTPUT), 502, "ai_invalid_output"),
        (ScreeningProviderError(ReasonCode.PROVIDER_UNAVAILABLE), 503, "ai_unavailable"),
        ({"tasks": []}, 502, "ai_invalid_output"),
        ({"week_1_2": [_task("Cũ")]}, 502, "ai_invalid_output"),
    ],
)
async def test_draft_provider_failures(settings, world, reply, status, code):
    assert _code(await draft(Api(settings, FakeLlm(reply)), world)) == (status, code)


async def test_draft_is_rate_limited(api, world):
    for _ in range(10):
        assert (await draft(api, world)).status_code == 200
    blocked = await draft(api, world)
    assert _code(blocked) == (429, "rate_limited")
    assert int(blocked.headers["retry-after"]) > 0


# ---- batch ---------------------------------------------------------------------------


def _item(title, days=5, refs=(), starts_on=None):
    return {
        "title": title,
        "description": f"Mô tả {title}",
        "acceptance_criteria": ["Có báo cáo"],
        "starts_on": (starts_on or _today()).isoformat(),
        "due_at": due(days=days),
        "reference_indexes": list(refs),
    }


REFERENCES = (("api.pdf", GUIDE_PDF), ("quy-uoc.docx", STYLE_DOCX))


async def batch(api, world, *tasks, references=REFERENCES, who=None, payload=None):
    return await api(
        who or as_manager(world),
        "POST",
        f"{MANAGER}/probations/{world['probation']}/tasks/batch",
        data={"payload": payload if payload is not None else json.dumps({"tasks": list(tasks)})},
        files=[("reference_files", (n, d, "application/octet-stream")) for n, d in references],
    )


async def _count(session_factory, sql):
    async with session_factory() as session:
        return await session.scalar(text(sql))


async def test_batch_attaches_linked_references_with_one_email(api, world, session_factory):
    later = _today() + timedelta(days=1)
    response = await batch(
        api,
        world,
        _item("Đọc tài liệu", days=3, refs=[0]),
        _item("Viết API", days=6, refs=[0, 1], starts_on=later),
        _item("Tổng kết", days=8),
    )
    assert response.status_code == 201, response.text
    read, write, wrap = response.json()["items"]
    assert [a["file_name"] for a in read["attachments"]] == ["api.pdf"]
    assert [a["file_name"] for a in write["attachments"]] == ["api.pdf", "quy-uoc.docx"]
    assert wrap["attachments"] == []
    assert write["starts_on"] == later.isoformat()
    assert "Tiêu chí nghiệm thu:\n- Có báo cáo" in read["description"]
    # Mỗi tài liệu được quét một lần, lưu một bản cho mỗi task liên kết.
    assert api.scanner.scanned == 2
    assert len(api.storage.blobs) == 3

    path = f"{TRAINEE}/probation-tasks/{write['id']}/attachments"
    download = await api(as_trainee(world), "GET", f"{path}/1")
    assert (download.status_code, download.content) == (200, STYLE_DOCX)
    removed = await api(
        as_manager(world), "DELETE", f"{MANAGER}/probation-tasks/{read['id']}/attachments/0"
    )
    assert removed.status_code == 200
    assert (await api(as_trainee(world), "GET", f"{path}/0")).content == GUIDE_PDF

    [mail] = await outbox_rows(session_factory, "PROBATION_PLAN_ASSIGNED")
    assert mail.to_email == world["trainee_email"]
    body = json.loads(mail.body.removeprefix(QUEUED_PREFIX))["redacted"]["text"]
    assert "3 task" in body
    assert "- Đọc tài liệu: bắt đầu " in body
    assert await outbox_rows(session_factory, "PROBATION_TASK_ASSIGNED") == []
    created = await _count(
        session_factory, "SELECT count(*) FROM audit_events WHERE action='probation.task_created'"
    )
    assert created == 3


async def test_batch_is_all_or_nothing_and_cleans_up_files(api, world, session_factory):
    response = await batch(api, world, _item("Hợp lệ", refs=[0]), _item("Quá khứ", days=-1))
    assert _code(response) == (422, "invalid_task")
    assert response.json()["error"]["message"].startswith("Task 2:")
    assert api.scanner.scanned == 0

    missing = await batch(api, world, _item("Thiếu tệp", refs=[2]))
    assert _code(missing) == (422, "invalid_task")
    assert missing.json()["error"]["message"].startswith("Task 1:")
    api.scanner.verdict = ScanVerdict.INFECTED
    infected = await batch(api, world, _item("Có tệp", refs=[1]))
    assert _code(infected) == (422, "file_infected")
    assert infected.json()["error"]["message"].startswith("quy-uoc.docx")
    api.scanner.verdict = ScanVerdict.CLEAN

    api.storage.fail = True
    assert (await batch(api, world, _item("Kho lỗi", refs=[0]))).status_code == 503
    api.storage.fail = False
    assert api.storage.blobs == {}
    assert await _count(session_factory, "SELECT count(*) FROM probation_tasks") == 0


async def test_batch_validation_and_access(api, world):
    yesterday = _today() - timedelta(days=1)
    assert (await batch(api, world)).status_code == 422
    assert (await batch(api, world, *[_item(f"T{i}") for i in range(31)])).status_code == 422
    assert (await batch(api, world, _item("Lặp", refs=[0, 0]))).status_code == 422
    past = await batch(api, world, _item("Bắt đầu hôm qua", starts_on=yesterday))
    assert _code(past) == (422, "invalid_task")
    assert (await batch(api, world, payload="không phải JSON")).status_code == 422
    other = principal(world["other_manager"], "DEPT_MANAGER")
    assert (await batch(api, world, _item("Khác"), who=other)).status_code == 404
    assert (await batch(api, world, _item("NV"), who=as_trainee(world))).status_code == 403
    assert api.storage.blobs == {}
