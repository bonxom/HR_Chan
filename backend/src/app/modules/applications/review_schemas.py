"""Public HR review DTOs; processing and CV storage data stay private."""

from enum import StrEnum

from pydantic import AwareDatetime, BaseModel

from app.modules.applications.models import AiScoreStatus, ApplicationStatus
from app.modules.applications.screening_contracts import (
    AiResult,
    Amount,
    PositiveId,
    ReasonCode,
    Recommendation,
)

INT64_MAX = 9_223_372_036_854_775_807
PAGE_SIZE_MAX = 100
PAGE_MAX = INT64_MAX // PAGE_SIZE_MAX


class StatusGroup(StrEnum):
    ALL = "ALL"
    PENDING_HR_REVIEW = "PENDING_HR_REVIEW"
    INTERVIEWS = "INTERVIEWS"
    PROBATION = "PROBATION"


class ApplicationListItemOut(BaseModel):
    id: PositiveId
    candidate_id: PositiveId
    candidate_name: str
    candidate_email: str
    candidate_phone: str
    job_id: PositiveId
    job_title: str
    department_name: str
    status: ApplicationStatus
    submitted_at: AwareDatetime
    version: int
    ai_status: AiScoreStatus
    ai_total_score: Amount | None
    job_threshold: Amount | None
    recommendation: Recommendation | None
    ai_failure_reason: ReasonCode | None


class ApplicationCountsOut(BaseModel):
    all: int
    pending_hr_review: int
    interviews: int
    probation: int


class ApplicationPageOut(BaseModel):
    items: list[ApplicationListItemOut]
    total: int
    page: int
    page_size: int
    counts: ApplicationCountsOut


class ApplicationDetailOut(ApplicationListItemOut):
    criteria_set_id: PositiveId | None
    criteria_version_no: int | None
    review_due_at: AwareDatetime | None
    ai_result: AiResult | None
