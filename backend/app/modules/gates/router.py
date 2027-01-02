from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Response
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.dependencies import TenantContext, get_current_user
from app.core.rbac import require_permission
from app.models.user import User
from app.modules.gates.schemas import (
    AssignmentCreate, AssignmentResponse, DeviceCredentialResponse, DeviceResponse, EligibleGuardPage,
    GateCreate, GateResponse, GateUpdate, GuardAuthorizationResponse, GuardGateOption,
)
from app.modules.gates.service import gate_service


router = APIRouter(prefix="/api/v1/societies/{society_id}", tags=["Gates and Guards"])
Db = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]
GateReader = Annotated[TenantContext, Depends(require_permission("security:gate:read"))]
GateManager = Annotated[TenantContext, Depends(require_permission("security:gate:manage"))]
AssignmentManager = Annotated[TenantContext, Depends(require_permission("security:guard:assign"))]
DeviceManager = Annotated[TenantContext, Depends(require_permission("security:device:manage"))]
DeviceKey = Annotated[str | None, Header(alias="X-Guard-Device-Key", description="Required guard device key.")]
Limit = Annotated[int, Query(ge=1, le=100)]
Offset = Annotated[int, Query(ge=0)]


def require_guard_context(society_id: UUID, db: Db, user: CurrentUser) -> TenantContext:
    return gate_service.guard_context(db, user, society_id)


Guard = Annotated[TenantContext, Depends(require_guard_context)]


def require_gate_operator(
    gate_id: UUID, db: Db, guard: Guard, key: DeviceKey = None,
) -> GuardAuthorizationResponse:
    """Require a live user session, effective gate assignment and enrolled device."""
    return gate_service.authorize_guard(db, guard, gate_id, key)


@router.get("/gates", response_model=list[GateResponse])
def list_gates(society_id: UUID, db: Db, tenant: GateReader, limit: Limit = 50, offset: Offset = 0):
    return gate_service.repo.list_gates(db, tenant.society_id, limit, offset)


@router.post("/gates", response_model=GateResponse, status_code=201)
def create_gate(society_id: UUID, data: GateCreate, db: Db, tenant: GateManager):
    return gate_service.create_gate(db, tenant, data)


@router.get("/gates/{gate_id}", response_model=GateResponse)
def get_gate(society_id: UUID, gate_id: UUID, db: Db, tenant: GateReader):
    return gate_service.gate(db, tenant.society_id, gate_id)


@router.patch("/gates/{gate_id}", response_model=GateResponse)
def update_gate(society_id: UUID, gate_id: UUID, data: GateUpdate, db: Db, tenant: GateManager):
    return gate_service.update_gate(db, tenant, gate_id, data)


@router.get("/guards/eligible", response_model=EligibleGuardPage)
def list_eligible_guards(
    db: Db, tenant: AssignmentManager, response: Response, limit: Limit = 50, offset: Offset = 0,
    search: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
):
    response.headers["Cache-Control"] = "private, no-store"
    return gate_service.list_eligible_guards(db, tenant, search, limit, offset)


@router.get("/guard-assignments/me", response_model=list[GuardGateOption])
def list_my_assignments(society_id: UUID, db: Db, guard: Guard):
    rows = gate_service.repo.active_assignments(db, guard.society_id, guard.membership_id)
    return [
        GuardGateOption(**AssignmentResponse.model_validate(assignment).model_dump(), gate_name=name)
        for assignment, name in rows
    ]


@router.get("/gates/{gate_id}/assignments", response_model=list[AssignmentResponse])
def list_assignments(
    society_id: UUID, gate_id: UUID, db: Db, tenant: AssignmentManager, limit: Limit = 50, offset: Offset = 0,
):
    gate_service.gate(db, tenant.society_id, gate_id)
    return gate_service.repo.list_assignments(db, tenant.society_id, gate_id, limit, offset)


@router.post("/gates/{gate_id}/assignments", response_model=AssignmentResponse, status_code=201)
def create_assignment(
    society_id: UUID, gate_id: UUID, data: AssignmentCreate, db: Db, tenant: AssignmentManager,
):
    return gate_service.create_assignment(db, tenant, gate_id, data)


@router.post("/gates/{gate_id}/assignments/{assignment_id}/revoke", response_model=AssignmentResponse)
def revoke_assignment(
    society_id: UUID, gate_id: UUID, assignment_id: UUID, db: Db, tenant: AssignmentManager,
):
    return gate_service.revoke_assignment(db, tenant, gate_id, assignment_id)


devices_path = "/gates/{gate_id}/assignments/{assignment_id}/devices"


@router.get(devices_path, response_model=list[DeviceResponse])
def list_devices(
    society_id: UUID, gate_id: UUID, assignment_id: UUID, db: Db, tenant: DeviceManager,
    limit: Limit = 50, offset: Offset = 0,
):
    gate_service.assignment(db, tenant.society_id, gate_id, assignment_id)
    return gate_service.repo.list_devices(db, tenant.society_id, assignment_id, limit, offset)


@router.post(devices_path, response_model=DeviceCredentialResponse, status_code=201)
def issue_pairing_key(
    society_id: UUID, gate_id: UUID, assignment_id: UUID, response: Response, db: Db, tenant: DeviceManager,
):
    response.headers["Cache-Control"] = "no-store"
    return gate_service.issue_pairing_key(db, tenant, gate_id, assignment_id)


@router.post(devices_path + "/{device_id}/revoke", response_model=DeviceResponse)
def revoke_device(
    society_id: UUID, gate_id: UUID, assignment_id: UUID, device_id: UUID, db: Db, tenant: DeviceManager,
):
    return gate_service.revoke_device(db, tenant, gate_id, assignment_id, device_id)


@router.post("/gates/{gate_id}/devices/enroll", response_model=DeviceCredentialResponse)
def enroll_device(
    society_id: UUID, gate_id: UUID, response: Response, db: Db, guard: Guard, key: DeviceKey = None,
):
    response.headers["Cache-Control"] = "no-store"
    return gate_service.enroll_device(db, guard, gate_id, key)


@router.post("/gates/{gate_id}/authorize", response_model=GuardAuthorizationResponse)
def authorize_gate(
    society_id: UUID, gate_id: UUID, response: Response,
    authorization: Annotated[GuardAuthorizationResponse, Depends(require_gate_operator)],
):
    response.headers["Cache-Control"] = "no-store"
    return authorization
