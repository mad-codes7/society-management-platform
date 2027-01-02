from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.gate import Gate, GuardAssignment, GuardDevice
from app.models.history import Ownership
from app.models.person import Resident
from app.models.visitor import (
    GateEvent,
    Visit,
    VisitorIdempotencyKey,
    VisitorInvitation,
    VisitorPass,
    VisitReconciliation,
)


class VisitorRepository:
    def get_idempotency(
        self,
        db: Session,
        *,
        actor_scope: str,
        operation: str,
        target_id: str,
        idempotency_key: str,
    ) -> VisitorIdempotencyKey | None:
        return db.scalar(
            select(VisitorIdempotencyKey).where(
                VisitorIdempotencyKey.actor_scope == actor_scope,
                VisitorIdempotencyKey.operation == operation,
                VisitorIdempotencyKey.target_id == target_id,
                VisitorIdempotencyKey.idempotency_key == idempotency_key,
            )
        )

    def has_active_host_unit_relationship(
        self, db: Session, *, society_id: UUID, unit_id: UUID, person_id: UUID
    ) -> bool:
        resident = db.scalar(
            select(Resident.resident_id).where(
                Resident.society_id == society_id,
                Resident.unit_id == unit_id,
                Resident.person_id == person_id,
                Resident.status == "ACTIVE",
            )
        )
        if resident is not None:
            return True
        owner = db.scalar(
            select(Ownership.ownership_id).where(
                Ownership.society_id == society_id,
                Ownership.unit_id == unit_id,
                Ownership.person_id == person_id,
                Ownership.status == "ACTIVE",
            )
        )
        return owner is not None

    def get_active_gate(self, db: Session, society_id: UUID, gate_id: UUID) -> Gate | None:
        return db.scalar(
            select(Gate).where(
                Gate.society_id == society_id,
                Gate.gate_id == gate_id,
                Gate.status == "ACTIVE",
            )
        )

    def get_invitation(
        self, db: Session, society_id: UUID, invitation_id: UUID, *, for_update: bool = False
    ) -> VisitorInvitation | None:
        stmt = select(VisitorInvitation).where(
            VisitorInvitation.society_id == society_id,
            VisitorInvitation.invitation_id == invitation_id,
        )
        if for_update:
            stmt = stmt.with_for_update()
        return db.scalar(stmt)

    def get_invitation_by_credential_hash(
        self, db: Session, credential_hash: str, *, for_update: bool = False
    ) -> VisitorInvitation | None:
        stmt = select(VisitorInvitation).where(VisitorInvitation.credential_hash == credential_hash)
        if for_update:
            stmt = stmt.with_for_update()
        return db.scalar(stmt)

    def get_visit(
        self, db: Session, society_id: UUID, visit_id: UUID, *, for_update: bool = False
    ) -> Visit | None:
        stmt = select(Visit).where(Visit.society_id == society_id, Visit.visit_id == visit_id)
        if for_update:
            stmt = stmt.with_for_update()
        return db.scalar(stmt)

    def get_pass(
        self, db: Session, society_id: UUID, pass_id: UUID, *, for_update: bool = False
    ) -> VisitorPass | None:
        stmt = select(VisitorPass).where(
            VisitorPass.society_id == society_id,
            VisitorPass.pass_id == pass_id,
        )
        if for_update:
            stmt = stmt.with_for_update()
        return db.scalar(stmt)

    def list_revoked_passes_for_gate(
        self, db: Session, society_id: UUID, gate_id: UUID, now: datetime
    ) -> list[VisitorPass]:
        return list(
            db.scalars(
                select(VisitorPass).where(
                    VisitorPass.society_id == society_id,
                    VisitorPass.gate_id == gate_id,
                    VisitorPass.status == "REVOKED",
                    VisitorPass.valid_until >= now,
                )
            ).all()
        )

    def get_active_guard_device_context(
        self,
        db: Session,
        *,
        society_id: UUID,
        gate_id: UUID,
        membership_id: UUID,
        device_id: UUID,
        credential_hash: str,
        now: datetime,
    ) -> tuple[GuardAssignment, GuardDevice] | None:
        row = db.execute(
            select(GuardAssignment, GuardDevice)
            .join(
                GuardDevice,
                (GuardDevice.society_id == GuardAssignment.society_id)
                & (GuardDevice.assignment_id == GuardAssignment.assignment_id),
            )
            .where(
                GuardAssignment.society_id == society_id,
                GuardAssignment.gate_id == gate_id,
                GuardAssignment.membership_id == membership_id,
                GuardAssignment.revoked_at.is_(None),
                GuardAssignment.starts_at <= now,
                (GuardAssignment.ends_at.is_(None)) | (GuardAssignment.ends_at > now),
                GuardDevice.device_id == device_id,
                GuardDevice.credential_hash == credential_hash,
                GuardDevice.enrolled_at.is_not(None),
                GuardDevice.revoked_at.is_(None),
                GuardDevice.expires_at > now,
            )
        ).first()
        if row is None:
            return None
        return row[0], row[1]

    def has_active_guard_assignment_for_gate(
        self, db: Session, *, society_id: UUID, gate_id: UUID, membership_id: UUID, now: datetime
    ) -> bool:
        assignment_id = db.scalar(
            select(GuardAssignment.assignment_id).where(
                GuardAssignment.society_id == society_id,
                GuardAssignment.gate_id == gate_id,
                GuardAssignment.membership_id == membership_id,
                GuardAssignment.revoked_at.is_(None),
                GuardAssignment.starts_at <= now,
                (GuardAssignment.ends_at.is_(None)) | (GuardAssignment.ends_at > now),
            )
        )
        return assignment_id is not None

    def get_gate_event(self, db: Session, event_id: UUID, *, for_update: bool = False) -> GateEvent | None:
        stmt = select(GateEvent).where(GateEvent.event_id == event_id)
        if for_update:
            stmt = stmt.with_for_update()
        return db.scalar(stmt)

    def get_gate_event_by_device_seq(self, db: Session, device_id: UUID, device_seq: int) -> GateEvent | None:
        return db.scalar(
            select(GateEvent).where(
                GateEvent.device_id == device_id,
                GateEvent.device_seq == device_seq,
            )
        )

    def get_accepted_event_for_visit(
        self, db: Session, society_id: UUID, visit_id: UUID, event_type: str
    ) -> GateEvent | None:
        return db.scalar(
            select(GateEvent).where(
                GateEvent.society_id == society_id,
                GateEvent.visit_id == visit_id,
                GateEvent.event_type == event_type,
                GateEvent.status == "accepted",
            )
        )

    def list_visit_events(self, db: Session, society_id: UUID, visit_id: UUID) -> list[GateEvent]:
        return list(
            db.scalars(
                select(GateEvent)
                .where(GateEvent.society_id == society_id, GateEvent.visit_id == visit_id)
                .order_by(GateEvent.received_at.asc())
            ).all()
        )

    def list_visit_reconciliations(
        self, db: Session, society_id: UUID, visit_id: UUID
    ) -> list[VisitReconciliation]:
        return list(
            db.scalars(
                select(VisitReconciliation)
                .where(
                    VisitReconciliation.society_id == society_id,
                    VisitReconciliation.visit_id == visit_id,
                )
                .order_by(VisitReconciliation.created_at.asc())
            ).all()
        )