"""AI job draft normalization: correctable output is fixed, the rest is rejected."""

from decimal import Decimal

import pytest

from app.modules.recruitment.draft_service import JobDraftInvalid, normalize_draft
from app.modules.recruitment.schemas import DESCRIPTION_MAX


def criterion(name: str, weight, mandatory: bool = False, min_score=None) -> dict:
    row = {
        "name": name,
        "description": f"Mô tả {name}",
        "is_mandatory": mandatory,
        "weight": weight,
    }
    if min_score is not None:
        row["min_score"] = min_score
    return row


def raw(criteria: list[dict], **overrides) -> dict:
    data = {
        "description": "Phát triển API",
        "requirements": "- Python",
        "benefits": "- Bảo hiểm",
        "criteria": criteria,
    }
    data.update(overrides)
    return data


def weights(draft) -> list[Decimal]:
    return [row.weight for row in draft.criteria]


def test_valid_output_is_kept_as_is():
    draft = normalize_draft(
        raw([criterion("Python", 50, True, 70), criterion("SQL", 30), criterion("Giao tiếp", 20)]),
        model="m1",
    )
    assert weights(draft) == [50, 30, 20]
    assert draft.criteria[0].is_mandatory and draft.criteria[0].min_score == 70
    assert draft.model == "m1"


@pytest.mark.parametrize("given", [[40, 30, 27], [60, 40, 30], [1, 1, 1]])
def test_weights_are_rescaled_to_exactly_100(given):
    draft = normalize_draft(raw([criterion(f"C{i}", w) for i, w in enumerate(given)]), model="m")
    assert sum(weights(draft)) == 100
    assert all(w >= 1 for w in weights(draft))


def test_remainder_goes_to_largest_weight():
    draft = normalize_draft(
        raw([criterion("A", 40), criterion("B", 30), criterion("C", 27)]), model="m"
    )
    # 40/97, 30/97, 27/97 floored -> 41, 30, 27 = 98; the remainder of 2 goes to A.
    assert weights(draft)[0] == max(weights(draft))
    assert sum(weights(draft)) == 100


def test_mandatory_floor_defaults_and_optional_floor_is_removed():
    draft = normalize_draft(
        raw([criterion("A", 50, True), criterion("B", 30, False, 60), criterion("C", 20)]),
        model="m",
    )
    assert draft.criteria[0].min_score == 50
    assert draft.criteria[1].min_score is None
    assert "min_score" not in draft.criteria[1].model_fields_set


def test_duplicate_names_are_dropped_case_insensitively():
    draft = normalize_draft(
        raw(
            [
                criterion("Python", 40),
                criterion(" python ", 20),
                criterion("SQL", 30),
                criterion("Docker", 30),
            ]
        ),
        model="m",
    )
    assert [row.name for row in draft.criteria] == ["Python", "SQL", "Docker"]
    assert sum(weights(draft)) == 100


def test_long_text_is_truncated_to_posting_limits():
    draft = normalize_draft(
        raw([criterion("A", 50), criterion("B", 30), criterion("C", 20)], description="x" * 9000),
        model="m",
    )
    assert len(draft.description) == DESCRIPTION_MAX


def test_extra_criteria_are_capped_at_eight():
    draft = normalize_draft(raw([criterion(f"C{i}", 10) for i in range(10)]), model="m")
    assert len(draft.criteria) == 8
    assert sum(weights(draft)) == 100


@pytest.mark.parametrize(
    "bad",
    [
        {"criteria": []},
        raw([criterion("A", 50), criterion("a", 50)]),  # fewer than 3 after dedup
        raw([criterion("A", 50), criterion("B", 30), criterion("C", 20)], description=""),
        raw([criterion("A", -5), criterion("B", 30), criterion("C", 20)]),
        raw([criterion("A", "abc"), criterion("B", 30), criterion("C", 20)]),
        raw([criterion("A", 50), criterion("B", 30), criterion("C", 20)], extra="x"),
        raw([criterion("A", 50, True, 140), criterion("B", 30), criterion("C", 20)]),
    ],
)
def test_uncorrectable_output_is_rejected(bad):
    with pytest.raises(JobDraftInvalid):
        normalize_draft(bad, model="m")
