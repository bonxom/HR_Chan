import uuid
from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

# Bảng được tham chiếu bằng FK; chỉ import model.
from app.modules.accounts import models as _account_models  # noqa: F401
from app.modules.candidates import models as _candidate_models  # noqa: F401
from app.modules.recruitment import models as _recruitment_models  # noqa: F401


class ApplicationStatus(StrEnum):
    SCORING = "SCORING"
    PENDING_HR_REVIEW = "PENDING_HR_REVIEW"
    INTERVIEW_INVITED = "INTERVIEW_INVITED"
    INTERVIEW_CONFIRMED = "INTERVIEW_CONFIRMED"
    INTERVIEW_DECLINED = "INTERVIEW_DECLINED"
    AWAITING_INTERVIEW_RESULT = "AWAITING_INTERVIEW_RESULT"
    INTERVIEW_PASSED = "INTERVIEW_PASSED"
    INTERVIEW_FAILED = "INTERVIEW_FAILED"
    REJECTED = "REJECTED"
    AWAITING_ACCOUNT = "AWAITING_ACCOUNT"
    ON_PROBATION = "ON_PROBATION"
    PROBATION_DECLINED = "PROBATION_DECLINED"
    PROBATION_PASSED = "PROBATION_PASSED"
    PROBATION_FAILED = "PROBATION_FAILED"


class AiScoreStatus(StrEnum):
    PENDING = "PENDING"
    SCORED = "SCORED"
    NEEDS_REVIEW = "NEEDS_REVIEW"
    FAILED = "FAILED"


EMAIL_ISSUE_MAX = 100


class Application(Base):
    """One candidate applying to one posting after OTP verification (context 02).

    CHECK constraints and the ``applications_history`` trigger (status history written to
    ``audit_events``) live in migration 0005. ``decided_by`` references ``accounts.id``.
    No FK here cascades: a posting, CV or candidate with applications cannot be deleted.
    """

    __tablename__ = "applications"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    candidate_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("candidates.id", name="applications_candidate_id_fkey"),
        nullable=False,
    )
    job_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("job_postings.id", name="applications_job_id_fkey"),
        nullable=False,
    )
    submission_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("cv_submissions.id", name="applications_submission_id_fkey"),
        nullable=False,
    )
    status: Mapped[ApplicationStatus] = mapped_column(
        Enum(ApplicationStatus, name="application_status"), nullable=False
    )
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    criteria_set_id: Mapped[int | None] = mapped_column(BigInteger)
    ai_status: Mapped[AiScoreStatus] = mapped_column(
        Enum(AiScoreStatus, name="ai_score_status"), nullable=False
    )
    ai_total_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    ai_result: Mapped[dict | None] = mapped_column(JSONB)
    ai_attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    ai_next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ai_budget_waiting_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ai_claim_token: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    ai_claim_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ai_failure_reason: Mapped[str | None] = mapped_column(Text)
    hr_note: Mapped[str | None] = mapped_column(Text)
    email_issue: Mapped[str | None] = mapped_column(String(EMAIL_ISSUE_MAX))
    review_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decided_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("accounts.id", name="applications_decided_by_fkey")
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reject_reason_code: Mapped[str | None] = mapped_column(String(40))
    reject_reason_text: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")

    __table_args__ = (
        CheckConstraint(
            "ai_attempt_count BETWEEN 0 AND 3", name="applications_ai_attempt_count_check"
        ),
        CheckConstraint(
            "(ai_claim_token IS NULL) = (ai_claim_expires_at IS NULL)",
            name="applications_ai_claim_pair_check",
        ),
        CheckConstraint(
            "ai_result IS NULL OR jsonb_typeof(ai_result) = 'object'",
            name="applications_ai_result_object_check",
        ),
        # Bộ tiêu chí phải thuộc đúng tin của hồ sơ (FK ghép criteria_set_id + job_id).
        ForeignKeyConstraint(
            ["criteria_set_id", "job_id"],
            ["criteria_sets.id", "criteria_sets.job_id"],
            name="applications_criteria_set_fk",
        ),
        UniqueConstraint("candidate_id", "job_id", name="applications_candidate_id_job_id_key"),
        Index("applications_job_idx", "job_id", "status"),
        Index("applications_status_idx", "status", "submitted_at"),
        Index(
            "applications_screening_due_idx",
            "ai_next_attempt_at",
            "submitted_at",
            "id",
            postgresql_where=text("status = 'SCORING' AND ai_status = 'PENDING'"),
        ),
    )


class ApplicationScore(Base):
    __tablename__ = "application_scores"

    application_id: Mapped[int] = mapped_column(ForeignKey("applications.id"), primary_key=True)
    criterion_id: Mapped[int] = mapped_column(ForeignKey("criteria.id"), primary_key=True)
    score: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    weight_snapshot: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    ai_comment: Mapped[str | None] = mapped_column(Text)
    meets_mandatory: Mapped[bool | None] = mapped_column(Boolean)

    __table_args__ = (
        CheckConstraint("score BETWEEN 0 AND 100", name="score_range"),
        CheckConstraint("weight_snapshot > 0 AND weight_snapshot <= 100", name="weight_range"),
    )
