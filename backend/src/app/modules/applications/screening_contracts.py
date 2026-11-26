"""Validated, versioned screening data shared by processing and HR reads."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, PlainSerializer


def _score_number(value: object) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        raise ValueError("A score must be a JSON number")
    return Decimal(str(value))


Amount = Annotated[
    Decimal,
    Field(ge=0, le=100, max_digits=5, decimal_places=2, allow_inf_nan=False),
    PlainSerializer(lambda value: format(value, ".2f"), return_type=str, when_used="json"),
]
Score = Annotated[Amount, BeforeValidator(_score_number)]
Text = Annotated[str, Field(min_length=1, max_length=2000)]
OptionalText = Annotated[str, Field(max_length=2000)] | None
PositiveId = Annotated[int, Field(strict=True, gt=0, le=9_223_372_036_854_775_807)]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, frozen=True)


class Education(Contract):
    institution: OptionalText
    degree: OptionalText
    field_of_study: OptionalText
    period: OptionalText


class Experience(Contract):
    company: OptionalText
    role: OptionalText
    period: OptionalText
    description: OptionalText


class Certificate(Contract):
    name: OptionalText
    issuer: OptionalText
    issued_at: OptionalText


class ParsedCv(Contract):
    education: Annotated[list[Education], Field(max_length=100)]
    skills: Annotated[
        list[Annotated[str, Field(min_length=1, max_length=150)]], Field(max_length=100)
    ]
    experience: Annotated[list[Experience], Field(max_length=100)]
    certificates: Annotated[list[Certificate], Field(max_length=100)]


class ParsedProfile(Contract):
    schema_version: Literal[1] = 1
    prompt_version: Literal["cv-parser-v1"] = "cv-parser-v1"
    model: str
    profile: ParsedCv


class CriterionSnapshot(Contract):
    criterion_id: PositiveId
    name: str
    description: str
    weight: Amount
    is_mandatory: bool
    threshold: Amount | None


class ScoringContext(Contract):
    job_id: PositiveId
    job_title: str
    job_description: str | None
    job_requirements: str | None
    criteria_set_id: PositiveId
    criteria_version_no: int
    job_threshold: Amount
    criteria: list[CriterionSnapshot]


class CriterionAssessment(Contract):
    criterion_id: PositiveId
    score: Score
    explanation: Text
    evidence_quote: Text | None


class Recommendation(StrEnum):
    INVITE_RECOMMENDED = "INVITE_RECOMMENDED"
    CONSIDER = "CONSIDER"
    LOW_SCORE = "LOW_SCORE"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"


class ReasonCode(StrEnum):
    LLM_NOT_CONFIGURED = "llm_not_configured"
    CV_UNAVAILABLE = "cv_unavailable"
    CV_UNREADABLE = "cv_unreadable"
    CV_TOO_LONG = "cv_too_long"
    CRITERIA_UNAVAILABLE = "criteria_unavailable"
    CRITERIA_INVALID = "criteria_invalid"
    MANDATORY_THRESHOLD_MISSING = "mandatory_threshold_missing"
    INVALID_AI_OUTPUT = "invalid_ai_output"
    UNVERIFIED_EVIDENCE = "unverified_evidence"
    PROVIDER_REJECTED = "provider_rejected"
    PROVIDER_UNAVAILABLE = "provider_unavailable"
    ATTEMPTS_EXHAUSTED = "attempts_exhausted"
    THRESHOLD_MET = "threshold_met"
    MANDATORY_NOT_MET = "mandatory_not_met"
    BELOW_THRESHOLD = "below_threshold"
    LOW_SCORE = "low_score"


class CriterionResult(CriterionSnapshot):
    score: Amount
    contribution: Amount
    explanation: Text
    evidence_quote: Text | None
    meets_mandatory: bool | None


class AiResult(Contract):
    schema_version: Literal[1] = 1
    prompt_version: Literal["cv-scorer-v1"] = "cv-scorer-v1"
    model: str
    scored_at: datetime
    criteria_set_id: PositiveId | None
    criteria_version_no: int | None
    job_threshold: Amount | None
    recommendation: Recommendation
    reason_codes: list[ReasonCode]
    criteria: list[CriterionResult]


class ScreeningValidationError(ValueError):
    def __init__(self, reason: ReasonCode) -> None:
        self.reason = reason
        super().__init__(reason.value)


@dataclass(frozen=True)
class ScreeningClaim:
    application_id: int
    token: UUID
    attempt: int
    expires_at: datetime
    exhausted: bool = False
