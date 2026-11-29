"""Evidence validation and deterministic screening calculations."""

import unicodedata
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

from app.modules.applications.screening_contracts import (
    AiResult,
    CriterionAssessment,
    CriterionResult,
    ReasonCode,
    Recommendation,
    ScoringContext,
    ScreeningValidationError,
)

CENT = Decimal("0.01")


def canonical_cv_text(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).split())


def build_ai_result(
    context: ScoringContext,
    assessments: list[CriterionAssessment],
    cv_text: str,
    *,
    model: str,
    scored_at: datetime,
) -> tuple[Decimal, AiResult]:
    criteria_ids = [item.criterion_id for item in context.criteria]
    if (
        not criteria_ids
        or len(set(criteria_ids)) != len(criteria_ids)
        or any(item.weight <= 0 for item in context.criteria)
        or sum((item.weight for item in context.criteria), Decimal(0)) != 100
    ):
        raise ScreeningValidationError(ReasonCode.CRITERIA_INVALID)
    assessment_ids = [item.criterion_id for item in assessments]
    if len(set(assessment_ids)) != len(assessment_ids) or set(criteria_ids) != set(assessment_ids):
        raise ScreeningValidationError(ReasonCode.INVALID_AI_OUTPUT)
    by_id = {item.criterion_id: item for item in assessments}
    source = canonical_cv_text(cv_text)
    rows = []
    total = Decimal(0)
    for criterion in context.criteria:
        assessment = by_id[criterion.criterion_id]
        quote = assessment.evidence_quote
        if (quote is None and assessment.score > 0) or (
            quote is not None and canonical_cv_text(quote) not in source
        ):
            raise ScreeningValidationError(ReasonCode.UNVERIFIED_EVIDENCE)
        contribution = assessment.score * criterion.weight / Decimal(100)
        total += contribution
        meets = None
        if criterion.is_mandatory and criterion.min_score is not None:
            meets = assessment.score >= criterion.min_score
        rows.append(
            CriterionResult(
                **criterion.model_dump(),
                score=assessment.score,
                contribution=contribution.quantize(CENT, rounding=ROUND_HALF_UP),
                explanation=assessment.explanation,
                evidence_quote=quote,
                meets_mandatory=meets,
            )
        )
    total = total.quantize(CENT, rounding=ROUND_HALF_UP)
    missing = any(row.is_mandatory and row.min_score is None for row in rows)
    failed = any(row.meets_mandatory is False for row in rows)
    reasons = []
    if missing:
        recommendation = Recommendation.REVIEW_REQUIRED
        reasons.append(ReasonCode.MANDATORY_THRESHOLD_MISSING)
    elif total >= context.job_threshold and not failed:
        recommendation = Recommendation.INVITE_RECOMMENDED
        reasons.append(ReasonCode.THRESHOLD_MET)
    elif total < max(Decimal(0), context.job_threshold - 10):
        recommendation = Recommendation.LOW_SCORE
        reasons.append(ReasonCode.LOW_SCORE)
    else:
        recommendation = Recommendation.CONSIDER
    if failed:
        reasons.append(ReasonCode.MANDATORY_NOT_MET)
    if total < context.job_threshold:
        reasons.append(ReasonCode.BELOW_THRESHOLD)
    return total, AiResult(
        model=model,
        scored_at=scored_at,
        criteria_set_id=context.criteria_set_id,
        criteria_version_no=context.criteria_version_no,
        job_threshold=context.job_threshold,
        recommendation=recommendation,
        reason_codes=reasons,
        criteria=rows,
    )
