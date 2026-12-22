"""Probation plan agent: scheduling, document budget, context and normalization."""

from datetime import date, datetime

import pytest

from app.core.interview_scheduler import COMPANY_TZ
from app.modules.probation.plan_service import (
    DocumentText,
    PlanInvalid,
    build_plan_context,
    compose_description,
    first_schedulable_day,
    fit_documents,
    normalize_plan,
    schedule,
)

# Thứ Sáu 15/01/2027 là ngày nghỉ trong các ví dụ dưới đây.
HOLIDAYS = frozenset({date(2027, 1, 15)})


def _now(day, hour):
    return datetime(2027, 1, day, hour, tzinfo=COMPANY_TZ)


def test_first_day_is_today_before_five_pm_on_a_working_day():
    assert first_schedulable_day(_now(13, 9), HOLIDAYS) == date(2027, 1, 13)


def test_first_day_moves_after_five_pm_weekends_and_holidays():
    assert first_schedulable_day(_now(13, 17), HOLIDAYS) == date(2027, 1, 14)
    assert first_schedulable_day(_now(14, 18), HOLIDAYS) == date(2027, 1, 18)  # bỏ 15, 16, 17
    assert first_schedulable_day(_now(16, 9), HOLIDAYS) == date(2027, 1, 18)


def _schedule(start, due):
    return schedule(
        start, due, first_day=date(2027, 1, 13), deadline=date(2027, 1, 29), holidays=HOLIDAYS
    )


def test_schedule_keeps_working_days_inside_the_window():
    assert _schedule(date(2027, 1, 13), date(2027, 1, 14)) == (date(2027, 1, 13), date(2027, 1, 14))


def test_schedule_clamps_to_the_first_day_and_the_deadline():
    assert _schedule(date(2027, 1, 1), date(2027, 2, 20)) == (date(2027, 1, 13), date(2027, 1, 29))


def test_schedule_moves_start_forward_and_due_back_to_working_days():
    # Bắt đầu thứ Bảy 16 → thứ Hai 18; hạn thứ Sáu nghỉ 15 → thứ Năm 14 < bắt đầu → bằng bắt đầu.
    assert _schedule(date(2027, 1, 16), date(2027, 1, 15)) == (date(2027, 1, 18), date(2027, 1, 18))
    # Hạn Chủ nhật 24 → thứ Sáu 22.
    assert _schedule(date(2027, 1, 18), date(2027, 1, 24)) == (date(2027, 1, 18), date(2027, 1, 22))


def test_schedule_start_falls_back_when_no_working_day_is_left_before_the_deadline():
    result = schedule(
        date(2027, 1, 16),
        date(2027, 1, 17),
        first_day=date(2027, 1, 13),
        deadline=date(2027, 1, 17),
        holidays=HOLIDAYS,
    )
    assert result == (date(2027, 1, 14), date(2027, 1, 14))


def test_fit_documents_cuts_the_plan_and_shares_the_reference_budget():
    plan = DocumentText("ke-hoach.pdf", "plan", "p" * 40_000, False)
    refs = [
        DocumentText("a.docx", "reference", "a" * 20_000, False),
        DocumentText("b.pdf", "reference", "b" * 5_000, True),
    ]
    fitted, truncated = fit_documents(plan, refs)
    assert [len(doc.text) for doc in fitted] == [30_000, 15_000, 5_000]
    assert [doc.truncated for doc in fitted] == [True, True, True]
    assert truncated is True

    fitted, truncated = fit_documents(DocumentText("k.pdf", "plan", "ngắn", False), [])
    assert [doc.text for doc in fitted] == ["ngắn"]
    assert truncated is False


def test_context_holds_documents_and_dates_and_scrubs_the_trainee():
    documents = [
        DocumentText("ke-hoach.pdf", "plan", "Kế hoạch cho Lê Thử Việc (le@example.com)", False),
        DocumentText("api.pdf", "reference", "Tài liệu API nội bộ", False),
    ]
    context = build_plan_context(
        today=date(2027, 1, 13),
        first_day=date(2027, 1, 13),
        deadline=date(2027, 1, 19),
        end_date=date(2027, 2, 12),
        holidays=HOLIDAYS,
        documents=documents,
        pii=["Lê Thử Việc", "le@example.com"],
    )
    assert context["schedule"] == {
        "today": "2027-01-13",
        "first_day": "2027-01-13",
        "deadline": "2027-01-19",
        "probation_end": "2027-02-12",
        "working_days": ["2027-01-13", "2027-01-14", "2027-01-18", "2027-01-19"],
    }
    assert context["plan"]["name"] == "ke-hoach.pdf"
    assert context["references"] == [{"index": 0, "name": "api.pdf", "text": "Tài liệu API nội bộ"}]
    flat = str(context)
    assert "Lê Thử Việc" not in flat
    assert "le@example.com" not in flat
    assert "Kế hoạch cho" in flat


def _task(title="Task", start="2027-01-13", due="2027-01-14", **extra):
    return {
        "title": title,
        "description": "Mô tả",
        "acceptance_criteria": ["Tiêu chí"],
        "start_date": start,
        "due_date": due,
        **extra,
    }


def _normalize(raw, reference_count=2):
    return normalize_plan(
        raw,
        reference_count=reference_count,
        first_day=date(2027, 1, 13),
        deadline=date(2027, 1, 29),
        holidays=HOLIDAYS,
    )


def test_normalize_schedules_trims_sorts_and_filters_references():
    raw = {
        "tasks": [
            _task("Sau", start="2027-01-20", due="2027-01-24", reference_indexes=[1, 1, 5, -1]),
            _task(
                "  " + "T" * 250,
                start="2027-01-13",
                due="2027-01-13",
                description="D" * 2000,
                acceptance_criteria=["  ", *[f"c{i}" for i in range(7)]],
                reference_indexes=[0],
            ),
        ]
    }
    first, second = _normalize(raw)
    assert first["title"] == "T" * 200
    assert len(first["description"]) == 1500
    assert first["acceptance_criteria"] == [f"c{i}" for i in range(5)]
    assert (first["starts_on"], first["due_on"]) == (date(2027, 1, 13), date(2027, 1, 13))
    assert first["reference_indexes"] == [0]
    assert second["title"] == "Sau"
    assert (second["starts_on"], second["due_on"]) == (date(2027, 1, 20), date(2027, 1, 22))
    assert second["reference_indexes"] == [1]


def test_normalize_skips_unusable_tasks_and_caps_the_count():
    raw = {"tasks": [_task(acceptance_criteria=["  "]), *[_task(f"T{i}") for i in range(40)]]}
    tasks = _normalize(raw)
    assert len(tasks) == 30
    assert tasks[0]["title"] == "T0"
    assert tasks[0]["reference_indexes"] == []


@pytest.mark.parametrize(
    "raw",
    [
        None,
        {},
        {"tasks": []},
        {"tasks": [_task(acceptance_criteria=[" "])]},
        {"tasks": [_task(start="ngày mai")]},
        {"tasks": [_task()], "extra": 1},
    ],
)
def test_normalize_rejects_invalid_output(raw):
    with pytest.raises(PlanInvalid):
        _normalize(raw)


def test_compose_description_appends_acceptance_criteria():
    assert compose_description("Làm X", ["A", "B"]) == "Làm X\n\nTiêu chí nghiệm thu:\n- A\n- B"
    assert compose_description("", ["A"]) == "Tiêu chí nghiệm thu:\n- A"
    assert compose_description("  ", []) is None
