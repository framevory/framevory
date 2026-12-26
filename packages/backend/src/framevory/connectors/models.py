from datetime import datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, ForeignKey, LargeBinary, String, func
from sqlalchemy.orm import Mapped, mapped_column

from framevory.common.clock import utcnow
from framevory.db.base import Base


class ConnectorApp(Base):
    """The OAuth app of a cloud provider that an instance admin entered."""

    __tablename__ = "connector_apps"
    __table_args__ = (
        CheckConstraint("provider IN ('google_drive', 'microsoft')", name="provider"),
    )

    provider: Mapped[str] = mapped_column(String(16), primary_key=True)
    client_id: Mapped[str] = mapped_column(String(255))
    client_secret: Mapped[bytes] = mapped_column(LargeBinary)
    tenant: Mapped[str | None] = mapped_column(String(100))
    updated_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    updated_at: Mapped[datetime] = mapped_column(
        default=utcnow, server_default=func.now(), onupdate=utcnow
    )
