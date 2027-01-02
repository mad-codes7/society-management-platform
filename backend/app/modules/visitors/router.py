from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.dependencies import TenantContext, get_current_user, get_tenant_context
from app.core.rbac import require_permission
from app.models.user import User
from app.modules.visitors.schemas import (
    DeviceProofRequest,
    GateEventSyncRequest,
    GateEventSyncResponse,
    InvitationApproveRequest,
    InvitationApproveResponse,
    InvitationCancelRequest,
    InvitationCreateRequest,
    InvitationResponse,
    OfflineSnapshotResponse,
    PassResponse,
    PassRevokeRequest,
    PassVerifyRequest,
    PassVerifyResponse,
    ReconciliationCreateRequest,
    ReconciliationResponse,
    VisitHistoryResponse,
    VisitorRequestCreate,
    VisitorRequestResponse,
)
from app.modules.visitors.service import visitor_service

router = APIRouter(prefix="/api/v1", tags=["Visitors & Gate Security"])

Db = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]
Tenant = Annotated[TenantContext, Depends(get_tenant_context)]
InviteActor = Annotated[TenantContext, Depends(require_permission("visitor:invite"))]
ApproveActor = Annotated[TenantContext, Depends(require_permission("visitor:approve"))]
GateOperator = Annotated[TenantContext, Depends(require_permission("visitor:gate:operate"))]
ReconcileActor = Annotated[TenantContext, Depends(require_permission("visitor:reconcile"))]
IdempotencyKey = Annotated[str | None, Header(alias="Idempotency-Key")]


@router.post(
    "/societies/{society_id}/visitor-invitations",
    response_model=InvitationResponse,
    status_code=201,
)
def create_invitation(
    society_id: UUID,
    data: InvitationCreateRequest,
    db: Db,
    user: CurrentUser,
    tenant: InviteActor,
    idempotency_key: IdempotencyKey = None,
):
    return visitor_service.create_invitation(db, user, tenant, data, idempotency_key)


@router.post(
    "/societies/{society_id}/visitor-invitations/{invitation_id}/approve",
    response_model=InvitationApproveResponse,
)
def approve_invitation(
    society_id: UUID,
    invitation_id: UUID,
    data: InvitationApproveRequest,
    db: Db,
    user: CurrentUser,
    tenant: ApproveActor,
    idempotency_key: IdempotencyKey = None,
):
    return visitor_service.approve_invitation(db, user, tenant, invitation_id, data, idempotency_key)


@router.post(
    "/societies/{society_id}/visitor-invitations/{invitation_id}/cancel",
    response_model=InvitationResponse,
)
def cancel_invitation(
    society_id: UUID,
    invitation_id: UUID,
    data: InvitationCancelRequest,
    db: Db,
    user: CurrentUser,
    tenant: Tenant,
):
    return visitor_service.cancel_invitation(db, user, tenant, invitation_id, data)


@router.post(
    "/visitor-requests",
    response_model=VisitorRequestResponse,
    status_code=201,
)
def redeem_visitor_request(
    data: VisitorRequestCreate,
    db: Db,
    idempotency_key: IdempotencyKey = None,
):
    return visitor_service.redeem_visitor_request(db, data, idempotency_key)


@router.post(
    "/societies/{society_id}/passes/{pass_id}/revoke",
    response_model=PassResponse,
)
def revoke_pass(
    society_id: UUID,
    pass_id: UUID,
    data: PassRevokeRequest,
    db: Db,
    user: CurrentUser,
    tenant: Tenant,
):
    return visitor_service.revoke_pass(db, user, tenant, pass_id, data)


@router.post(
    "/societies/{society_id}/gates/{gate_id}/visitor-offline-snapshot",
    response_model=OfflineSnapshotResponse,
)
def get_offline_snapshot(
    society_id: UUID,
    gate_id: UUID,
    data: DeviceProofRequest,
    db: Db,
    user: CurrentUser,
    tenant: GateOperator,
):
    return visitor_service.get_offline_snapshot(db, user, tenant, gate_id, data)


@router.post(
    "/societies/{society_id}/gates/{gate_id}/passes/verify",
    response_model=PassVerifyResponse,
)
def verify_pass(
    society_id: UUID,
    gate_id: UUID,
    data: PassVerifyRequest,
    db: Db,
    user: CurrentUser,
    tenant: GateOperator,
):
    return visitor_service.verify_pass_online(db, user, tenant, gate_id, data)


@router.post(
    "/societies/{society_id}/gates/{gate_id}/events:sync",
    response_model=GateEventSyncResponse,
)
def sync_gate_events(
    society_id: UUID,
    gate_id: UUID,
    data: GateEventSyncRequest,
    db: Db,
    user: CurrentUser,
    tenant: GateOperator,
):
    return visitor_service.sync_gate_events(db, user, tenant, gate_id, data)


@router.get(
    "/societies/{society_id}/visits/{visit_id}/history",
    response_model=VisitHistoryResponse,
)
def get_visit_history(
    society_id: UUID,
    visit_id: UUID,
    db: Db,
    user: CurrentUser,
    tenant: Tenant,
):
    return visitor_service.get_visit_history(db, user, tenant, visit_id)


@router.post(
    "/societies/{society_id}/visits/{visit_id}/reconciliations",
    response_model=ReconciliationResponse,
    status_code=201,
)
def create_reconciliation(
    society_id: UUID,
    visit_id: UUID,
    data: ReconciliationCreateRequest,
    db: Db,
    user: CurrentUser,
    tenant: ReconcileActor,
):
    return visitor_service.create_reconciliation(db, user, tenant, visit_id, data)