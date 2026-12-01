"""Contracts for the AI job draft (brief in, draft out) and the raw provider output."""

from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from app.modules.recruitment.schemas import (
    BENEFITS_MAX,
    DESCRIPTION_MAX,
    REQUIREMENTS_MAX,
    TITLE_MAX,
    WORK_MODE_MAX,
    BigId,
    CriterionIn,
    _In,
)

LEVEL_MAX = 50
KEY_SKILLS_MAX = 500
NOTES_MAX = 1000
MIN_CRITERIA = 3
MAX_CRITERIA = 8


class JobDraftIn(_In):
    """Short HR brief; every value is passed to the model as untrusted data."""

    title: str = Field(min_length=1, max_length=TITLE_MAX)
    level: str = Field(min_length=1, max_length=LEVEL_MAX)
    key_skills: str = Field(min_length=1, max_length=KEY_SKILLS_MAX)
    department_id: BigId
    work_mode: str = Field(min_length=1, max_length=WORK_MODE_MAX)
    notes: str | None = Field(default=None, max_length=NOTES_MAX)


class JobDraftOut(BaseModel):
    """A draft that ``POST /jobs`` accepts as-is; nothing is stored by the draft step."""

    description: str = Field(min_length=1, max_length=DESCRIPTION_MAX)
    requirements: str = Field(min_length=1, max_length=REQUIREMENTS_MAX)
    benefits: str = Field(min_length=1, max_length=BENEFITS_MAX)
    criteria: list[CriterionIn] = Field(min_length=MIN_CRITERIA, max_length=MAX_CRITERIA)
    model: str


class LlmCriterion(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1)
    description: str = Field(min_length=1)
    is_mandatory: bool = False
    weight: Annotated[Decimal, Field(gt=0, le=100)]
    min_score: Annotated[Decimal, Field(ge=0, le=100)] | None = None


class LlmJobDraft(BaseModel):
    """What the provider must return; lengths and weights are corrected afterwards."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    description: str = Field(min_length=1)
    requirements: str = Field(min_length=1)
    benefits: str = Field(min_length=1)
    criteria: list[LlmCriterion] = Field(min_length=1, max_length=20)
