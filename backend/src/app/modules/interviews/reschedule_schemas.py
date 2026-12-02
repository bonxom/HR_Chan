"""Contracts for the reschedule assistant (suggestions are computed on demand, not stored)."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

MESSAGE_MAX = 500
SUMMARY_MAX = 300
WINDOWS_MAX = 20


class LlmWindow(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    date: str = Field(description="YYYY-MM-DD")
    start: str | None = Field(default=None, description="HH:MM; null means the whole day")
    end: str | None = Field(default=None, description="HH:MM; null means the whole day")
    kind: Literal["available", "unavailable"]


class LlmRescheduleParse(BaseModel):
    """What the provider must return; windows are validated again against the calendar."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    windows: list[LlmWindow] = Field(default_factory=list, max_length=40)
    summary: str = Field(min_length=1)
    message: str = Field(min_length=1)


class WindowOut(BaseModel):
    date: str
    start: str | None
    end: str | None
    kind: Literal["available", "unavailable"]


class SlotOut(BaseModel):
    start_at: datetime
    end_at: datetime
    match: Literal["preferred", "neutral", "fallback"]
    reason: str


class SuggestionOut(BaseModel):
    interview_id: int
    note: str
    summary: str
    message: str
    model: str
    windows: list[WindowOut]
    slots: list[SlotOut]
