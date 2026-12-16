"""Admin configuration contracts (UC5.12, UC5.13, UC5.15, UC5.16)."""

from datetime import date, datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StrictInt

Number = StrictInt | Annotated[float, Field(strict=True, allow_inf_nan=False)]


class WorkingHours(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    end: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")


class SettingOut(BaseModel):
    key: str
    value: Number | WorkingHours
    default: Number | WorkingHours
    min: Number | None
    max: Number | None
    decimals: int
    unit: str | None
    updated_at: datetime
    updated_by: str | None


class SettingsOut(BaseModel):
    items: list[SettingOut]


class SettingChangeIn(BaseModel):
    key: str = Field(min_length=1, max_length=80)
    value: Number | WorkingHours
    expected_updated_at: datetime


class SettingsUpdateIn(BaseModel):
    changes: list[SettingChangeIn] = Field(min_length=1, max_length=20)


class HolidayIn(BaseModel):
    date: date
    name: str = Field(max_length=500)


class HolidayOut(BaseModel):
    date: date
    name: str


class HolidayListOut(BaseModel):
    items: list[HolidayOut]


class AffectedInterviewsOut(BaseModel):
    """Count and start times only: Admin must not see candidates or postings (BR29)."""

    count: int
    start_times: list[datetime]


class HolidayCreatedOut(HolidayOut):
    affected_interviews: AffectedInterviewsOut


class ApplicationPolicyOut(BaseModel):
    retention_months: int
