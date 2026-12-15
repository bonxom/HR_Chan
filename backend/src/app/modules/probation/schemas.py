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
