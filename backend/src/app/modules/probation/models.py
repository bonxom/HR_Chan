import uuid
from datetime import date, datetime
from enum import StrEnum

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Identity,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.modules.interviews.models import PassFail


class ProbationStatus(StrEnum):
    ONGOING = "ONGOING"
    PASSED = "PASSED"
    FAILED = "FAILED"


class Probation(Base):
    __tablename__ = "probations"
    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    application_id: Mapped[int] = mapped_column(ForeignKey("applications.id"))
    trainee_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("accounts.id"))
    manager_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("accounts.id"))
    department_id: Mapped[int] = mapped_column(ForeignKey("departments.id"))
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    status: Mapped[ProbationStatus] = mapped_column(
        Enum(ProbationStatus, name="probation_status"), server_default="ONGOING"
    )
    concluded_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("accounts.id")
    )
    concluded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    conclusion_note: Mapped[str | None] = mapped_column(Text)
    __table_args__ = (
        UniqueConstraint("application_id", name="probations_application_id_key"),
        CheckConstraint("end_date >= start_date", name="probations_dates"),
        CheckConstraint("trainee_id <> manager_id", name="probations_trainee_not_manager"),
        CheckConstraint(
            "(status = 'ONGOING') = (concluded_at IS NULL)", name="probations_concluded_pair"
        ),
        CheckConstraint(
            "status = 'ONGOING' OR concluded_by IS NOT NULL", name="probations_concluded_by"
        ),
        CheckConstraint(
            "conclusion_note IS NULL OR char_length(conclusion_note) <= 2000",
            name="probations_conclusion_note_check",
        ),
    )


class ProbationTask(Base):
    """Task thử việc (migration 0017); xóa mềm kèm lý do, ``version`` chống ghi đè."""

    __tablename__ = "probation_tasks"
    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    probation_id: Mapped[int] = mapped_column(ForeignKey("probations.id"))
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    attachments: Mapped[list[dict]] = mapped_column(JSONB, server_default=text("'[]'"))
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Ngày bắt đầu làm (giờ công ty), dùng cho lịch của nhân viên; quy tắc ≤ hạn ở service.
    starts_on: Mapped[date] = mapped_column(
        Date, server_default=text("(((now()) AT TIME ZONE 'UTC') + interval '7 hours')::date")
    )
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("accounts.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delete_reason: Mapped[str | None] = mapped_column(String(500))
    version: Mapped[int] = mapped_column(Integer, server_default="1")
    # Sự kiện cả ngày trên Google Calendar của nhân viên (migration 0022); worker đồng bộ
    # khi ``calendar_synced_version`` khác ``version``.
    calendar_event_id: Mapped[str | None] = mapped_column(Text)
    calendar_synced_version: Mapped[int | None] = mapped_column(Integer)
    __table_args__ = (
        CheckConstraint(
            "description IS NULL OR char_length(description) <= 5000",
            name="probation_tasks_description_check",
        ),
        CheckConstraint(
            "jsonb_typeof(attachments) = 'array' AND jsonb_array_length(attachments) <= 5",
            name="probation_tasks_attachments_check",
        ),
        CheckConstraint("version >= 1", name="probation_tasks_version_check"),
        CheckConstraint(
            "(deleted_at IS NULL) = (delete_reason IS NULL)", name="probation_tasks_delete_pair"
        ),
    )


class TaskSubmission(Base):
    """Bài nộp của task (migration 0017); trigger khóa bài đã đánh giá, sửa phải tăng revision."""

    __tablename__ = "task_submissions"
    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("probation_tasks.id"), unique=True)
    content_link: Mapped[str | None] = mapped_column(String(500))
    storage_key: Mapped[str | None] = mapped_column(String(100), unique=True)
    file_name: Mapped[str | None] = mapped_column(String(255))
    size_bytes: Mapped[int | None] = mapped_column(Integer)
    mime_type: Mapped[str | None] = mapped_column(String(100))
    submitted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    result: Mapped[PassFail | None] = mapped_column(Enum(PassFail, name="pass_fail"))
    review_comment: Mapped[str | None] = mapped_column(Text)
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("accounts.id")
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    note: Mapped[str | None] = mapped_column(String(1000))
    revision: Mapped[int] = mapped_column(SmallInteger, server_default="1")
    __table_args__ = (
        CheckConstraint(
            "content_link IS NOT NULL OR storage_key IS NOT NULL",
            name="task_submissions_has_content",
        ),
        CheckConstraint(
            "(storage_key IS NULL) = (file_name IS NULL)"
            " AND (storage_key IS NULL) = (size_bytes IS NULL)"
            " AND (storage_key IS NULL) = (mime_type IS NULL)",
            name="task_submissions_file_meta",
        ),
        CheckConstraint(
            "size_bytes IS NULL OR size_bytes BETWEEN 1 AND 10485760",
            name="task_submissions_size_bytes_check",
        ),
        CheckConstraint(
            "review_comment IS NULL OR char_length(review_comment) <= 2000",
            name="task_submissions_review_comment_check",
        ),
        CheckConstraint(
            "(result IS NULL) = (reviewed_at IS NULL) AND (result IS NULL) = (reviewed_by IS NULL)",
            name="task_submissions_review_triple",
        ),
        CheckConstraint("revision >= 1", name="task_submissions_revision_check"),
    )
