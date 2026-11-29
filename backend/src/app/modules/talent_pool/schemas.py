from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

from app.modules.applications.models import ApplicationStatus
from app.modules.candidates.consent_models import ConsentSource


class TalentPoolFilters(BaseModel):
    page: int = Field(default=1, ge=1, le=1_000_000)
    page_size: int = Field(default=20, ge=1, le=100)
    q: str | None = Field(default=None, max_length=200)
    status: Literal["active", "expiring_soon", "expired", "all"] = "active"
    sort: Literal["consented_at", "expires_at", "full_name"] = "consented_at"
    order: Literal["asc", "desc"] = "desc"


class TalentPoolItemOut(BaseModel):
    consent_id: int
    candidate_id: int
    full_name: str
    email: str
    phone: str
    application_id: int | None
    job_id: int | None
    job_title: str | None
    application_status: ApplicationStatus | None
    ai_total_score: Decimal | None
    source: ConsentSource
    policy_ver: str
    consented_at: datetime
    expires_at: datetime
    is_expired: bool
    cv_original_name: str | None
    cv_mime_type: str | None


class TalentPoolCountsOut(BaseModel):
    active: int
    expiring_soon: int
    expired: int


class TalentPoolListOut(BaseModel):
    items: list[TalentPoolItemOut]
    total: int
    page: int
    page_size: int
    counts: TalentPoolCountsOut
