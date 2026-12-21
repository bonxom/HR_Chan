"""Probation plan agent: phase windows, due times, context, normalization and composition."""

from datetime import date, datetime

import pytest

from app.core.interview_scheduler import COMPANY_TZ
from app.modules.probation.plan_service import (
    PhaseWindow,
    PlanInvalid,
    build_plan_context,
    compose_description,
    normalize_plan,
    phase_windows,
    suggested_due,
)

START = date(2027, 1, 4)  # Thứ Hai


def _keys(windows):
    return [(w.key, w.starts_on, w.ends_on) for w in windows]


def test_sixty_day_probation_has_three_windows():
    end = date(2027, 3, 4)  # 60 ngày tính cả hai đầu
    windows = phase_windows(START, end, today=START)
    assert _keys(windows) == [
        ("week_1_2", date(2027, 1, 4), date(2027, 1, 17)),
        ("month_1", date(2027, 1, 18), date(2027, 2, 2)),
        ("month_2", date(2027, 2, 3), date(2027, 3, 4)),
    ]
    assert [w.label for w in windows] == ["Tuần 1–2", "Tháng 1", "Tháng 2"]


def test_short_probation_clips_and_drops_windows():
    assert _keys(phase_windows(START, date(2027, 1, 10), today=START)) == [
        ("week_1_2", date(2027, 1, 4), date(2027, 1, 10)),
    ]
    assert _keys(phase_windows(START, date(2027, 1, 24), today=START)) == [
        ("week_1_2", date(2027, 1, 4), date(2027, 1, 17)),
        ("month_1", date(2027, 1, 18), date(2027, 1, 24)),
    ]


def test_long_probation_keeps_month_two_until_the_end():
    windows = phase_windows(START, date(2027, 4, 3), today=START)
    assert windows[-1] == PhaseWindow("month_2", "Tháng 2", date(2027, 2, 3), date(2027, 4, 3))


def test_past_windows_are_dropped():
    windows = phase_windows(START, date(2027, 3, 4), today=date(2027, 1, 20))
    assert [w.key for w in windows] == ["month_1", "month_2"]
    assert phase_windows(START, date(2027, 3, 4), today=date(2027, 3, 5)) == []


def _at(day, hour=17):
    return datetime(day.year, day.month, day.day, hour, tzinfo=COMPANY_TZ)


def test_due_is_last_working_day_of_window_at_five_pm():
    window = PhaseWindow("week_1_2", "Tuần 1–2", date(2027, 1, 4), date(2027, 1, 17))
    now = _at(date(2027, 1, 4), 9)
    # 17/01 là Chủ Nhật, 15/01 (Thứ Sáu) là ngày nghỉ lễ → Thứ Năm 14/01.
    due = suggested_due(window, now=now, end_date=date(2027, 3, 4), holidays={date(2027, 1, 15)})
    assert due == _at(date(2027, 1, 14))


def test_due_moves_to_next_working_day_when_already_past():
    window = PhaseWindow("week_1_2", "Tuần 1–2", date(2027, 1, 4), date(2027, 1, 8))
    now = _at(date(2027, 1, 8), 18)  # đã quá 17:00 ngày cuối giai đoạn
    due = suggested_due(window, now=now, end_date=date(2027, 3, 4), holidays=set())
    assert due == _at(date(2027, 1, 11))


def test_due_never_after_probation_end():
    window = PhaseWindow("month_2", "Tháng 2", date(2027, 2, 3), date(2027, 3, 4))
    now = _at(date(2027, 3, 4), 18)
    due = suggested_due(window, now=now, end_date=date(2027, 3, 4), holidays=set())
    assert due == _at(date(2027, 3, 4))


AI_RESULT = {
    "model": "m",
    "scored_at": "2026-12-01T00:00:00Z",
    "criteria_set_id": 1,
    "criteria_version_no": 1,
    "job_threshold": 60,
    "recommendation": "CONSIDER",
    "reason_codes": [],
    "criteria": [
        {
            "criterion_id": 1,
            "name": "Python",
            "description": "Lập trình Python",
            "weight": 50,
            "is_mandatory": True,
            "min_score": None,
            "score": 85,
            "contribution": 42.5,
            "explanation": "Tốt",
            "evidence_quote": "5 năm Python",
            "meets_mandatory": True,
        },
        {
            "criterion_id": 2,
            "name": "Docker",
            "description": "Triển khai container",
            "weight": 50,
            "is_mandatory": False,
            "min_score": None,
            "score": 40,
            "contribution": 20,
            "explanation": "Nguyễn Văn Ứng Viên chưa nêu kinh nghiệm Docker",
            "evidence_quote": None,
            "meets_mandatory": None,
        },
    ],
}


