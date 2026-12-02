"""Contracts for the candidate comparison agent (nothing is persisted)."""

from datetime import datetime
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, field_validator

MIN_CANDIDATES = 2
MAX_CANDIDATES = 5
LABELS = ("A", "B", "C", "D", "E")
POINT_MAX = 300
POINTS_MAX = 4
ASSESSMENT_MAX = 500
REASON_MAX = 500
SUMMARY_MAX = 1000

ApplicationId = Annotated[int, Field(ge=1, le=9_223_372_036_854_775_807)]


class CompareIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    application_ids: list[ApplicationId] = Field(
        min_length=MIN_CANDIDATES, max_length=MAX_CANDIDATES
    )

    @field_validator("application_ids")
    @classmethod
    def distinct(cls, value: list[int]) -> list[int]:
        if len(set(value)) != len(value):
            raise ValueError("Mỗi hồ sơ chỉ được chọn một lần")
        return value


class _Llm(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class LlmCandidate(_Llm):
    label: str
    strengths: list[str] = Field(min_length=1, max_length=20)
    weaknesses: list[str] = Field(min_length=1, max_length=20)
    mandatory_assessment: str = Field(min_length=1)


class LlmRank(_Llm):
    label: str
    rank: int
    reason: str = Field(min_length=1)


class LlmComparison(_Llm):
    """What the provider must return; candidates are named only by their label."""

    summary: str = Field(min_length=1)
    candidates: list[LlmCandidate] = Field(min_length=1, max_length=10)
    ranking: list[LlmRank] = Field(min_length=1, max_length=10)


class MandatoryOut(BaseModel):
    name: str
    score: Decimal
    min_score: Decimal | None
    met: bool | None


class ComparedCandidateOut(BaseModel):
    application_id: int
    full_name: str
    label: str
    rank: int
    rank_reason: str
    ai_total_score: Decimal | None
    recommendation: str | None
    mandatory: list[MandatoryOut]
    strengths: list[str]
    weaknesses: list[str]
    mandatory_assessment: str


class CompareOut(BaseModel):
    job_id: int
    job_title: str
    model: str
    generated_at: datetime
    summary: str
    candidates: list[ComparedCandidateOut]
