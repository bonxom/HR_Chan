from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from app.modules.applications.models import ApplicationStatus
from app.modules.candidates.consent_models import ConsentSource


class TalentPoolFilters(BaseModel):
    page: int = Field(default=1, ge=1, le=1_000_000)
    page_size: int = Field(default=20, ge=1, le=100)
    q: str | None = Field(default=None, max_length=200)
    status: Literal["active", "expiring_soon", "expired", "all"] = "active"
    sort: Literal["consented_at", "expires_at", "full_name"] = "consented_at"
    order: Literal["asc", "desc"] = "desc"


class TalentPoolItemOut(BaseModel):
    consent_id: int
    candidate_id: int
    full_name: str
    email: str
    phone: str
    application_id: int | None
    job_id: int | None
    job_title: str | None
    application_status: ApplicationStatus | None
    ai_total_score: Decimal | None
    source: ConsentSource
    policy_ver: str
    consented_at: datetime
    expires_at: datetime
    is_expired: bool
    cv_original_name: str | None
    cv_mime_type: str | None


class TalentPoolCountsOut(BaseModel):
    active: int
    expiring_soon: int
    expired: int


class TalentPoolListOut(BaseModel):
    items: list[TalentPoolItemOut]
    total: int
    page: int
    page_size: int
    counts: TalentPoolCountsOut


# ---- Semantic search (Agent tìm kiếm ngữ nghĩa trong Talent Pool) -------------------

FitLevel = Literal["HIGH", "MEDIUM", "LOW"]
_LlmText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]


class TalentSearchIn(BaseModel):
    """Exactly one input: a natural-language request or an OPEN posting."""

    model_config = ConfigDict(extra="forbid")
    query: str | None = Field(default=None, max_length=1000)
    job_id: int | None = Field(default=None, ge=1, le=9_223_372_036_854_775_807)

    @field_validator("query")
    @classmethod
    def _squash(cls, value: str | None) -> str | None:
        value = " ".join((value or "").split())
        return value or None

    @model_validator(mode="after")
    def _exactly_one(self) -> "TalentSearchIn":
        if (self.query is None) == (self.job_id is None):
            raise ValueError("Nhập yêu cầu tìm kiếm hoặc chọn một tin tuyển dụng (chỉ một)")
        return self


class TalentCriteriaOut(BaseModel):
    """How the agent understood the request, shown back to HR."""

    roles: list[str]
    skills: list[str]
    experience_years: Decimal | None


class TalentMatchOut(BaseModel):
    candidate_id: int
    full_name: str
    email: str
    phone: str
    last_job_title: str | None
    last_applied_at: datetime | None
    expires_at: datetime
    cv_original_name: str | None
    cv_mime_type: str | None
    fit_level: FitLevel
    matched_skills: list[str] = Field(default_factory=list)
    reasons: list[str] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)


class TalentSearchOut(BaseModel):
    """``indexed`` is false while no consented CV has an embedding yet."""

    indexed: bool
    criteria: TalentCriteriaOut
    items: list[TalentMatchOut]


def _clean_list(values: list[str], limit: int) -> list[str]:
    seen, result = set(), []
    for value in values:
        key = value.casefold()
        if value and key not in seen:
            seen.add(key)
            result.append(value)
    return result[:limit]


class LlmTalentQuery(BaseModel):
    """Agent Rewrite output: HR's request (or a posting) as normalized search criteria."""

    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)
    skills: list[_LlmText] = Field(default_factory=list, max_length=60)
    roles: list[_LlmText] = Field(default_factory=list, max_length=20)
    experience_years: Decimal | None = Field(default=None, ge=0, le=60)
    search_text: str = Field(min_length=1, max_length=2000)

    @field_validator("skills", "roles")
    @classmethod
    def _dedupe(cls, value: list[str]) -> list[str]:
        return _clean_list(value, 30)


class LlmTalentExplanation(BaseModel):
    model_config = ConfigDict(extra="ignore")
    ref: str
    matched_skills: list[str] = Field(default_factory=list, max_length=30)
    reasons: list[str] = Field(default_factory=list, max_length=20)
    gaps: list[str] = Field(default_factory=list, max_length=20)


class LlmTalentExplanations(BaseModel):
    model_config = ConfigDict(extra="ignore")
    matches: list[LlmTalentExplanation] = Field(max_length=30)
