from __future__ import annotations
from typing import Optional, List
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.dependencies import get_current_user, resolve_tenant_context
from app.core.personal_records import PersonalReadScope, require_personal_read, resolve_personal_read
from app.core.rbac import check_tenant_permission
from app.models.user import User
from app.modules.residents.schemas import (
    EmergencyContactCreate,
    EmergencyContactResponse,
    FamilyMemberCreate,
    FamilyMemberResponse,
    ResidentCreate,
    ResidentResponse,
)
from app.modules.residents.service import ResidentService

router = APIRouter(
    prefix="/api/v1/residents",
    tags=["Residents & People Master"],
    dependencies=[Depends(get_current_user)],
)

service = ResidentService()


def resident_scope(
    db: Session, user: User, resident_id: UUID, *, manage: bool = False
) -> PersonalReadScope:
    # Until tenant authorization succeeds, resolve only routing metadata.
    society_id = service.repository.get_resident_society_id(db, resident_id)
    if society_id is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resident not found.")
    try:
        tenant = resolve_tenant_context(db, user, society_id)
        if manage:
            check_tenant_permission(db, tenant, "resident:manage")
            return PersonalReadScope(society_id, None)
        return resolve_personal_read(db, tenant, user, "resident:read")
    except HTTPException as error:
        if error.status_code != status.HTTP_403_FORBIDDEN:
            raise
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Resident not found."
        ) from None


@router.post(
    "",
    response_model=ResidentResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_resident(
    data: ResidentCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    tenant = resolve_tenant_context(db, current_user, data.society_id)
    check_tenant_permission(db, tenant, "resident:manage")
    return service.create_resident(db, data, current_user.user_id)


@router.get(
    "/societies/{society_id}",
    response_model=List[ResidentResponse],
)
def list_residents(
    unit_id: Optional[UUID] = Query(default=None),
    db: Session = Depends(get_db),
    scope: PersonalReadScope = Depends(require_personal_read("resident:read")),
):
    return service.list_residents(db, scope, unit_id)


# Family Member endpoints (Static routes declared before generic /{resident_id})
@router.post(
    "/family-members",
    response_model=FamilyMemberResponse,
    status_code=status.HTTP_201_CREATED,
)
def add_family_member(
    data: FamilyMemberCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    scope = resident_scope(db, current_user, data.resident_id, manage=True)
    resident = service.get_resident(db, scope, data.resident_id)
    return service.add_family_member(db, resident, data, current_user.user_id)


# Emergency Contact endpoints (Static routes declared before generic /{resident_id})
@router.post(
    "/emergency-contacts",
    response_model=EmergencyContactResponse,
    status_code=status.HTTP_201_CREATED,
)
def add_emergency_contact(
    data: EmergencyContactCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    scope = resident_scope(db, current_user, data.resident_id, manage=True)
    resident = service.get_resident(db, scope, data.resident_id)
    return service.add_emergency_contact(db, resident, data, current_user.user_id)


# Generic Resident ID endpoints
@router.get(
    "/{resident_id}",
    response_model=ResidentResponse,
)
def get_resident(
    resident_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    scope = resident_scope(db, current_user, resident_id)
    return service.get_resident(db, scope, resident_id)


@router.get(
    "/{resident_id}/family-members",
    response_model=List[FamilyMemberResponse],
)
def list_family_members(
    resident_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    scope = resident_scope(db, current_user, resident_id)
    resident = service.get_resident(db, scope, resident_id)
    members = service.list_family_members(db, resident)
    if scope.person_id is None:
        return members
    return [
        FamilyMemberResponse.model_validate(member).model_copy(update={"person_id": None})
        for member in members
    ]


@router.get(
    "/{resident_id}/emergency-contacts",
    response_model=List[EmergencyContactResponse],
)
def list_emergency_contacts(
    resident_id: UUID,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    scope = resident_scope(db, current_user, resident_id)
    resident = service.get_resident(db, scope, resident_id)
    contacts = service.list_emergency_contacts(db, resident)
    if scope.person_id is None:
        return contacts
    return [
        EmergencyContactResponse.model_validate(contact).model_copy(update={"person_id": None})
        for contact in contacts
    ]
