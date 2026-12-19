from __future__ import annotations

from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.dependencies import TenantContext, get_current_user
from app.core.personal_records import PersonalReadScope, require_personal_read
from app.core.rbac import require_permission
from app.models.history import Lease
from app.models.user import User
from app.modules.leases.schemas import LeaseCreate, LeaseEnd, LeaseResponse, LeaseUpdate
from app.modules.leases.service import lease_service

router = APIRouter(
    prefix="/api/v1/leases",
    tags=["Lease History"],
    dependencies=[Depends(get_current_user)],
)


def lease_response(lease: Lease, viewer_person_id: UUID | None) -> LeaseResponse:
    response = LeaseResponse.model_validate(lease)
    if viewer_person_id is None:
        return response
    return response.model_copy(update={
        "tenant_person_id": viewer_person_id if lease.tenant_person_id == viewer_person_id else None,
        "owner_person_id": viewer_person_id if lease.owner_person_id == viewer_person_id else None,
    })


@router.post(
    "/societies/{society_id}",
    response_model=LeaseResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_lease(
    society_id: UUID,
    data: LeaseCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    tenant_context: TenantContext = Depends(require_permission("property:manage", "resident:manage")),
):
    return lease_service.create(
        db,
        tenant_context.society_id,
        data,
        current_user.user_id,
    )


@router.get(
    "/societies/{society_id}",
    response_model=list[LeaseResponse],
)
def list_leases(
    society_id: UUID,
    unit_id: Optional[UUID] = Query(default=None),
    tenant_person_id: Optional[UUID] = Query(default=None),
    db: Session = Depends(get_db),
    scope: PersonalReadScope = Depends(require_personal_read("property:read")),
):
    leases = lease_service.list(
        db,
        scope.society_id,
        unit_id,
        tenant_person_id,
        viewer_person_id=scope.person_id,
    )
    return [lease_response(lease, scope.person_id) for lease in leases]


@router.get(
    "/societies/{society_id}/{lease_id}",
    response_model=LeaseResponse,
)
def get_lease(
    society_id: UUID,
    lease_id: UUID,
    db: Session = Depends(get_db),
    scope: PersonalReadScope = Depends(require_personal_read("property:read")),
):
    lease = lease_service.get(
        db, scope.society_id, lease_id, viewer_person_id=scope.person_id
    )
    return lease_response(lease, scope.person_id)


@router.patch(
    "/societies/{society_id}/{lease_id}",
    response_model=LeaseResponse,
)
def update_lease(
    society_id: UUID,
    lease_id: UUID,
    data: LeaseUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    tenant_context: TenantContext = Depends(require_permission("property:manage", "resident:manage")),
):
    return lease_service.update(
        db,
        tenant_context.society_id,
        lease_id,
        data,
        current_user.user_id,
    )


@router.post(
    "/societies/{society_id}/{lease_id}/end",
    response_model=LeaseResponse,
)
def end_lease(
    society_id: UUID,
    lease_id: UUID,
    data: LeaseEnd,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    tenant_context: TenantContext = Depends(require_permission("property:manage", "resident:manage")),
):
    return lease_service.end(
        db,
        tenant_context.society_id,
        lease_id,
        data.lease_end,
        current_user.user_id,
    )
