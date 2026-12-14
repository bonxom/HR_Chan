"""Talent-pool semantic search: CV text, query text and explanation envelopes (pure)."""

import pytest

from app.modules.talent_pool.schemas import TalentSearchIn
from app.modules.talent_pool.search_rules import (
    CV_TEXT_MAX,
    cv_text,
    normalize_talent_explanations,
    parse_talent_query,
    profile_summary,
    talent_query_text,
)

PII = ["Nguyễn Minh Anh", "minh.anh@example.test", "0911222333"]


def parsed(**profile):
    base = {
        "education": [
            {
                "institution": "Đại học Bách khoa",
                "degree": "Kỹ sư",
                "field_of_study": "CNTT",
                "period": "2016-2020",
            }
        ],
        "skills": ["Python", "FastAPI", "PostgreSQL"],
        "experience": [
            {
                "company": "Công ty ABC",
                "role": "Backend Developer",
                "period": "2020-2024",
                "description": "Xây dựng API, liên hệ Nguyễn Minh Anh qua minh.anh@example.test",
            }
        ],
        "certificates": [{"name": "AWS Developer", "issuer": "Amazon", "issued_at": "2023"}],
    }
    base.update(profile)
    return {"schema_version": 1, "prompt_version": "cv-parser-v1", "model": "m", "profile": base}


def test_cv_text_lists_skills_roles_education_and_scrubs_pii():
    text = cv_text(parsed(), PII)
    assert "Kỹ năng: Python, FastAPI, PostgreSQL" in text
    assert "Backend Developer" in text and "Công ty ABC" in text
    assert "Kỹ sư" in text and "AWS Developer" in text
    for value in PII:
        assert value not in text


def test_cv_text_is_bounded_and_rejects_unparsed_data():
    long = parsed(skills=[f"Skill {i}" for i in range(100)], experience=[])
    long["profile"]["experience"] = [
        {"company": "X", "role": "Dev", "period": None, "description": "a" * 2000}
    ] * 10
    assert len(cv_text(long, PII)) <= CV_TEXT_MAX
    assert cv_text(None, PII) is None
    assert cv_text({"profile": {}}, PII) is None
    assert cv_text(parsed(skills=[], experience=[], education=[], certificates=[]), PII) is None


def test_profile_summary_is_short_and_pii_free():
    summary = profile_summary(parsed(), PII)
    assert summary["skills"] == ["Python", "FastAPI", "PostgreSQL"]
    assert summary["experience"][0]["role"] == "Backend Developer"
    flat = str(summary)
    for value in PII:
        assert value not in flat


def test_query_text_puts_roles_and_skills_first():
    query = parse_talent_query(
        {
            "skills": ["Python", "python", "Docker"],
            "roles": ["Backend Developer"],
            "experience_years": 3,
            "search_text": "Ứng viên backend Python có kinh nghiệm Docker",
        }
    )
    assert query.skills == ["Python", "Docker"]
    assert talent_query_text(query).splitlines() == [
        "Vị trí: Backend Developer",
        "Kỹ năng: Python, Docker",
        "Kinh nghiệm: 3 năm",
        "Ứng viên backend Python có kinh nghiệm Docker",
    ]


def test_invalid_query_is_value_error():
    with pytest.raises(ValueError):
        parse_talent_query({"skills": ["x"]})


def test_explanations_keep_known_refs_and_bound_lists():
    raw = {
        "matches": [
            {
                "ref": "A",
                "matched_skills": ["Python", "Python", "SQL", "Docker", "Git", "AWS", "Linux"],
                "reasons": ["  Có   3 năm  Python  ", "r2", "r3", "r4"],
                "gaps": ["Thiếu Kubernetes"],
            },
            {"ref": "Z", "reasons": ["unknown ref"]},
            {"ref": "A", "reasons": ["duplicate ignored"]},
        ]
    }
    result = normalize_talent_explanations(raw, ["A", "B"])
    assert set(result) == {"A"}
    skills, reasons, gaps = result["A"]
    assert skills == ["Python", "SQL", "Docker", "Git", "AWS"]
    assert reasons == ["Có 3 năm Python", "r2", "r3"]
    assert gaps == ["Thiếu Kubernetes"]
    assert normalize_talent_explanations("garbage", ["A"]) == {}


@pytest.mark.parametrize(
    "body",
    [{}, {"query": "  "}, {"query": "Python", "job_id": 1}, {"job_id": 0}, {"query": "x" * 1001}],
)
def test_search_input_needs_exactly_one_source(body):
    with pytest.raises(ValueError):
        TalentSearchIn.model_validate(body)


def test_search_input_normalizes_whitespace():
    assert TalentSearchIn.model_validate({"query": "  Backend \n Python "}).query == (
        "Backend Python"
    )
    assert TalentSearchIn.model_validate({"job_id": 5}).job_id == 5
