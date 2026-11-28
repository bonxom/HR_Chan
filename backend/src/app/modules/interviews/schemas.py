from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from app.modules.interviews.models import InterviewStatus


class InterviewFilters(BaseModel):
    """Query for the HR interview schedule; every filter is optional."""

    status: list[InterviewStatus] = Field(default_factory=list, max_length=len(InterviewStatus))
    start_from: datetime | None = None
    start_to: datetime | None = None
    order: str = Field(default="asc", pattern="^(asc|desc)$")
    page: int = Field(default=1, ge=1, le=1_000_000)
    page_size: int = Field(default=20, ge=1, le=100)

    @model_validator(mode="after")
    def valid_range(self):
        for value in (self.start_from, self.start_to):
            if value is not None and value.utcoffset() is None:
                raise ValueError("Thời gian phải có múi giờ")
        if self.start_from and self.start_to and self.start_from > self.start_to:
            raise ValueError("Khoảng thời gian không hợp lệ")
        return self


class InterviewItemOut(BaseModel):
    id: int
    application_id: int
    job_id: int
    job_title: str
    candidate_name: str
    candidate_email: str
    interviewer_id: UUID
    interviewer_name: str
    start_at: datetime
    end_at: datetime
    status: InterviewStatus
    meet_link: str | None
    reschedule_note: str | None
    decline_reason: str | None
    needs_manual_calendar_fix: bool
    auto_scheduled: bool


class InterviewPageOut(BaseModel):
    items: list[InterviewItemOut]
    total: int
    page: int
    page_size: int
