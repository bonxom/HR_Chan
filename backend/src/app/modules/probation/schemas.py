from datetime import date
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class OfferIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    start_date: date
    # Giới hạn nghiệp vụ (1–180 ngày, 1–200 ký tự) kiểm tra ở service để báo lỗi tiếng Việt.
    duration_days: int = Field(ge=-32768, le=32767)
    location: str = Field(max_length=1000)
    manager_id: UUID
    version: int = Field(ge=1, le=2_147_483_647)


class ProvisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    company_email: EmailStr
    version: int = Field(ge=1, le=2_147_483_647)
