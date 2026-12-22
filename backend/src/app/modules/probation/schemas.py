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
    # Bỏ trống: hôm nay khi tạo, giữ nguyên khi sửa.
    starts_on: date | None = None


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

PLAN_TASKS_MAX = 30
PLAN_CRITERIA_MAX = 5
PLAN_TITLE_MAX = 200
PLAN_DESCRIPTION_MAX = 1500
PLAN_CRITERION_MAX = 300
PLAN_REFERENCES_MAX = 3
PLAN_PLAN_CHARS = 30_000
PLAN_REFERENCE_CHARS = 30_000


class _LlmStrict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class LlmPlanTask(_LlmStrict):
    title: str = Field(min_length=1)
    description: str = ""
    acceptance_criteria: list[str] = Field(min_length=1, max_length=20)
    start_date: date
    due_date: date
    reference_indexes: list[int] = Field(default_factory=list, max_length=20)


class LlmPlan(_LlmStrict):
    """What the provider must return; counts, lengths and days are corrected afterwards."""

    tasks: list[LlmPlanTask] = Field(min_length=1, max_length=80)


class PlanTaskOut(BaseModel):
    title: str
    description: str
    acceptance_criteria: list[str]
    starts_on: date
    due_at: datetime
    reference_indexes: list[int]


class PlanFileOut(BaseModel):
    name: str
    kind: Literal["plan", "reference"]
    characters: int
    truncated: bool


class PlanDraftOut(BaseModel):
    probation_id: int
    first_day: date
    deadline: date
    tasks: list[PlanTaskOut]
    files: list[PlanFileOut]
    truncated: bool
    model: str | None
    generated_at: datetime


class BatchTaskIn(BaseModel):
    """Giới hạn nghiệp vụ (tiêu đề, ngày, độ dài mô tả sau khi ghép) kiểm tra ở service."""

    model_config = ConfigDict(extra="forbid")
    title: str = Field(max_length=1000)
    description: str | None = Field(default=None, max_length=20_000)
    acceptance_criteria: list[str] = Field(default_factory=list, max_length=PLAN_CRITERIA_MAX)
    starts_on: date
    due_at: datetime
    reference_indexes: list[int] = Field(default_factory=list, max_length=PLAN_REFERENCES_MAX)

    @field_validator("acceptance_criteria")
    @classmethod
    def _criteria(cls, values):
        cleaned = [value.strip() for value in values if value.strip()]
        if any(len(value) > PLAN_CRITERION_MAX for value in cleaned):
            raise ValueError("Mỗi tiêu chí nghiệm thu tối đa 300 ký tự")
        return cleaned

    @field_validator("reference_indexes")
    @classmethod
    def _references(cls, values):
        if len(set(values)) != len(values):
            raise ValueError("Tài liệu tham khảo không được lặp lại")
        return values


class BatchTasksIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tasks: list[BatchTaskIn] = Field(min_length=1, max_length=PLAN_TASKS_MAX)
