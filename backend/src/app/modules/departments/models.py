from sqlalchemy import BigInteger, Boolean, Identity, String, UniqueConstraint, true
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


# Danh mục phòng ban: nạp sẵn khi triển khai; Admin thêm/đổi tên (15/12), không xóa/tắt.
class Department(Base):
    """Company department; Admin can add and rename, never delete (15/12)."""

    __tablename__ = "departments"

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=true())

    __table_args__ = (UniqueConstraint("name", name="departments_name_key"),)
