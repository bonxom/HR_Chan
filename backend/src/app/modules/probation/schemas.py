from datetime import date, datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


class OfferIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    start_date: date
    # Giới hạn nghiệp vụ (1–180 ngày, 1–200 ký tự) kiểm tra ở service để báo lỗi tiếng Việt.
    duration_days: int = Field(ge=-32768, le=32767)
    location: str = Field(max_length=1000)
    manager_id: UUID
    version: int = Field(ge=1, le=2_147_483_647)


class TaskIn(BaseModel):
    """Giới hạn nghiệp vụ (tiêu đề 1–200, mô tả ≤ 5.000, hạn nộp) kiểm tra ở service."""

    model_config = ConfigDict(extra="forbid")
    title: str = Field(max_length=1000)
    description: str | None = Field(default=None, max_length=20_000)
    due_at: datetime


class TaskUpdateIn(TaskIn):
    version: int = Field(ge=1, le=2_147_483_647)


class TaskDeleteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(max_length=2000)
    version: int = Field(ge=1, le=2_147_483_647)


class ReviewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    result: Literal["PASS", "FAIL"]
    comment: str | None = Field(default=None, max_length=10_000)
    revision: int = Field(ge=1, le=32767)


class ConclusionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    result: Literal["PASSED", "FAILED"]
    note: str = Field(max_length=10_000)
    version: int = Field(ge=1, le=2_147_483_647)


class ProvisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    company_email: EmailStr
    version: int = Field(ge=1, le=2_147_483_647)


class TraineeRolesIn(BaseModel):
    """BR44: business roles replacing PROBATION; at least one, no repeats."""

    model_config = ConfigDict(extra="forbid")
    roles: list[Literal["HR", "INTERVIEWER", "DEPT_MANAGER"]] = Field(min_length=1, max_length=3)

    @field_validator("roles")
    @classmethod
    def _distinct(cls, roles):
        if len(set(roles)) != len(roles):
            raise ValueError("Vai trò không được lặp lại")
        return roles


# ---- probation plan agent ---------------------------------------------------------------

PLAN_PHASES = ("week_1_2", "month_1", "month_2")
PLAN_TASKS_PER_PHASE = 5
PLAN_CRITERIA_MAX = 5
PLAN_TITLE_MAX = 200
PLAN_DESCRIPTION_MAX = 1500
PLAN_CRITERION_MAX = 300
PLAN_FOCUS_MAX = 150
PLAN_BATCH_MAX = 20


class _LlmStrict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class LlmPlanTask(_LlmStrict):
    title: str = Field(min_length=1)
    description: str = Field(min_length=1)
    acceptance_criteria: list[str] = Field(min_length=1, max_length=20)
    focus_area: str | None = None


class LlmPlan(_LlmStrict):
    """What the provider must return; counts and lengths are corrected afterwards."""

    week_1_2: list[LlmPlanTask] = Field(default_factory=list, max_length=20)
    month_1: list[LlmPlanTask] = Field(default_factory=list, max_length=20)
    month_2: list[LlmPlanTask] = Field(default_factory=list, max_length=20)


class PlanTaskOut(BaseModel):
    title: str
    description: str
    acceptance_criteria: list[str]
    focus_area: str | None
    due_at: datetime


class PlanPhaseOut(BaseModel):
    key: Literal["week_1_2", "month_1", "month_2"]
    label: str
    starts_on: date
    ends_on: date
    tasks: list[PlanTaskOut]


class FocusAreaOut(BaseModel):
    name: str
    source: Literal["screening", "interview"]
    detail: str | None


class PlanDraftOut(BaseModel):
    probation_id: int
    phases: list[PlanPhaseOut]
    focus_areas: list[FocusAreaOut]
    focus_available: bool
    model: str | None
    generated_at: datetime


class BatchTaskIn(BaseModel):
    """Giới hạn nghiệp vụ (tiêu đề, hạn nộp, độ dài mô tả sau khi ghép) kiểm tra ở service."""

    model_config = ConfigDict(extra="forbid")
    title: str = Field(max_length=1000)
    description: str | None = Field(default=None, max_length=20_000)
    acceptance_criteria: list[str] = Field(default_factory=list, max_length=PLAN_CRITERIA_MAX)
    due_at: datetime

    @field_validator("acceptance_criteria")
    @classmethod
    def _criteria(cls, values):
        cleaned = [value.strip() for value in values if value.strip()]
        if any(len(value) > PLAN_CRITERION_MAX for value in cleaned):
            raise ValueError("Mỗi tiêu chí nghiệm thu tối đa 300 ký tự")
        return cleaned


class BatchTasksIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tasks: list[BatchTaskIn] = Field(min_length=1, max_length=PLAN_BATCH_MAX)
