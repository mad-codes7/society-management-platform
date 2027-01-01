from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint, Index, String,
    UniqueConstraint, func, text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, CreatedAtMixin


class Notification(Base, CreatedAtMixin):
    __tablename__ = "notifications"
    __table_args__ = (
        ForeignKeyConstraint(
            ["recipient_id", "society_id"],
            ["society_memberships.user_id", "society_memberships.society_id"],
            name="fk_notifications_recipient",
        ),
        UniqueConstraint("society_id", "recipient_id", "event_key", name="uq_notifications_event"),
        CheckConstraint(
            "btrim(event_key) <> '' AND btrim(notification_type) <> '' "
            "AND btrim(title) <> '' AND btrim(message) <> ''", name="ck_notifications_content",
        ),
        CheckConstraint(
            "(resource_type IS NULL) = (resource_id IS NULL)", name="ck_notifications_reference",
        ),
        CheckConstraint("read_at IS NULL OR published_at IS NOT NULL", name="ck_notifications_read"),
        Index("ix_notifications_inbox", "society_id", "recipient_id", "created_at", "notification_id",
              postgresql_where=text("published_at IS NOT NULL")),
        Index("ix_notifications_unread", "society_id", "recipient_id", "created_at", "notification_id",
              postgresql_where=text("published_at IS NOT NULL AND read_at IS NULL")),
    )

    notification_id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    society_id: Mapped[UUID]
    recipient_id: Mapped[UUID]
    event_key: Mapped[str] = mapped_column(String(160))
    notification_type: Mapped[str] = mapped_column(String(64))
    title: Mapped[str] = mapped_column(String(160))
    message: Mapped[str] = mapped_column(String(1000))
    resource_type: Mapped[str | None] = mapped_column(String(64))
    resource_id: Mapped[UUID | None]
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    @property
    def is_read(self) -> bool:
        return self.read_at is not None


class NotificationOutbox(Base):
    __tablename__ = "notification_outbox"
    __table_args__ = (
        CheckConstraint("status IN ('PENDING','RETRY','DELIVERED','FAILED')", name="ck_outbox_status"),
        CheckConstraint("attempts >= 0", name="ck_outbox_attempts"),
        CheckConstraint("(status = 'DELIVERED') = (delivered_at IS NOT NULL)", name="ck_outbox_delivery"),
        Index("ix_outbox_due", "available_at", "notification_id",
              postgresql_where=text("status IN ('PENDING','RETRY')")),
    )

    notification_id: Mapped[UUID] = mapped_column(ForeignKey("notifications.notification_id"), primary_key=True)
    status: Mapped[str] = mapped_column(String(16), server_default="PENDING")
    attempts: Mapped[int] = mapped_column(server_default="0")
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error_code: Mapped[str | None] = mapped_column(String(40))
