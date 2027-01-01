from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.dependencies import TenantContext, get_tenant_context
from app.core.rbac import check_tenant_permission
from app.models.society import Society
from app.modules.auth.repository import AuthRepository
from app.modules.notifications.schemas import InboxResponse, NotificationResponse, UnreadCount
from app.modules.notifications.service import notification_service


router = APIRouter(prefix="/api/v1/societies/{society_id}/notifications", tags=["Notifications"])
Db = Annotated[Session, Depends(get_db)]


def recipient_context(
    db: Db, response: Response, tenant: Annotated[TenantContext, Depends(get_tenant_context)],
) -> TenantContext:
    # Platform administration cannot substitute for an actual inbox membership.
    if tenant.membership_id is None:
        membership = AuthRepository().get_active_membership_for_user_in_society(
            db, tenant.user_id, tenant.society_id,
        )
        society = db.get(Society, tenant.society_id)
        if membership is None or society is None or society.status != "ACTIVE":
            raise HTTPException(403, "Active society membership required.")
        tenant = TenantContext(tenant.user_id, tenant.society_id, membership.membership_id)
    check_tenant_permission(db, tenant, "notification:read")
    response.headers["Cache-Control"] = "no-store"
    return tenant


Recipient = Annotated[TenantContext, Depends(recipient_context)]


@router.get("", response_model=InboxResponse)
def inbox(
    db: Db, tenant: Recipient, unread_only: bool = False,
    limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0),
):
    return notification_service.inbox(db, tenant, unread_only, limit, offset)


@router.get("/unread-count", response_model=UnreadCount)
def unread_count(db: Db, tenant: Recipient):
    return UnreadCount(unread_count=notification_service.unread_count(db, tenant))


@router.post("/{notification_id}/read", response_model=NotificationResponse)
def mark_read(notification_id: UUID, db: Db, tenant: Recipient):
    return notification_service.mark_read(db, tenant, notification_id)
