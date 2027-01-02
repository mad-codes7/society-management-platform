from datetime import datetime, timedelta
from hashlib import sha256
from hmac import compare_digest
import re
from secrets import token_urlsafe
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.dependencies import TenantContext
from app.core.rbac import check_tenant_permission
from app.models.gate import Gate, GuardAssignment, GuardDevice
from app.models.society import Society
from app.models.user import User
from app.modules.audit.service import audit_service
from app.modules.auth.repository import AuthRepository
from app.modules.gates.repository import GateRepository
from app.modules.gates.schemas import (
    AssignmentCreate, DeviceCredentialResponse, EligibleGuardPage, GateCreate, GateUpdate, GuardAuthorizationResponse,
)


GATE_OPERATE = "visitor:gate:operate"
PAIRING_LIFETIME = timedelta(minutes=10)
DEVICE_LIFETIME = timedelta(days=90)
KEY_PATTERN = re.compile(r"([0-9a-f-]{36})\.([A-Za-z0-9_-]{43})")


def database_now(db: Session) -> datetime:
    return db.execute(select(func.now())).scalar_one()


def invalid_credential() -> HTTPException:
    return HTTPException(403, "Device is not authorized for this gate.")


class GateService:
    def __init__(self) -> None:
        self.repo = GateRepository()

    def require_active_society(self, db: Session, society_id: UUID) -> None:
        society = db.get(Society, society_id)
        if society is None or society.status != "ACTIVE":
            raise HTTPException(403, "Society is not active.")

    def guard_context(self, db: Session, user: User, society_id: UUID) -> TenantContext:
        self.require_active_society(db, society_id)
        membership = AuthRepository().get_active_membership_for_user_in_society(db, user.user_id, society_id)
        if membership is None:
            raise HTTPException(403, "An active guard membership is required.")
        context = TenantContext(user.user_id, society_id, membership.membership_id)
        check_tenant_permission(db, context, GATE_OPERATE)
        return context

    def list_eligible_guards(
        self, db: Session, tenant: TenantContext, search: str | None, limit: int, offset: int,
    ) -> EligibleGuardPage:
        self.require_active_society(db, tenant.society_id)
        rows, total = self.repo.list_eligible_guards(db, tenant.society_id, GATE_OPERATE, search, limit, offset)
        return EligibleGuardPage(items=rows, total=total, limit=limit, offset=offset)

    def gate(self, db: Session, society_id: UUID, gate_id: UUID, *, lock: bool = False) -> Gate:
        row = self.repo.gate(db, society_id, gate_id, lock=lock)
        if row is None:
            raise HTTPException(404, "Gate not found.")
        return row

    def assignment(
        self, db: Session, society_id: UUID, gate_id: UUID, assignment_id: UUID,
    ) -> GuardAssignment:
        row = self.repo.assignment(db, society_id, gate_id, assignment_id)
        if row is None:
            raise HTTPException(404, "Guard assignment not found.")
        return row

    def create_gate(self, db: Session, tenant: TenantContext, data: GateCreate) -> Gate:
        self.require_active_society(db, tenant.society_id)
        row = Gate(society_id=tenant.society_id, name=data.name, status="ACTIVE")
        self.save(db, tenant, row, "gate.create", "gate", {"status": row.status})
        return row

    def update_gate(self, db: Session, tenant: TenantContext, gate_id: UUID, data: GateUpdate) -> Gate:
        row = self.gate(db, tenant.society_id, gate_id, lock=True)
        before = {"status": row.status}
        changes = {field: value for field, value in data.model_dump(exclude_unset=True).items()
                   if getattr(row, field) != value}
        if changes:
            for field, value in changes.items():
                setattr(row, field, value)
            self.save(db, tenant, row, "gate.update", "gate", {"status": row.status, "changed_fields": list(changes)}, before)
        return row

    def create_assignment(
        self, db: Session, tenant: TenantContext, gate_id: UUID, data: AssignmentCreate,
    ) -> GuardAssignment:
        self.require_active_society(db, tenant.society_id)
        gate = self.gate(db, tenant.society_id, gate_id, lock=True)
        if gate.status != "ACTIVE":
            raise HTTPException(409, "Gate is inactive.")
        user_id = self.repo.active_guard_user(db, tenant.society_id, data.membership_id)
        if user_id is None:
            raise HTTPException(404, "Eligible society membership not found.")
        check_tenant_permission(db, TenantContext(user_id, tenant.society_id, data.membership_id), GATE_OPERATE)
        if data.ends_at is not None and data.ends_at <= database_now(db):
            raise HTTPException(422, "Assignment must end in the future.")
        row = GuardAssignment(society_id=tenant.society_id, gate_id=gate_id, **data.model_dump())
        self.save(db, tenant, row, "guard_assignment.create", "guard_assignment", {
            "gate_id": str(gate_id), "membership_id": str(row.membership_id),
            "starts_at": row.starts_at.isoformat(),
            "ends_at": row.ends_at.isoformat() if row.ends_at else None,
        })
        return row

    def revoke_assignment(
        self, db: Session, tenant: TenantContext, gate_id: UUID, assignment_id: UUID,
    ) -> GuardAssignment:
        self.gate(db, tenant.society_id, gate_id, lock=True)
        row = self.assignment(db, tenant.society_id, gate_id, assignment_id)
        if row.revoked_at is None:
            row.revoked_at = database_now(db)
            self.save(db, tenant, row, "guard_assignment.revoke", "guard_assignment", {"gate_id": str(gate_id)})
        return row

    def issue_pairing_key(
        self, db: Session, tenant: TenantContext, gate_id: UUID, assignment_id: UUID,
    ) -> DeviceCredentialResponse:
        self.require_active_society(db, tenant.society_id)
        gate = self.gate(db, tenant.society_id, gate_id, lock=True)
        assignment = self.assignment(db, tenant.society_id, gate_id, assignment_id)
        now = database_now(db)
        if (
            gate.status != "ACTIVE" or assignment.revoked_at is not None or assignment.starts_at > now
            or (assignment.ends_at is not None and assignment.ends_at <= now)
        ):
            raise HTTPException(409, "An effective assignment and active gate are required.")
        user_id = self.repo.active_guard_user(db, tenant.society_id, assignment.membership_id)
        if user_id is None:
            raise HTTPException(409, "An active guard membership is required.")
        check_tenant_permission(
            db, TenantContext(user_id, tenant.society_id, assignment.membership_id), GATE_OPERATE,
        )
        secret = token_urlsafe(32)
        row = GuardDevice(
            society_id=tenant.society_id, assignment_id=assignment_id,
            credential_hash=sha256(secret.encode("ascii")).hexdigest(), expires_at=now + PAIRING_LIFETIME,
        )
        self.save(db, tenant, row, "guard_device.pairing_issued", "guard_device", {"assignment_id": str(assignment_id)})
        return DeviceCredentialResponse(device_id=row.device_id, device_key=f"{row.device_id}.{secret}", expires_at=row.expires_at)

    def revoke_device(
        self, db: Session, tenant: TenantContext, gate_id: UUID, assignment_id: UUID, device_id: UUID,
    ) -> GuardDevice:
        self.assignment(db, tenant.society_id, gate_id, assignment_id)
        row = self.repo.managed_device(db, tenant.society_id, assignment_id, device_id)
        if row is None:
            raise HTTPException(404, "Guard device not found.")
        if row.revoked_at is None:
            row.revoked_at = database_now(db)
            self.save(db, tenant, row, "guard_device.revoke", "guard_device", {"assignment_id": str(assignment_id)})
        return row

    def verify_device(
        self, db: Session, tenant: TenantContext, gate_id: UUID, key: str | None, *, enrolling: bool = False,
    ) -> GuardDevice:
        match = KEY_PATTERN.fullmatch(key or "")
        if not match or tenant.membership_id is None:
            raise invalid_credential()
        try:
            device_id = UUID(match[1])
        except ValueError:
            raise invalid_credential() from None
        row = self.repo.credential_device(
            db, tenant.society_id, gate_id, tenant.membership_id, device_id, enrolling=enrolling,
        )
        if row is None or not compare_digest(row.credential_hash, sha256(match[2].encode("ascii")).hexdigest()):
            raise invalid_credential()
        return row

    def enroll_device(
        self, db: Session, tenant: TenantContext, gate_id: UUID, key: str | None,
    ) -> DeviceCredentialResponse:
        # Serialize enrollment with gate administration, assignment revocation and other pairing attempts.
        gate = self.repo.gate(db, tenant.society_id, gate_id, lock=True)
        if gate is None or gate.status != "ACTIVE":
            raise invalid_credential()
        row = self.verify_device(db, tenant, gate_id, key, enrolling=True)
        secret = token_urlsafe(32)
        row.credential_hash = sha256(secret.encode("ascii")).hexdigest()
        row.enrolled_at = database_now(db)
        row.expires_at = row.enrolled_at + DEVICE_LIFETIME
        self.save(db, tenant, row, "guard_device.enroll", "guard_device", {"assignment_id": str(row.assignment_id)})
        return DeviceCredentialResponse(device_id=row.device_id, device_key=f"{row.device_id}.{secret}", expires_at=row.expires_at)

    def authorize_guard(
        self, db: Session, tenant: TenantContext, gate_id: UUID, key: str | None,
    ) -> GuardAuthorizationResponse:
        row = self.verify_device(db, tenant, gate_id, key)
        return GuardAuthorizationResponse(
            user_id=tenant.user_id, society_id=tenant.society_id, gate_id=gate_id,
            assignment_id=row.assignment_id, device_id=row.device_id,
        )

    def save(self, db: Session, tenant: TenantContext, row, action: str, entity: str, after: dict, before=None) -> None:
        try:
            db.add(row)
            db.flush()
            entity_id = {"gate": "gate_id", "guard_assignment": "assignment_id", "guard_device": "device_id"}[entity]
            audit_service.record(
                db, action=action, entity_type=entity, entity_id=getattr(row, entity_id),
                actor_user_id=tenant.user_id, society_id=tenant.society_id, before_data=before, after_data=after,
            )
            db.commit()
        except IntegrityError as error:
            db.rollback()
            constraint = getattr(getattr(error.orig, "diag", None), "constraint_name", None)
            if constraint == "uq_gates_society_name":
                raise HTTPException(409, "Gate name already exists in this society.") from None
            if constraint == "ex_guard_assignments_overlap":
                raise HTTPException(409, "The guard already has an overlapping assignment at this gate.") from None
            raise
        except Exception:
            db.rollback()
            raise


gate_service = GateService()
