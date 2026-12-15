from datetime import date
from types import SimpleNamespace

import pytest

from app.modules.job_matching.rules import (
    MAX_CV_CHARS,
    build_query_context,
    explanation_context,
    fit_level,
    job_text,
    normalize_explanations,
    parse_query,
    query_text,
    strip_cv_header,
)

CV = """Nguyễn Văn An
Lập Trình Viên Backend
Email: an.nguyen@example.test | SĐT: 0912 345 678
Ngày sinh: 01/02/1998
Địa chỉ: 12 Láng Hạ, Hà Nội
https://github.com/annguyen

KINH NGHIỆM
3 năm Python, FastAPI, PostgreSQL tại Công ty ABC.
"""


def test_strip_cv_header_drops_name_lines_and_personal_labels():
    text = strip_cv_header(CV)
    assert "Nguyễn Văn An" not in text
    assert "Ngày sinh" not in text and "01/02/1998" not in text
    assert "Láng Hạ" not in text
    assert "3 năm Python, FastAPI, PostgreSQL" in text
    assert strip_cv_header("Sinh 1-2-1998, làm việc 01/2020 - 03/2023") == (
        "Sinh [ngày], làm việc 01/2020 - 03/2023"
    )


def test_query_context_scrubs_contacts_and_bounds_cv():
    context = build_query_context("Tìm việc backend, liên hệ me@mail.test 0987654321", CV)
    dumped = repr(context)
    for secret in (
        "me@mail.test",
        "0987654321",
        "an.nguyen@example.test",
        "0912 345 678",
        "github.com",
        "Nguyễn Văn An",
    ):
        assert secret not in dumped
    assert "Python" in context["cv"]
    long = build_query_context("", "Python " * MAX_CV_CHARS)
    assert len(long["cv"]) <= MAX_CV_CHARS
    assert build_query_context("Kế toán", None) == {"needs": "Kế toán", "cv": None}


def test_parse_query_validates_and_builds_embedding_text():
    query = parse_query(
        {
            "skills": ["Python", " FastAPI ", "python", ""],
            "roles": ["Backend Developer"],
            "experience_years": 3,
            "seniority": "Middle",
            "preferred_locations": ["Hà Nội"],
            "preferred_work_modes": [],
            "search_text": "Backend Python developer, 3 năm kinh nghiệm",
            "unexpected": "ignored",
        }
    )
    assert query.skills == ["Python", "FastAPI"]
    text = query_text(query)
    assert "Backend Developer" in text and "Python, FastAPI" in text and "3 năm" in text
    with pytest.raises(ValueError):
        parse_query({"skills": [], "roles": [], "search_text": ""})


@pytest.mark.parametrize(
    ("similarity", "level"),
    [(0.95, "HIGH"), (0.65, "HIGH"), (0.64, "MEDIUM"), (0.55, "MEDIUM"), (0.54, "LOW")],
)
def test_fit_level(similarity, level):
    assert fit_level(similarity) == level


def job(**overrides):
    values = dict(
        id=7,
        title="Backend Developer",
        work_mode="Toàn thời gian",
        location="Hà Nội",
        requirements="Python, PostgreSQL",
        description="Xây dựng API",
        deadline=date(2027, 1, 1),
    )
    values.update(overrides)
    return SimpleNamespace(**values)


def test_job_text_includes_content_and_criteria_names_only():
    text = job_text(job(), "Phòng Kỹ thuật", ["Kinh nghiệm Python"])
    for part in (
        "Backend Developer",
        "Phòng Kỹ thuật",
        "Toàn thời gian",
        "Hà Nội",
        "Python, PostgreSQL",
        "Xây dựng API",
        "Kinh nghiệm Python",
    ):
        assert part in text
    assert job_text(job(requirements=None, description=None), "P", []).count("None") == 0


def test_explanation_context_uses_refs_and_no_internal_scores():
    query = parse_query({"skills": ["Python"], "roles": [], "search_text": "Python"})
    context = explanation_context(query, [(job(), "Phòng Kỹ thuật", [("Python", True)])])
    assert context["jobs"][0]["ref"] == "J1"
    assert context["jobs"][0]["criteria"] == [{"name": "Python", "mandatory": True}]
    assert "id" not in context["jobs"][0]
    assert "search_text" not in context["candidate"]


def test_normalize_explanations_bounds_and_ignores_unknown_refs():
    raw = {
        "matches": [
            {"ref": "J1", "reasons": ["a", " a ", "b", "c", "d"], "missing": ["x" * 500]},
            {"ref": "J9", "reasons": ["ghost"], "missing": []},
        ]
    }
    result = normalize_explanations(raw, ["J1", "J2"])
    assert result["J1"][0] == ["a", "b", "c"]
    assert len(result["J1"][1][0]) <= 300
    assert "J9" not in result and "J2" not in result
    assert normalize_explanations({"bad": 1}, ["J1"]) == {}


def test_query_context_removes_typed_contact_details_everywhere():
    context = build_query_context(
        "Gọi Trần Thị Bình qua 0901234567",
        "Kinh nghiệm\nTrần Thị Bình dẫn dắt nhóm 5 người. Liên hệ binh@mail.test",
        ["Trần Thị Bình", "binh@mail.test", "0901234567"],
    )
    dumped = repr(context)
    for secret in ("Trần Thị Bình", "binh@mail.test", "0901234567"):
        assert secret not in dumped
    assert "dẫn dắt nhóm 5 người" in context["cv"]
