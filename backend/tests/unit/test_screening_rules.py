from datetime import UTC, datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.modules.applications.screening_contracts import (
    CriterionAssessment,
    CriterionSnapshot,
    ParsedCv,
    ScoringContext,
    ScreeningValidationError,
)
from app.modules.applications.screening_rules import build_ai_result, canonical_cv_text


def context(*, threshold="80", mandatory=True, criterion_threshold="70"):
    return ScoringContext(
        job_id=1,
        job_title="Engineer",
        job_description=None,
        job_requirements=None,
        criteria_set_id=1,
        criteria_version_no=1,
        job_threshold=Decimal(threshold),
        criteria=[
            CriterionSnapshot(
                criterion_id=1,
                name="Python",
                description="Python skills",
                weight=Decimal("100"),
                is_mandatory=mandatory,
                min_score=Decimal(criterion_threshold) if criterion_threshold is not None else None,
            )
        ],
    )


def assessment(score):
    return CriterionAssessment(
        criterion_id=1,
        score=Decimal(score),
        explanation="CV describes Python",
        evidence_quote="Python developer",
    )


def result(score, **kwargs):
    return build_ai_result(
        context(**kwargs),
        [assessment(score)],
        "Python developer",
        model="configured-model",
        scored_at=datetime.now(UTC),
    )


@pytest.mark.parametrize(
    ("score", "expected"),
    [("80", "INVITE_RECOMMENDED"), ("70", "CONSIDER"), ("69.99", "LOW_SCORE"), ("0", "LOW_SCORE")],
)
def test_recommendation_boundaries(score, expected):
    total, saved = result(score)
    assert total == Decimal(score)
    assert saved.recommendation == expected
    assert saved.criteria[0].score == Decimal(score)


def test_high_score_fails_mandatory_threshold():
    _, saved = result("85", criterion_threshold="90")
    assert saved.recommendation == "CONSIDER"
    assert saved.criteria[0].meets_mandatory is False
    assert "mandatory_not_met" in saved.reason_codes


def test_missing_threshold_requires_review_with_score():
    total, saved = result("95", criterion_threshold=None)
    assert total == Decimal("95.00")
    assert saved.recommendation == "REVIEW_REQUIRED"
    assert saved.criteria[0].meets_mandatory is None
    assert "mandatory_threshold_missing" in saved.reason_codes


def test_optional_criterion_and_low_job_threshold():
    _, saved = result("0", mandatory=False, criterion_threshold=None, threshold="5")
    assert saved.recommendation == "CONSIDER"
    assert saved.criteria[0].meets_mandatory is None
    _, saved = result("90", mandatory=False, criterion_threshold=None)
    assert saved.recommendation == "INVITE_RECOMMENDED"


def test_decimal_weighting_rounds_total_once():
    criteria = context(mandatory=False).model_copy(
        update={
            "criteria": [
                CriterionSnapshot(
                    criterion_id=1,
                    name="Python",
                    description="Python",
                    weight=Decimal("50"),
                    is_mandatory=False,
                    min_score=None,
                ),
                CriterionSnapshot(
                    criterion_id=2,
                    name="SQL",
                    description="SQL",
                    weight=Decimal("50"),
                    is_mandatory=False,
                    min_score=None,
                ),
            ]
        }
    )
    total, saved = build_ai_result(
        criteria,
        [
            assessment("80.01"),
            CriterionAssessment(
                criterion_id=2, score=Decimal("80"), explanation="SQL", evidence_quote="SQL"
            ),
        ],
        "Python developer and SQL",
        model="model",
        scored_at=datetime.now(UTC),
    )
    assert total == Decimal("80.01")
    assert saved.criteria[0].contribution == Decimal("40.01")
    assert saved.model_dump(mode="json")["criteria"][0]["score"] == "80.01"


@pytest.mark.parametrize("score", [True, "80", float("nan"), float("inf"), -1, 101, 1.001])
def test_assessments_reject_invalid_numbers(score):
    with pytest.raises(ValidationError):
        CriterionAssessment(criterion_id=1, score=score, explanation="Reason", evidence_quote="CV")


@pytest.mark.parametrize(
    "kind", ["missing", "duplicate", "foreign", "weight", "fabricated", "unsupported"]
)
def test_unreliable_results_are_rejected(kind):
    criteria = context()
    rows = [assessment("80")]
    if kind == "missing":
        rows = []
    if kind == "duplicate":
        rows.append(rows[0])
    if kind == "foreign":
        rows = [rows[0].model_copy(update={"criterion_id": 2})]
    if kind == "weight":
        criteria = criteria.model_copy(
            update={"criteria": [criteria.criteria[0].model_copy(update={"weight": Decimal("90")})]}
        )
    if kind == "fabricated":
        rows = [rows[0].model_copy(update={"evidence_quote": "Imaginary qualification"})]
    if kind == "unsupported":
        rows = [rows[0].model_copy(update={"evidence_quote": None})]
    with pytest.raises(ScreeningValidationError):
        build_ai_result(
            criteria, rows, "Python developer", model="model", scored_at=datetime.now(UTC)
        )


def test_canonical_evidence_and_zero_without_quote():
    assert canonical_cv_text("Ｐython\n developer") == "Python developer"
    total, _ = build_ai_result(
        context(),
        [assessment("80")],
        "Ｐython\n developer",
        model="model",
        scored_at=datetime.now(UTC),
    )
    assert total == Decimal("80.00")
    total, saved = build_ai_result(
        context(),
        [
            CriterionAssessment(
                criterion_id=1, score=0, explanation="No supporting evidence", evidence_quote=None
            )
        ],
        "Other text",
        model="model",
        scored_at=datetime.now(UTC),
    )
    assert total == 0 and saved.criteria[0].evidence_quote is None


def test_profile_requires_all_categories_and_rejects_unknown_fields():
    assert ParsedCv(education=[], skills=[], experience=[], certificates=[]).skills == []
    with pytest.raises(ValidationError):
        ParsedCv(education=[], skills=[], experience=[], certificates=[], invented="qualification")
    with pytest.raises(ValidationError):
        ParsedCv(education=[], experience=[], certificates=[])


@pytest.mark.parametrize("missing", ["schema_version", "prompt_version", "boolean_version"])
def test_cached_profiles_require_explicit_typed_version_markers(missing):
    from app.modules.applications.screening_contracts import ParsedProfile
    from app.modules.applications.screening_repository import cached_profile

    profile = ParsedProfile(
        model="model", profile=ParsedCv(education=[], skills=[], experience=[], certificates=[])
    ).model_dump(mode="json")
    assert cached_profile(profile) is not None
    if missing == "boolean_version":
        profile["schema_version"] = True
    else:
        del profile[missing]
    assert cached_profile(profile) is None
