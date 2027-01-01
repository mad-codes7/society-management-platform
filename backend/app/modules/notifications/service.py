from datetime import timedelta
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.core.dependencies import TenantContext
from app.modules.notifications.repository import NotificationRepository
from app.modules.notifications.schemas import InboxResponse, NotificationCreate, NotificationResponse


class NotificationService:
    def __init__(self):
        self.repository = NotificationRepository()

    def enqueue(self, db: Session, data: NotificationCreate) -> UUID:
        """Join the producer's transaction, including any newly created membership."""
        db.flush()
        return self.repository.enqueue(db, data)

    def inbox(self, db: Session, tenant: TenantContext, unread_only: bool, limit: int, offset: int):
        return InboxResponse(
            items=self.repository.list_items(db, tenant, unread_only, limit, offset),
            total=self.repository.count(db, tenant, unread_only),
            limit=limit, offset=offset,
        )

    def unread_count(self, db: Session, tenant: TenantContext) -> int:
        return self.repository.count(db, tenant, True)

    def mark_read(self, db: Session, tenant: TenantContext, notification_id: UUID):
        item = self.repository.mark_read(db, tenant, notification_id)
        if item is None:
            raise HTTPException(404, "Notification not found.")
        response = NotificationResponse.model_validate(item)
        db.commit()
        return response

    def process_batch(self, db: Session, limit: int = 50) -> int:
        """Worker only. The caller owns the outer transaction and row locks."""
        if not 1 <= limit <= 100:
            raise ValueError("Batch size must be between 1 and 100.")
        jobs = self.repository.claim_due(db, limit)
        for job in jobs:
            job.attempts += 1
            try:
                with db.begin_nested():
                    job.delivered_at = self.repository.publish(db, job.notification_id)
                    job.status = "DELIVERED"
                    job.last_error_code = None
            except DBAPIError as error:
                if error.connection_invalidated or getattr(error.orig, "sqlstate", None) in ("40001", "40P01"):
                    raise
                job.last_error_code = "INBOX_WRITE_FAILED"
                job.status = "FAILED" if job.attempts >= 5 else "RETRY"
                job.available_at = db.scalar(select(func.clock_timestamp())) + timedelta(
                    seconds=30 * 2 ** (job.attempts - 1),
                )
        return len(jobs)


notification_service = NotificationService()
