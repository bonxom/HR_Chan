"""UC2.03 request and response schemas."""

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

BigId = Field(ge=1, le=9_223_372_036_854_775_807)


class RecommendationIn(BaseModel):
    """The submission capability; sent in the body, never in the URL."""

    model_config = ConfigDict(extra="forbid")
    submission_id: int = BigId
    submission_token: str = Field(min_length=1, max_length=200)


class RecommendedJobOut(BaseModel):
    job_id: int
    title: str
    department: str
    location: str | None
    deadline: date | None
    score: int
    reasons: list[str]


class RecommendationOut(BaseModel):
    # ok: có tin đạt ngưỡng; no_match: không có; unavailable: không đọc được CV.
    status: Literal["ok", "no_match", "unavailable"]
    threshold: int
    items: list[RecommendedJobOut]
