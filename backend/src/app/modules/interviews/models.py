import uuid
from datetime import date, datetime
from enum import StrEnum

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Identity,
    Index,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID, ExcludeConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class InterviewStatus(StrEnum):
    SCHEDULED = "SCHEDULED"
    CONFIRMED = "CONFIRMED"
    RESCHEDULE_REQUESTED = "RESCHEDULE_REQUESTED"
    CANCELLED = "CANCELLED"
    COMPLETED = "COMPLETED"


ACTIVE = "status IN ('SCHEDULED','CONFIRMED','RESCHEDULE_REQUESTED')"


class Interview(Base):
    __tablename__ = "interviews"
    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    application_id: Mapped[int] = mapped_column(ForeignKey("applications.id"))
    interviewer_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("accounts.id"))
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[InterviewStatus] = mapped_column(
        Enum(InterviewStatus, name="interview_status"), server_default="SCHEDULED"
    )
    google_event_id: Mapped[str | None] = mapped_column(String(200))
    calendar_provider: Mapped[str] = mapped_column(String(20), server_default="fake")
    calendar_id: Mapped[str] = mapped_column(String(300), server_default="local")
    meet_link: Mapped[str | None] = mapped_column(String(300))
    auto_scheduled: Mapped[bool] = mapped_column(Boolean)
    reschedule_note: Mapped[str | None] = mapped_column(String(500))
    needs_manual_calendar_fix: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    decline_reason: Mapped[str | None] = mapped_column(String(500))
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("accounts.id")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (
        CheckConstraint("end_at > start_at", name="interviews_time_order"),
        CheckConstraint(
            "auto_scheduled OR created_by IS NOT NULL", name="interviews_creator_required"
        ),
        CheckConstraint(
            "status <> 'RESCHEDULE_REQUESTED' OR length(trim(coalesce(reschedule_note,''))) > 0",
            name="interviews_reschedule_note_required",
        ),
        CheckConstraint(
            "decline_reason IS NULL OR status = 'CANCELLED'",
            name="interviews_decline_only_cancelled",
        ),
        ExcludeConstraint(
            ("interviewer_id", "="),
            (func.tstzrange(start_at, end_at), "&&"),
            where=text(ACTIVE),
            using="gist",
            name="interviews_no_overlap",
        ),
        Index(
            "interviews_one_active", "application_id", unique=True, postgresql_where=text(ACTIVE)
        ),
    )


class OrphanedCalendarEvent(Base):
    """Google Calendar event whose cancellation failed, retried by the sweep (migration 0021)."""

    __tablename__ = "orphaned_calendar_events"
    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    google_event_id: Mapped[str] = mapped_column(Text, unique=True)
    attempts: Mapped[int] = mapped_column(server_default=text("0"))
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    next_retry_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        Index(
            "ix_orphaned_calendar_events_pending",
            "next_retry_at",
            "id",
            postgresql_where=text("resolved_at IS NULL"),
        ),
    )


class CalendarOperation(Base):
    """Durable creation intent and deletion work, retained even if an application is purged."""

    __tablename__ = "calendar_operations"
    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    event_id: Mapped[str] = mapped_column(String(200))
    provider: Mapped[str] = mapped_column(String(20))
    calendar_id: Mapped[str] = mapped_column(String(300))
    application_id: Mapped[int] = mapped_column(BigInteger)
    state: Mapped[str] = mapped_column(String(20), server_default="CREATING")
    attempts: Mapped[int] = mapped_column(server_default=text("0"))
    next_attempt_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (
        UniqueConstraint("provider", "calendar_id", "event_id", name="calendar_operation_event"),
        CheckConstraint(
            "state IN ('CREATING','LINKED','CLEANUP','CLEANED')", name="calendar_operation_state"
        ),
        Index("calendar_operations_due", "state", "next_attempt_at"),
    )


class PassFail(StrEnum):
    PASS = "PASS"
    FAIL = "FAIL"


class InterviewResult(Base):
    """Kết quả buổi phỏng vấn (migration 0009); một buổi một kết quả, không sửa sau khi lưu."""

    __tablename__ = "interview_results"
    interview_id: Mapped[int] = mapped_column(ForeignKey("interviews.id"), primary_key=True)
    result: Mapped[PassFail | None] = mapped_column(Enum(PassFail, name="pass_fail"))
    no_show: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    evaluation: Mapped[dict | None] = mapped_column(JSONB)
    comment: Mapped[str | None] = mapped_column(Text)
    entered_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("accounts.id"))
    entered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (
        CheckConstraint("no_show = (result IS NULL)", name="interview_results_noshow_xor"),
        CheckConstraint(
            "comment IS NULL OR char_length(comment) <= 2000",
            name="interview_results_comment_check",
        ),
    )


class InterviewPrep(Base):
    """Bộ câu hỏi AI gợi ý và ghi chú của người phỏng vấn (migration 0010), một buổi một bản."""

    __tablename__ = "interview_preps"
    interview_id: Mapped[int] = mapped_column(
        ForeignKey("interviews.id", ondelete="CASCADE"), primary_key=True
    )
    questions: Mapped[dict | None] = mapped_column(JSONB)
    notes: Mapped[str | None] = mapped_column(Text)
    model: Mapped[str | None] = mapped_column(String(100))
    generated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    generated_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("accounts.id")
    )
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    version: Mapped[int] = mapped_column(server_default=text("1"))


class ProbationOffer(Base):
    __tablename__ = "probation_offers"
    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    application_id: Mapped[int] = mapped_column(ForeignKey("applications.id"))
    start_date: Mapped[date] = mapped_column(Date)
    duration_days: Mapped[int] = mapped_column(SmallInteger)
    location: Mapped[str] = mapped_column(String(200))
    manager_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("accounts.id"))
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("accounts.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    decline_reason: Mapped[str | None] = mapped_column(String(500))
    __table_args__ = (
        UniqueConstraint("application_id", name="probation_offers_application_id_key"),
        CheckConstraint(
            "duration_days BETWEEN 1 AND 180", name="probation_offers_duration_days_check"
        ),
    )
