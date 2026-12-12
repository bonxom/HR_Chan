"""Public response and LLM output contracts; no score, similarity or threshold leaks out."""

from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

FitLevel = Literal["HIGH", "MEDIUM", "LOW"]
# ok: semantic suggestions; no_match / fallback: newest open jobs without fit levels.
MatchStatus = Literal["ok", "no_match", "fallback"]


class MatchIn(BaseModel):
    """The submission capability from the CV upload (sent in the body, never in the URL)
    plus optional free-text job needs merged with the CV."""

    model_config = ConfigDict(extra="forbid")
    submission_id: int = Field(ge=1, le=9_223_372_036_854_775_807)
    submission_token: str = Field(min_length=1, max_length=200)
    needs: str | None = Field(default=None, max_length=1000)


class MatchItemOut(BaseModel):
    job_id: int
    title: str
    department_name: str
    work_mode: str | None
    location: str | None
    deadline: date | None
    fit_level: FitLevel | None = None
    reasons: list[str] = Field(default_factory=list)
    missing_requirements: list[str] = Field(default_factory=list)


class MatchOut(BaseModel):
    status: MatchStatus
    items: list[MatchItemOut]


_Text = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]


def _clean_list(values: list[str], limit: int) -> list[str]:
    seen, result = set(), []
    for value in values:
        key = value.casefold()
        if value and key not in seen:
            seen.add(key)
            result.append(value)
    return result[:limit]


class LlmJobQuery(BaseModel):
    """Agent Rewrite output: the candidate's needs as a normalized, PII-free query."""

    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)
    skills: list[_Text] = Field(default_factory=list, max_length=60)
    roles: list[_Text] = Field(default_factory=list, max_length=20)
    experience_years: Decimal | None = Field(default=None, ge=0, le=60)
    seniority: _Text | None = None
    preferred_locations: list[_Text] = Field(default_factory=list, max_length=20)
    preferred_work_modes: list[_Text] = Field(default_factory=list, max_length=10)
    search_text: str = Field(min_length=1, max_length=2000)

    @field_validator("skills", "roles", "preferred_locations", "preferred_work_modes")
    @classmethod
    def _dedupe(cls, value: list[str]) -> list[str]:
        return _clean_list(value, 30)


class LlmMatchExplanation(BaseModel):
    model_config = ConfigDict(extra="ignore")
    ref: str
    reasons: list[str] = Field(default_factory=list, max_length=20)
    missing: list[str] = Field(default_factory=list, max_length=20)


class LlmMatchExplanations(BaseModel):
    model_config = ConfigDict(extra="ignore")
    matches: list[LlmMatchExplanation] = Field(max_length=20)
