from datetime import date, datetime
from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.modules.interviews.models import InterviewStatus

Rating = Annotated[int, Field(strict=True, ge=1, le=5)]


class InterviewView(StrEnum):
    UPCOMING = "upcoming"  # chưa có kết quả, chưa hủy, chưa kết thúc
    TO_GRADE = "to_grade"  # đúng điều kiện nhập kết quả (can_enter_result)
    GRADED = "graded"  # đã có kết quả, kể cả vắng mặt
    OVERDUE = "overdue"  # quá hạn xử lý yêu cầu đổi lịch hoặc nhập kết quả
    RESCHEDULE = "reschedule"  # ứng viên xin đổi lịch, HR chưa xử lý


class InterviewFilters(BaseModel):
    page: int = Field(default=1, ge=1, le=1_000_000)
    page_size: int = Field(default=20, ge=1, le=100)
    # Ngày theo giờ công ty (Asia/Ho_Chi_Minh), tính cả hai đầu.
    date_from: date | None = None
    date_to: date | None = None
    status: InterviewStatus | None = None
    view: InterviewView | None = None

    @model_validator(mode="after")
    def valid_range(self):
        if self.date_from and self.date_to and self.date_from > self.date_to:
            raise ValueError("Khoảng ngày không hợp lệ")
        return self


class Outcome(StrEnum):
    PASS = "PASS"
    FAIL = "FAIL"
    NO_SHOW = "NO_SHOW"


class ResultIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    outcome: Outcome
    comment: str | None = Field(default=None, max_length=2000)
    # Khóa là id tiêu chí (JSON luôn là chuỗi); điểm nguyên 1–5.
    evaluation: dict[str, Rating] | None = None

    @model_validator(mode="after")
    def evaluation_matches_outcome(self):
        if self.outcome == Outcome.NO_SHOW and self.evaluation is not None:
            raise ValueError("Ứng viên vắng mặt thì không chấm tiêu chí")
        if self.outcome != Outcome.NO_SHOW and not self.evaluation:
            raise ValueError("Cần chấm đủ các tiêu chí")
        return self


class CancelIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    # Lý do chỉ lưu nội bộ (ghi chú hồ sơ, nhật ký); không gửi cho ứng viên.
    reason: str = Field(min_length=1, max_length=500)
    version: int = Field(ge=1)


class RescheduleIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    start_at: datetime
    version: int = Field(ge=1)
    # Lời nhắn HR gửi kèm email đổi lịch (nháp do AI gợi ý, HR đã sửa).
    message: str | None = Field(default=None, max_length=500)
