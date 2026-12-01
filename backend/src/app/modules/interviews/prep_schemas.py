"""Contracts for the interview question agent: stored question set, notes and LLM output."""

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

QUESTION_MAX = 500
LOOK_FOR_MAX = 500
CRITERION_MAX = 150
NOTES_MAX = 5000
GROUP_MAX = 5
GROUPS = ("project_experience", "skill_gaps", "scenarios")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class PrepQuestion(_Strict):
    question: str = Field(min_length=1, max_length=QUESTION_MAX)
    look_for: str = Field(min_length=1, max_length=LOOK_FOR_MAX)
    related_criterion: str | None = Field(default=None, max_length=CRITERION_MAX)


Group = Annotated[list[PrepQuestion], Field(min_length=1, max_length=GROUP_MAX)]


class PrepQuestions(_Strict):
    """Stored question set: project verification, skill gaps and practical scenarios."""

    project_experience: Group
    skill_gaps: Group
    scenarios: Group


class LlmPrepQuestion(_Strict):
    question: str = Field(min_length=1)
    look_for: str = Field(min_length=1)
    related_criterion: str | None = None


LlmGroup = Annotated[list[LlmPrepQuestion], Field(min_length=1, max_length=20)]


class LlmPrepQuestions(_Strict):
    """What the provider must return; counts and lengths are corrected afterwards."""

    project_experience: LlmGroup
    skill_gaps: LlmGroup
    scenarios: LlmGroup


class NotesIn(_Strict):
    notes: str | None = Field(default=None, max_length=NOTES_MAX)
    # 0 nghĩa là chưa có bản ghi chuẩn bị nào cho buổi này.
    version: int = Field(ge=0, le=2_147_483_647)


class PrepOut(BaseModel):
    interview_id: int
    questions: PrepQuestions | None
    notes: str | None
    model: str | None
    generated_at: datetime | None
    version: int
    can_edit: bool
