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
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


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
    )
