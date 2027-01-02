from __future__ import annotations

from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.onboarding import (
    ApprovalDocument,
    ApprovalHistory,
    ApprovalIdempotencyKey,
    ApprovalRequest,
    OnboardingSelection,
    ResidentInvitation,
)
from app.models.property import Building, Unit
from app.models.society import Society


class OnboardingRepository:
    def invitation_for_redemption(self, db: Session, digest: str) -> ResidentInvitation | None:
        return db.scalar(select(ResidentInvitation).where(
            ResidentInvitation.credential_hash == digest,
        ).with_for_update())

    def lock_invitation(self, db: Session, society_id: UUID, invitation_id: UUID) -> ResidentInvitation | None:
        return db.scalar(select(ResidentInvitation).where(
            ResidentInvitation.society_id == society_id,
            ResidentInvitation.invitation_id == invitation_id,
        ).with_for_update())

    def list_invitations(self, db: Session, society_id: UUID, limit: int, offset: int):
        stmt = select(ResidentInvitation).where(ResidentInvitation.society_id == society_id)
        total = db.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = db.scalars(stmt.order_by(ResidentInvitation.created_at.desc(), ResidentInvitation.invitation_id)
                          .limit(limit).offset(offset)).all()
        return rows, total

    def invitation_unit(self, db: Session, society_id: UUID, unit_id: UUID) -> Unit | None:
        return db.scalar(select(Unit).join(
            Building, (Building.building_id == Unit.building_id) & (Building.society_id == Unit.society_id),
        ).where(Unit.society_id == society_id, Unit.unit_id == unit_id, Building.status == "ACTIVE"))

    # --- Selections ---

    def find_society_by_code(self, db: Session, code: str) -> Society | None:
        return db.scalar(
            select(Society).where(Society.registration_no == code, Society.status == "ACTIVE")
        )

    def get_selection(self, db: Session, selection_id: UUID, user_id: UUID) -> OnboardingSelection | None:
        return db.scalar(
            select(OnboardingSelection).where(
                OnboardingSelection.selection_id == selection_id,
                OnboardingSelection.user_id == user_id,
            )
        )

    def list_buildings_for_selection(
        self, db: Session, society_id: UUID, restricted_building_id: UUID | None
    ) -> list[Building]:
        stmt = select(Building).where(Building.society_id == society_id, Building.status == "ACTIVE")
        if restricted_building_id is not None:
            stmt = stmt.where(Building.building_id == restricted_building_id)
        return list(db.scalars(stmt.order_by(Building.name, Building.building_id)))

    def list_units_for_selection(
        self,
        db: Session,
        society_id: UUID,
        building_id: UUID,
        restricted_unit_id: UUID | None,
    ) -> list[Unit]:
        stmt = select(Unit).where(Unit.society_id == society_id, Unit.building_id == building_id)
        if restricted_unit_id is not None:
            stmt = stmt.where(Unit.unit_id == restricted_unit_id)
        return list(db.scalars(stmt.order_by(Unit.unit_number, Unit.unit_id)))

    # --- Approval Requests ---

    def get_request(self, db: Session, request_id: UUID, *, for_update: bool = False) -> ApprovalRequest | None:
        stmt = select(ApprovalRequest).where(ApprovalRequest.request_id == request_id)
        if for_update:
            stmt = stmt.with_for_update()
        return db.scalar(stmt)

    def find_active_duplicate(
        self,
        db: Session,
        *,
        requester_user_id: UUID,
        society_id: UUID,
        unit_id: UUID,
        request_type: str,
    ) -> ApprovalRequest | None:
        return db.scalar(
            select(ApprovalRequest).where(
                ApprovalRequest.requester_user_id == requester_user_id,
                ApprovalRequest.society_id == society_id,
                ApprovalRequest.unit_id == unit_id,
                ApprovalRequest.request_type == request_type,
                ApprovalRequest.status.notin_(["APPROVED", "REJECTED"]),
            )
        )

    def list_my_requests(
        self,
        db: Session,
        *,
        requester_user_id: UUID,
        status: str | None,
        limit: int,
        offset: int,
    ) -> tuple[list[ApprovalRequest], int]:
        base = select(ApprovalRequest).where(ApprovalRequest.requester_user_id == requester_user_id)
        if status is not None:
            base = base.where(ApprovalRequest.status == status)
        total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
        items = list(
            db.scalars(
                base.order_by(ApprovalRequest.created_at.desc(), ApprovalRequest.request_id)
                .limit(limit)
                .offset(offset)
            )
        )
        return items, total

    def list_society_queue(
        self,
        db: Session,
        *,
        society_id: UUID,
        status: str | None,
        request_type: str | None,
        limit: int,
        offset: int,
    ) -> tuple[list[tuple[ApprovalRequest, str]], int]:
        base = (
            select(ApprovalRequest, Unit.unit_number)
            .join(Unit, (Unit.unit_id == ApprovalRequest.unit_id) & (Unit.society_id == ApprovalRequest.society_id))
            .where(ApprovalRequest.society_id == society_id, ApprovalRequest.status != "DRAFT")
        )
        if status is not None:
            base = base.where(ApprovalRequest.status == status)
        if request_type is not None:
            base = base.where(ApprovalRequest.request_type == request_type)

        count_stmt = select(func.count()).select_from(base.subquery())
        total = db.scalar(count_stmt) or 0
        rows = list(
            db.execute(
                base.order_by(ApprovalRequest.submitted_at.asc(), ApprovalRequest.request_id.asc())
                .limit(limit)
                .offset(offset)
            ).all()
        )
        return [(row[0], row[1]) for row in rows], total

    # --- Documents ---

    def list_documents(self, db: Session, society_id: UUID, request_id: UUID) -> list[ApprovalDocument]:
        return list(
            db.scalars(
                select(ApprovalDocument)
                .where(ApprovalDocument.society_id == society_id, ApprovalDocument.request_id == request_id)
                .order_by(ApprovalDocument.uploaded_at.asc(), ApprovalDocument.document_id.asc())
            )
        )

    def get_document(
        self, db: Session, society_id: UUID, request_id: UUID, document_id: UUID
    ) -> ApprovalDocument | None:
        return db.scalar(
            select(ApprovalDocument).where(
                ApprovalDocument.society_id == society_id,
                ApprovalDocument.request_id == request_id,
                ApprovalDocument.document_id == document_id,
            )
        )

    # --- History ---

    def list_history(
        self, db: Session, society_id: UUID, request_id: UUID, *, applicant_only: bool
    ) -> list[ApprovalHistory]:
        stmt = select(ApprovalHistory).where(
            ApprovalHistory.society_id == society_id,
            ApprovalHistory.request_id == request_id,
        )
        if applicant_only:
            stmt = stmt.where(ApprovalHistory.is_applicant_visible.is_(True))
        return list(db.scalars(stmt.order_by(ApprovalHistory.created_at.asc(), ApprovalHistory.history_id.asc())))

    # --- Idempotency ---

    def get_idempotency_record(
        self,
        db: Session,
        *,
        actor_user_id: UUID,
        operation: str,
        target_id: str,
        idempotency_key: str,
    ) -> ApprovalIdempotencyKey | None:
        return db.scalar(
            select(ApprovalIdempotencyKey).where(
                ApprovalIdempotencyKey.actor_user_id == actor_user_id,
                ApprovalIdempotencyKey.operation == operation,
                ApprovalIdempotencyKey.target_id == target_id,
                ApprovalIdempotencyKey.idempotency_key == idempotency_key,
            )
        )