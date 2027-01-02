from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.gate import Gate, GuardAssignment, GuardDevice
from app.models.person import Person
from app.models.rbac import Permission, Role, RolePermission, UserRole, effective_role_filters
from app.models.user import SocietyMembership, User
from app.modules.auth.repository import effective_membership_filters


class GateRepository:
    def list_gates(self, db: Session, society_id: UUID, limit: int, offset: int) -> list[Gate]:
        return list(db.scalars(select(Gate).where(Gate.society_id == society_id)
                               .order_by(Gate.name, Gate.gate_id).limit(limit).offset(offset)))

    def gate(self, db: Session, society_id: UUID, gate_id: UUID, *, lock: bool = False) -> Gate | None:
        query = select(Gate).where(Gate.society_id == society_id, Gate.gate_id == gate_id)
        return db.scalar(query.with_for_update() if lock else query)

    def assignment(self, db: Session, society_id: UUID, gate_id: UUID, assignment_id: UUID) -> GuardAssignment | None:
        return db.scalar(select(GuardAssignment).where(
            GuardAssignment.society_id == society_id, GuardAssignment.gate_id == gate_id,
            GuardAssignment.assignment_id == assignment_id,
        ))

    def list_assignments(
        self, db: Session, society_id: UUID, gate_id: UUID, limit: int, offset: int,
    ) -> list[GuardAssignment]:
        return list(db.scalars(select(GuardAssignment).where(
            GuardAssignment.society_id == society_id, GuardAssignment.gate_id == gate_id,
        ).order_by(GuardAssignment.starts_at.desc(), GuardAssignment.assignment_id).limit(limit).offset(offset)))

    def active_assignments(self, db: Session, society_id: UUID, membership_id: UUID):
        return db.execute(select(GuardAssignment, Gate.name).join(Gate).where(
            GuardAssignment.society_id == society_id, GuardAssignment.membership_id == membership_id,
            Gate.status == "ACTIVE", GuardAssignment.revoked_at.is_(None),
            GuardAssignment.starts_at <= func.now(),
            (GuardAssignment.ends_at.is_(None) | (GuardAssignment.ends_at > func.now())),
        ).order_by(GuardAssignment.gate_id)).all()

    def active_guard_user(self, db: Session, society_id: UUID, membership_id: UUID) -> UUID | None:
        return db.scalar(select(SocietyMembership.user_id).join(User).where(
            SocietyMembership.society_id == society_id, SocietyMembership.membership_id == membership_id,
            *effective_membership_filters(),
            User.is_active.is_(True),
        ))

    def list_eligible_guards(
        self, db: Session, society_id: UUID, permission: str, search: str | None, limit: int, offset: int,
    ):
        grant = (
            select(UserRole.user_role_id)
            .join(Role, Role.role_id == UserRole.role_id)
            .join(RolePermission, RolePermission.role_id == Role.role_id)
            .join(Permission, Permission.permission_id == RolePermission.permission_id)
            .where(
                UserRole.membership_id == SocietyMembership.membership_id,
                Permission.code == permission,
                *effective_role_filters(),
            )
            .exists()
        )
        stmt = (
            select(Person.full_name.label("display_name"), User.user_id, SocietyMembership.membership_id)
            .select_from(SocietyMembership)
            .join(User, User.user_id == SocietyMembership.user_id)
            .join(Person, Person.person_id == User.person_id)
            .where(
                SocietyMembership.society_id == society_id,
                User.is_active.is_(True),
                *effective_membership_filters(),
                grant,
            )
        )
        if search:
            stmt = stmt.where(Person.full_name.icontains(search, autoescape=True))
        total = db.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = db.execute(stmt.order_by(func.lower(Person.full_name), SocietyMembership.membership_id)
                          .limit(limit).offset(offset)).mappings().all()
        return rows, total

    def list_devices(
        self, db: Session, society_id: UUID, assignment_id: UUID, limit: int, offset: int,
    ) -> list[GuardDevice]:
        return list(db.scalars(select(GuardDevice).where(
            GuardDevice.society_id == society_id, GuardDevice.assignment_id == assignment_id,
        ).order_by(GuardDevice.created_at.desc(), GuardDevice.device_id).limit(limit).offset(offset)))

    def managed_device(self, db: Session, society_id: UUID, assignment_id: UUID, device_id: UUID) -> GuardDevice | None:
        return db.scalar(select(GuardDevice).where(
            GuardDevice.society_id == society_id, GuardDevice.assignment_id == assignment_id,
            GuardDevice.device_id == device_id,
        ).with_for_update())

    def credential_device(
        self, db: Session, society_id: UUID, gate_id: UUID, membership_id: UUID,
        device_id: UUID, *, enrolling: bool,
    ) -> GuardDevice | None:
        query = select(GuardDevice).join(GuardAssignment).join(Gate).where(
            GuardDevice.society_id == society_id, GuardDevice.device_id == device_id,
            GuardDevice.expires_at > func.now(), GuardDevice.revoked_at.is_(None),
            GuardAssignment.membership_id == membership_id, GuardAssignment.gate_id == gate_id,
            GuardAssignment.revoked_at.is_(None), GuardAssignment.starts_at <= func.now(),
            (GuardAssignment.ends_at.is_(None) | (GuardAssignment.ends_at > func.now())),
            Gate.status == "ACTIVE",
        )
        if enrolling:
            return db.scalar(query.where(GuardDevice.enrolled_at.is_(None)).with_for_update(of=GuardDevice))
        return db.scalar(query.where(GuardDevice.enrolled_at.is_not(None)))