def _context(ai_result=AI_RESULT, interviews=None):
    windows = phase_windows(START, date(2027, 3, 4), today=START)
    return build_plan_context(
        job=dict(
            title="Lập trình viên Backend",
            description="Xây API",
            requirements="Python, Docker",
            department="Phòng Kỹ thuật",
        ),
        windows=windows,
        start_date=START,
        end_date=date(2027, 3, 4),
        ai_result=ai_result,
        interviews=interviews or [],
        pii=["Nguyễn Văn Ứng Viên", "uv@example.com", "0912345678"],
    )


def test_context_collects_points_to_develop_and_scrubs_pii():
    interviews = [
        {
            "ratings": [{"name": "SQL", "rating": 2}, {"name": "Giao tiếp", "rating": 5}],
            "comment": "Anh Ứng Viên cần học thêm SQL, email uv@example.com",
        }
    ]
    context, focus = _context(interviews=interviews)
    assert context["probation"]["duration_days"] == 60
    assert [p["key"] for p in context["probation"]["phases"]] == ["week_1_2", "month_1", "month_2"]
    names = [item["name"] for item in context["focus_areas"]]
    assert names == ["Docker", "SQL"]
    assert context["strong_areas"] == ["Python", "Giao tiếp"]
    assert context["focus_available"] is True
    assert [(f["name"], f["source"]) for f in focus] == [
        ("Docker", "screening"),
        ("SQL", "interview"),
    ]
    flat = str(context)
    assert "Nguyễn Văn Ứng Viên" not in flat
    assert "uv@example.com" not in flat
    assert "cần học thêm SQL" in flat


def test_context_without_recruitment_data_still_works():
    context, focus = _context(ai_result=None)
    assert context["focus_areas"] == []
    assert context["focus_available"] is False
    assert focus == []
    assert context["job"]["title"] == "Lập trình viên Backend"


def test_area_found_weak_in_any_round_is_not_also_strong():
    interviews = [
        {
            "ratings": [{"name": "Python", "rating": 2}, {"name": "Docker", "rating": 5}],
            "comment": None,
        }
    ]
    context, _ = _context(interviews=interviews)
    assert [item["name"] for item in context["focus_areas"]] == ["Docker", "Python"]
    assert context["strong_areas"] == []


def test_good_results_without_weak_points_count_as_available():
    interviews = [{"ratings": [{"name": "SQL", "rating": 5}], "comment": None}]
    context, focus = _context(ai_result=None, interviews=interviews)
    assert focus == []
    assert context["focus_available"] is True


def test_long_comment_is_scrubbed_before_it_is_cut():
    comment = "x" * 990 + " uv@example.com"
    context, _ = _context(interviews=[{"ratings": [], "comment": comment}])
    [sent] = context["interviewer_comments"]
    assert "uv@" not in sent
    assert len(sent) <= 1000


def _task(n=1, **extra):
    return {
        "title": f"Task {n}",
        "description": "Mô tả",
        "acceptance_criteria": ["Tiêu chí"],
        **extra,
    }


def test_normalize_trims_and_keeps_requested_phases():
    raw = {
        "week_1_2": [_task(i) for i in range(8)],
        "month_1": [
            _task(
                title="x" * 300,
                description="d" * 2000,
                acceptance_criteria=["c" * 400] + [f"k{i}" for i in range(9)],
                focus_area="Docker",
            )
        ],
        "month_2": [_task()],
    }
    plan = normalize_plan(raw, ["week_1_2", "month_1"])
    assert set(plan) == {"week_1_2", "month_1"}
    assert len(plan["week_1_2"]) == 5
    task = plan["month_1"][0]
    assert len(task["title"]) == 200
    assert len(task["description"]) == 1500
    assert len(task["acceptance_criteria"]) == 5
    assert len(task["acceptance_criteria"][0]) == 300
    assert task["focus_area"] == "Docker"


@pytest.mark.parametrize(
    "raw",
    [
        "không phải JSON object",
        {"week_1_2": []},
        {"week_1_2": [{"title": "Thiếu tiêu chí", "description": "x"}]},
        {"week_1_2": [_task()], "unknown": []},
    ],
)
def test_normalize_rejects_invalid_output(raw):
    with pytest.raises(PlanInvalid):
        normalize_plan(raw, ["week_1_2"])


def test_compose_description_appends_acceptance_criteria():
    assert compose_description("Đọc tài liệu", ["Tóm tắt 1 trang", "Trình bày 10 phút"]) == (
        "Đọc tài liệu\n\nTiêu chí nghiệm thu:\n- Tóm tắt 1 trang\n- Trình bày 10 phút"
    )
    assert compose_description("  ", ["Chỉ có tiêu chí"]) == (
        "Tiêu chí nghiệm thu:\n- Chỉ có tiêu chí"
    )
    assert compose_description("Chỉ mô tả", []) == "Chỉ mô tả"
    assert compose_description(None, []) is None
