from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.dependencies import TenantContext
from app.models.notification import Notification, NotificationOutbox
from app.modules.notifications.schemas import NotificationCreate


class NotificationRepository:
    def enqueue(self, db: Session, data: NotificationCreate) -> UUID:
        values = data.model_dump()
        notification_id = db.scalar(
            insert(Notification).values(**values)
            .on_conflict_do_nothing(constraint="uq_notifications_event")
            .returning(Notification.notification_id)
        )
        if notification_id is not None:
            db.add(NotificationOutbox(notification_id=notification_id))
            db.flush()
            return notification_id

        existing = db.execute(select(Notification).where(
            Notification.society_id == data.society_id,
            Notification.recipient_id == data.recipient_id,
            Notification.event_key == data.event_key,
        )).scalar_one()
        if any(getattr(existing, field) != value for field, value in values.items()):
            raise ValueError("Notification event key already used with different content.")
        return existing.notification_id

    def inbox(self, tenant: TenantContext, unread_only: bool):
        query = select(Notification).where(
            Notification.society_id == tenant.society_id,
            Notification.recipient_id == tenant.user_id,
            Notification.published_at.is_not(None),
        )
        return query.where(Notification.read_at.is_(None)) if unread_only else query

    def count(self, db: Session, tenant: TenantContext, unread_only: bool) -> int:
        return db.execute(self.inbox(tenant, unread_only).with_only_columns(func.count())).scalar_one()

    def list_items(self, db: Session, tenant: TenantContext, unread_only: bool, limit: int, offset: int):
        query = self.inbox(tenant, unread_only).order_by(
            Notification.created_at.desc(), Notification.notification_id.desc(),
        )
        return list(db.scalars(query.limit(limit).offset(offset)))

    def mark_read(self, db: Session, tenant: TenantContext, notification_id: UUID):
        item = db.scalar(self.inbox(tenant, False).where(
            Notification.notification_id == notification_id,
        ).with_for_update().execution_options(populate_existing=True))
        if item is not None and item.read_at is None:
            item.read_at = db.scalar(select(func.clock_timestamp()))
            db.flush()
        return item

    def claim_due(self, db: Session, limit: int):
        return list(db.scalars(
            select(NotificationOutbox)
            .where(NotificationOutbox.status.in_(("PENDING", "RETRY")),
                   NotificationOutbox.available_at <= func.statement_timestamp())
            .order_by(NotificationOutbox.available_at, NotificationOutbox.notification_id)
            .limit(limit).with_for_update(skip_locked=True)
        ))

    def publish(self, db: Session, notification_id: UUID):
        return db.execute(
            update(Notification).where(Notification.notification_id == notification_id)
            .values(published_at=func.coalesce(Notification.published_at, func.clock_timestamp()))
            .returning(Notification.published_at)
        ).scalar_one()
