"""Interview prep: PII scrubbing, context building and output normalization."""

import json

import pytest

from app.modules.interviews.prep_service import (
    PrepInvalid,
    build_prep_context,
    normalize_questions,
    scrub_pii,
)

NAME = "Nguyễn Văn An"


@pytest.mark.parametrize(
    ("text", "leaked"),
    [
        ("Liên hệ an.nguyen@gmail.com để biết thêm", "an.nguyen@gmail.com"),
        ("SĐT: 0912 345 678", "0912 345 678"),
        ("Gọi +84 912-345-678 nhé", "912-345-678"),
        ("Portfolio https://github.com/annguyen/repo", "github.com/annguyen"),
        ("Xem www.annguyen.dev", "annguyen.dev"),
        ("Tôi là Nguyễn Văn An, kỹ sư", "Nguyễn Văn An"),
        ("tôi là nguyen van an", "nguyen van an"),
        ("Anh Văn An phụ trách", "Văn An"),
        ("Cảm ơn An đã hỗ trợ", " An "),
    ],
)
def test_scrub_pii_removes_contact_details_and_name(text, leaked):
    assert leaked.lower() not in scrub_pii(text, [NAME]).lower()


@pytest.mark.parametrize(
    "text",
    [
        "Làm việc 2019 - 2023 tại FPT Software",
        "Soạn văn bản, quản lý 12 thành viên",
        "Tốt nghiệp Đại học Bách khoa Hà Nội năm 2020",
        "an toàn thông tin",
    ],
)
def test_scrub_pii_keeps_ordinary_text(text):
    assert scrub_pii(text, [NAME]) == text


PROFILE = {
    "schema_version": 1,
    "prompt_version": "cv-parser-v1",
    "model": "m",
    "profile": {
        "education": [
            {
                "institution": "Đại học Bách khoa Hà Nội",
                "degree": "Kỹ sư",
                "field_of_study": "CNTT",
                "period": "2016 - 2020",
            }
        ],
        "skills": ["Python", "FastAPI"],
        "experience": [
            {
                "company": "FPT Software",
                "role": "Backend Developer",
                "period": "2020 - 2023",
                "description": "Nguyễn Văn An xây dựng API, liên hệ an@x.vn hoặc 0912345678",
            }
        ],
        "certificates": [{"name": "AWS SAA", "issuer": "Amazon", "issued_at": "2022"}],
    },
}


def criterion(cid, name, score, *, quote="có", mandatory=False, meets=None):
    return {
        "criterion_id": cid,
        "name": name,
        "description": f"Mô tả {name}",
        "weight": "50.00",
        "is_mandatory": mandatory,
        "min_score": "60.00" if mandatory else None,
        "score": f"{score:.2f}",
        "contribution": "0.00",
        "explanation": f"Giải thích {name}",
        "evidence_quote": quote,
        "meets_mandatory": meets,
    }


AI_RESULT = {
    "schema_version": 1,
    "prompt_version": "cv-scorer-v1",
    "model": "m",
    "scored_at": "2026-11-30T04:00:00Z",
    "criteria_set_id": 1,
    "criteria_version_no": 1,
    "job_threshold": "70.00",
    "recommendation": "CONSIDER",
    "reason_codes": [],
    "criteria": [
        criterion(1, "Python", 90),
        criterion(2, "Docker", 40),
        criterion(3, "SQL", 80, quote=None),
        criterion(4, "Tiếng Anh", 75, mandatory=True, meets=False),
    ],
}
JOB = {"title": "Kỹ sư Backend", "description": "Phát triển API", "requirements": "- Python"}


def test_context_has_job_profile_and_only_weak_criteria():
    context = build_prep_context(
        job=JOB,
        parsed_data=PROFILE,
        ai_result=AI_RESULT,
        pii=[NAME, "an@x.vn", "0912345678"],
    )
    assert context["job"] == JOB
    assert context["cv_profile_available"] is True
    assert context["cv_profile"]["skills"] == ["Python", "FastAPI"]
    assert context["cv_profile"]["experience"][0]["company"] == "FPT Software"
    assert context["cv_profile"]["education"][0]["institution"] == "Đại học Bách khoa Hà Nội"
    assert [row["name"] for row in context["focus_criteria"]] == ["Docker", "SQL", "Tiếng Anh"]
    assert context["focus_criteria"][0] == {
        "name": "Docker",
        "description": "Mô tả Docker",
        "score": 40.0,
        "explanation": "Giải thích Docker",
        "evidence_found": True,
        "mandatory_not_met": False,
    }
    assert context["strong_criteria"] == ["Python"]
    dumped = json.dumps(context, ensure_ascii=False)
    for secret in ("Nguyễn Văn An", "an@x.vn", "0912345678"):
        assert secret not in dumped


@pytest.mark.parametrize("parsed", [None, {}, {"schema_version": 2}, "bad"])
def test_missing_or_invalid_profile_still_builds_context(parsed):
    context = build_prep_context(job=JOB, parsed_data=parsed, ai_result=None, pii=[NAME])
    assert context["cv_profile_available"] is False
    assert context["cv_profile"] is None
    assert context["focus_criteria"] == [] and context["strong_criteria"] == []


def question(text="Câu hỏi?", look="Điểm cần quan sát", related=None):
    row = {"question": text, "look_for": look}
    if related is not None:
        row["related_criterion"] = related
    return row


def raw(**groups):
    data = {
        "project_experience": [question()],
        "skill_gaps": [question(related="Docker")],
        "scenarios": [question()],
    }
    data.update(groups)
    return data


def test_valid_output_is_kept():
    result = normalize_questions(raw())
    assert result.skill_gaps[0].related_criterion == "Docker"
    assert result.project_experience[0].related_criterion is None


def test_groups_are_capped_and_text_truncated():
    result = normalize_questions(raw(scenarios=[question(text="x" * 900, related="   ")] * 8))
    assert len(result.scenarios) == 5
    assert len(result.scenarios[0].question) == 500
    assert result.scenarios[0].related_criterion is None


@pytest.mark.parametrize(
    "bad",
    [
        {},
        raw(scenarios=[]),
        raw(project_experience=[{"question": "", "look_for": "x"}]),
        raw(skill_gaps=[{"question": "q"}]),
        raw(extra=[question()]),
        "not a dict",
    ],
)
def test_uncorrectable_output_is_rejected(bad):
    with pytest.raises(PrepInvalid):
        normalize_questions(bad)
