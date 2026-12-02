"""Candidate comparison: anonymized context and strict output normalization."""

import json

import pytest

from app.modules.applications.compare_service import (
    CompareInvalid,
    build_compare_context,
    normalize_comparison,
)


def ai_result(*rows):
    return {
        "schema_version": 1,
        "prompt_version": "cv-scorer-v1",
        "model": "m",
        "scored_at": "2026-11-30T03:00:00Z",
        "criteria_set_id": 1,
        "criteria_version_no": 1,
        "job_threshold": "70.00",
        "recommendation": "CONSIDER",
        "reason_codes": [],
        "criteria": [
            {
                "criterion_id": cid,
                "name": name,
                "description": name,
                "weight": "50.00",
                "is_mandatory": mandatory,
                "min_score": "60.00" if mandatory else None,
                "score": f"{score:.2f}",
                "contribution": "0.00",
                "explanation": f"Nhận xét {name}",
                "evidence_quote": "có" if score else None,
                "meets_mandatory": (score >= 60) if mandatory else None,
            }
            for cid, name, score, mandatory in rows
        ],
    }


def profile(description):
    return {
        "schema_version": 1,
        "prompt_version": "cv-parser-v1",
        "model": "m",
        "profile": {
            "education": [],
            "skills": ["Python"],
            "experience": [
                {
                    "company": "FPT",
                    "role": "Dev",
                    "period": "2020 - 2023",
                    "description": description,
                }
            ],
            "certificates": [],
        },
    }


ITEMS = [
    {
        "label": "A",
        "ai_total_score": "82.50",
        "recommendation": "INVITE_RECOMMENDED",
        "ai_result": ai_result((1, "Python", 90, True), (2, "SQL", 70, False)),
        "parsed_data": profile("Nguyễn Văn An làm việc cùng Trần Thị Bình; mail an@x.vn"),
    },
    {
        "label": "B",
        "ai_total_score": "55.00",
        "recommendation": "LOW_SCORE",
        "ai_result": ai_result((1, "Python", 40, True), (2, "SQL", 0, False)),
        "parsed_data": None,
    },
]
PII = ["Nguyễn Văn An", "an@x.vn", "0911111111", "Trần Thị Bình", "binh@y.vn", "0922222222"]
JOB = {"title": "Kỹ sư Backend", "requirements": "- Python"}


def test_context_uses_labels_and_scrubs_every_candidate_pii():
    context = build_compare_context(job=JOB, items=ITEMS, pii=PII)

    assert context["job"]["title"] == "Kỹ sư Backend"
    assert context["job"]["criteria"] == [
        {"name": "Python", "weight": 50.0, "is_mandatory": True, "min_score": 60.0},
        {"name": "SQL", "weight": 50.0, "is_mandatory": False, "min_score": None},
    ]
    first, second = context["candidates"]
    assert first["label"] == "A" and second["label"] == "B"
    assert first["ai_total_score"] == 82.5
    assert first["criteria"][0] == {
        "name": "Python",
        "score": 90.0,
        "explanation": "Nhận xét Python",
        "evidence_found": True,
        "meets_mandatory": True,
    }
    assert first["cv_profile_available"] is True
    assert second["cv_profile_available"] is False and second["cv_profile"] is None
    assert second["criteria"][1]["evidence_found"] is False
    dumped = json.dumps(context, ensure_ascii=False)
    for secret in PII:
        assert secret not in dumped
    assert "application_id" not in dumped and "full_name" not in dumped


def llm_reply(**overrides):
    data = {
        "summary": "A phù hợp hơn B.",
        "candidates": [
            {
                "label": "A",
                "strengths": ["Python vững"],
                "weaknesses": ["SQL trung bình"],
                "mandatory_assessment": "Đạt Python.",
            },
            {
                "label": "B",
                "strengths": ["Ham học"],
                "weaknesses": ["Chưa đạt Python"],
                "mandatory_assessment": "Chưa đạt.",
            },
        ],
        "ranking": [
            {"label": "A", "rank": 1, "reason": "Đạt tiêu chí bắt buộc"},
            {"label": "B", "rank": 2, "reason": "Thiếu Python"},
        ],
    }
    data.update(overrides)
    return data


def test_valid_output_is_mapped_by_label():
    result = normalize_comparison(llm_reply(), ["A", "B"])
    assert result.summary == "A phù hợp hơn B."
    assert result.items["A"].rank == 1 and result.items["B"].rank == 2
    assert result.items["B"].weaknesses == ["Chưa đạt Python"]
    assert result.items["A"].rank_reason == "Đạt tiêu chí bắt buộc"


def test_lists_and_text_are_clipped():
    reply = llm_reply()
    reply["candidates"][0]["strengths"] = ["x" * 900] * 7
    reply["summary"] = "s" * 3000
    result = normalize_comparison(reply, ["A", "B"])
    assert len(result.items["A"].strengths) == 4
    assert len(result.items["A"].strengths[0]) == 300
    assert len(result.summary) == 1000


@pytest.mark.parametrize(
    "bad",
    [
        llm_reply(ranking=[{"label": "A", "rank": 1, "reason": "r"}]),
        llm_reply(
            ranking=[
                {"label": "A", "rank": 1, "reason": "r"},
                {"label": "B", "rank": 1, "reason": "r"},
            ]
        ),
        llm_reply(
            ranking=[
                {"label": "A", "rank": 1, "reason": "r"},
                {"label": "B", "rank": 3, "reason": "r"},
            ]
        ),
        llm_reply(
            ranking=[
                {"label": "A", "rank": 1, "reason": "r"},
                {"label": "C", "rank": 2, "reason": "r"},
            ]
        ),
        llm_reply(candidates=llm_reply()["candidates"][:1]),
        llm_reply(candidates=llm_reply()["candidates"] + [llm_reply()["candidates"][0]]),
        llm_reply(summary=""),
        {"candidates": [], "ranking": []},
        "not a dict",
    ],
)
def test_inconsistent_output_is_rejected(bad):
    with pytest.raises(CompareInvalid):
        normalize_comparison(bad, ["A", "B"])


def test_empty_points_only_list_is_rejected():
    reply = llm_reply()
    reply["candidates"][1]["weaknesses"] = ["   "]
    with pytest.raises(CompareInvalid):
        normalize_comparison(reply, ["A", "B"])
