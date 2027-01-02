from __future__ import annotations

import hashlib
import json
import re
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from secrets import token_urlsafe
from typing import Any
from uuid import UUID, uuid4

import jwt
from fastapi import HTTPException, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.dependencies import TenantContext, resolve_tenant_context
from app.core.rbac import check_tenant_permission
from app.core.security import (
    ALGORITHM,
    MIN_PASSWORD_LENGTH,
    hash_password,
    normalize_email,
)
from app.models.history import Lease, OccupancyHistory, Ownership
from app.models.onboarding import (
    ApprovalDocument,
    ApprovalHistory,
    ApprovalIdempotencyKey,
    ApprovalRequest,
    OnboardingSelection,
    ResidentInvitation,
)
from app.models.person import EmergencyContact, FamilyMember, Person, Resident
from app.models.property import Building, Unit
from app.models.rbac import Role, UserRole
from app.models.society import Society
from app.models.user import SocietyMembership, User
from app.modules.audit.service import audit_service
from app.modules.occupancy.schemas import OccupancyCheckIn
from app.modules.occupancy.service import occupancy_service
from app.modules.onboarding.repository import OnboardingRepository
from app.modules.onboarding.schemas import (
    ApprovalDraftCreate,
    ApprovalDraftUpdate,
    ApprovalHistoryItem,
    ApprovalQueueItem,
    ApprovalResponse,
    ApproveRequest,
    ClarificationRequest,
    DocumentDownloadResponse,
    DocumentResponse,
    DocumentVerifyRequest,
    OnboardingRegisterRequest,
    OnboardingRegisterResponse,
    PaginatedApprovalQueue,
    PaginatedMyApprovals,
    RejectRequest,
    ResolveSocietyRequest,
    ResolveSocietyResponse,
    ResidentInvitationCreate,
    ResidentInvitationIssued,
    ResidentInvitationPage,
    ResidentInvitationResponse,
    ReviewStartRequest,
    SelectionBuildingOption,
    SelectionUnitOption,
)

ALLOWED_MEDIA_TYPES = {"application/pdf", "image/jpeg", "image/png"}
MAGIC_SIGNATURES: dict[str, tuple[bytes, ...]] = {
    "application/pdf": (b"%PDF-",),
    "image/jpeg": (b"\xff\xd8\xff",),
    "image/png": (b"\x89PNG\r\n\x1a\n",),
}
MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MB
SELECTION_TTL_MINUTES = 60
INVITATION_REFERENCE = re.compile(r"ri_[A-Za-z0-9_-]{43}")
DOWNLOAD_URL_TTL_MINUTES = 5
PRIVATE_STORAGE_ROOT = Path(__file__).resolve().parents[3] / ".private_storage" / "onboarding"

ROLE_CODE_BY_REQUEST_TYPE = {
    "OWNER": "owner_resident",
    "TENANT": "tenant",
    "OCCUPANT": "family_member",
}


class OnboardingService:
    def __init__(self, repo: OnboardingRepository | None = None) -> None:
        self.repo = repo or OnboardingRepository()

    # ------------------------------------------------------------------
    # Internal Helpers
    # ------------------------------------------------------------------

    def _payload_hash(self, payload: dict[str, Any]) -> str:
        raw = json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
        return hashlib.sha256(raw).hexdigest()

    def _check_idempotency(
        self,
        db: Session,
        *,
        actor_user_id: UUID,
        operation: str,
        target_id: str,
        idempotency_key: str | None,
        payload_hash: str,
    ) -> dict[str, Any] | None:
        if not idempotency_key:
            return None
        record = self.repo.get_idempotency_record(
            db,
            actor_user_id=actor_user_id,
            operation=operation,
            target_id=target_id,
            idempotency_key=idempotency_key,
        )
        if record is None:
            return None
        if record.request_hash != payload_hash:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Idempotency-Key reused with a different request payload.",
            )
        return record.response_body

    def _save_idempotency(
        self,
        db: Session,
        *,
        actor_user_id: UUID,
        operation: str,
        target_id: str,
        idempotency_key: str | None,
        payload_hash: str,
        status_code: int,
        response_body: dict[str, Any],
    ) -> None:
        if not idempotency_key:
            return
        db.add(
            ApprovalIdempotencyKey(
                actor_user_id=actor_user_id,
                operation=operation,
                target_id=target_id,
                idempotency_key=idempotency_key,
                request_hash=payload_hash,
                response_status_code=status_code,
                response_body=response_body,
            )
        )

    def _commit_with_idempotency(
        self,
        db: Session,
        *,
        actor_user_id: UUID,
        operation: str,
        target_id: str,
        idempotency_key: str | None,
        payload_hash: str,
        resp: ApprovalResponse,
    ) -> ApprovalResponse:
        try:
            db.commit()
            return resp
        except IntegrityError as exc:
            db.rollback()
            if idempotency_key:
                cached = self._check_idempotency(
                    db,
                    actor_user_id=actor_user_id,
                    operation=operation,
                    target_id=target_id,
                    idempotency_key=idempotency_key,
                    payload_hash=payload_hash,
                )
                if cached is not None:
                    return ApprovalResponse.model_validate(cached)
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Concurrent state conflict while processing request.",
            ) from exc

    def _record_history(
        self,
        db: Session,
        *,
        req: ApprovalRequest,
        actor_user_id: UUID,
        action: str,
        from_status: str | None,
        to_status: str,
        reason: str | None = None,
        metadata: dict[str, Any] | None = None,
        is_applicant_visible: bool = True,
    ) -> None:
        db.add(
            ApprovalHistory(
                society_id=req.society_id,
                request_id=req.request_id,
                actor_user_id=actor_user_id,
                action=action,
                from_status=from_status,
                to_status=to_status,
                submission_version=req.submission_version,
                reason=reason,
                metadata_json=metadata or {},
                is_applicant_visible=is_applicant_visible,
            )
        )

    def _require_reviewer(
        self,
        db: Session,
        user: User,
        req: ApprovalRequest,
        *permission_codes: str,
        forbid_self: bool = True,
    ) -> TenantContext:
        if req.status == "DRAFT":
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Approval request not found.",
            )
        if forbid_self and req.requester_user_id == user.user_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Reviewers cannot review, verify, or decide their own application.",
            )
        tenant = resolve_tenant_context(db, user, req.society_id)
        check_tenant_permission(db, tenant, *permission_codes)
        return tenant

    def _authorize_read_access(
        self, db: Session, user: User, req: ApprovalRequest, *reviewer_permissions: str
    ) -> bool:
        """Return True if caller is the applicant, False if authorized reviewer."""
        if req.requester_user_id == user.user_id:
            return True
        if req.status == "DRAFT":
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Approval request not found.",
            )
        try:
            tenant = resolve_tenant_context(db, user, req.society_id)
            check_tenant_permission(db, tenant, *reviewer_permissions)
            return False
        except HTTPException:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Approval request not found.",
            )

    def _extract_relationship_payload(
        self,
        request_type: str,
        ownership: Any,
        lease: Any,
        occupant: Any,
    ) -> dict[str, Any]:
        provided = {
            "OWNER": ownership,
            "TENANT": lease,
            "OCCUPANT": occupant,
        }
        for key, val in provided.items():
            if key != request_type and val is not None:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"Only the {request_type.lower()} relationship object is allowed for {request_type} requests.",
                )
        chosen = provided[request_type]
        return chosen.model_dump(mode="json") if chosen is not None else {}

    def _validate_selection_and_unit(
        self, db: Session, user: User, selection_id: UUID, society_id: UUID, unit_id: UUID
    ) -> tuple[OnboardingSelection, Unit]:
        selection = self.repo.get_selection(db, selection_id, user.user_id)
        if selection is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Selection not found.")
        if selection.expires_at <= datetime.now(UTC):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Property selection has expired.")
        if selection.society_id != society_id:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Society does not match selection.")

        unit = db.scalar(select(Unit).where(Unit.unit_id == unit_id, Unit.society_id == society_id))
        if unit is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unit not found in selected society.")
        if selection.restricted_building_id and unit.building_id != selection.restricted_building_id:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Unit is outside the invited building.")
        if selection.restricted_unit_id and unit.unit_id != selection.restricted_unit_id:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Unit does not match the invitation.")
        return selection, unit

    def _validate_unit_reference(self, db: Session, req: ApprovalRequest) -> None:
        rel = req.relationship_data or {}
        if req.request_type == "TENANT":
            ref = (rel.get("owner_reference") or "").strip()
            owner_match = db.scalar(
                select(Ownership)
                .join(Person, Person.person_id == Ownership.person_id)
                .where(
                    Ownership.society_id == req.society_id,
                    Ownership.unit_id == req.unit_id,
                    Ownership.status == "ACTIVE",
                    (Person.email == ref.lower())
                    | (Person.mobile == ref)
                    | (Person.full_name.ilike(ref)),
                )
            )
            if owner_match is None:
                try:
                    ref_uuid = UUID(ref)
                    owner_match = db.scalar(
                        select(Ownership).where(
                            Ownership.society_id == req.society_id,
                            Ownership.unit_id == req.unit_id,
                            Ownership.person_id == ref_uuid,
                            Ownership.status == "ACTIVE",
                        )
                    )
                except ValueError:
                    pass
            if owner_match is None:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="Referenced owner does not hold an active ownership for the selected unit.",
                )

        elif req.request_type == "OCCUPANT":
            ref = (rel.get("host_reference") or "").strip()
            host_match = db.scalar(
                select(Resident)
                .join(Person, Person.person_id == Resident.person_id)
                .where(
                    Resident.society_id == req.society_id,
                    Resident.unit_id == req.unit_id,
                    Resident.status == "ACTIVE",
                    (Person.email == ref.lower())
                    | (Person.mobile == ref)
                    | (Person.full_name.ilike(ref)),
                )
            )
            if host_match is None:
                try:
                    ref_uuid = UUID(ref)
                    host_match = db.scalar(
                        select(Resident).where(
                            Resident.society_id == req.society_id,
                            Resident.unit_id == req.unit_id,
                            Resident.person_id == ref_uuid,
                            Resident.status == "ACTIVE",
                        )
                    )
                except ValueError:
                    pass
            if host_match is None:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="Referenced host is not an active resident of the selected unit.",
                )

    def _validate_ready_for_submission(self, db: Session, req: ApprovalRequest) -> None:
        profile = req.profile_data or {}
        if not (profile.get("first_name") and profile.get("last_name") and profile.get("mobile")):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Profile first_name, last_name, and mobile are required before submission.",
            )
        if req.occupancy_requested and req.move_in_date is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="move_in_date is required when occupancy_requested is true.",
            )
        consent = req.consent_data or {}
        if not (consent.get("identity_verification") is True and consent.get("document_review") is True):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Both identity_verification and document_review consents are required.",
            )

        rel = req.relationship_data or {}
        if req.request_type == "OWNER":
            if not (rel.get("start_date") and rel.get("share_percentage")):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="Ownership start_date and share_percentage are required.",
                )
        elif req.request_type == "TENANT":
            if not (rel.get("owner_reference") and rel.get("lease_start")):
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="Lease owner_reference and lease_start are required.",
                )
        elif req.request_type == "OCCUPANT" and not (
            rel.get("host_reference") and rel.get("relationship")
        ):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Occupant host_reference and relationship are required.",
            )

        docs = self.repo.list_documents(db, req.society_id, req.request_id)
        if not docs:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="At least one supporting document must be uploaded before submission.",
            )
        self._validate_unit_reference(db, req)

    def _detect_identity_match(self, db: Session, user: User, profile: dict[str, Any]) -> bool:
        mobile = (profile.get("mobile") or "").strip()
        if not mobile:
            return False
        other_person = db.scalar(
            select(Person).where(Person.mobile == mobile, Person.person_id != user.person_id)
        )
        return other_person is not None

    def _to_response(self, req: ApprovalRequest, *, is_applicant: bool) -> ApprovalResponse:
        resp = ApprovalResponse.model_validate(req)
        if is_applicant:
            resp.identity_match_flagged = None
        return resp

    # ------------------------------------------------------------------
    # Onboarding: Registration & Property Selection
    # ------------------------------------------------------------------

    def register_applicant(self, db: Session, data: OnboardingRegisterRequest) -> OnboardingRegisterResponse:
        if len(data.password) < MIN_PASSWORD_LENGTH:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Password must be at least {MIN_PASSWORD_LENGTH} characters long.",
            )
        normalized_email = normalize_email(data.email)
        existing_user = db.scalar(select(User).where(User.email == normalized_email))
        if existing_user is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An account with this email already exists.",
            )

        person = Person(
            full_name=f"{data.first_name.strip()} {data.last_name.strip()}",
            email=normalized_email,
            mobile=data.mobile.strip(),
            status="ACTIVE",
        )
        db.add(person)
        db.flush()

        user = User(
            person_id=person.person_id,
            email=normalized_email,
            password_hash=hash_password(data.password),
            is_active=True,
            is_super_admin=False,
        )
        db.add(user)
        db.flush()

        audit_service.record(
            db,
            action="ONBOARDING_APPLICANT_REGISTERED",
            entity_type="user",
            entity_id=user.user_id,
            actor_user_id=user.user_id,
            after_data={"email": normalized_email},
        )
        db.commit()
        return OnboardingRegisterResponse(user_id=user.user_id)

    @staticmethod
    def _invitation_response(row: ResidentInvitation, now: datetime) -> ResidentInvitationResponse:
        state = (
            "REDEEMED" if row.redeemed_at is not None else
            "REVOKED" if row.revoked_at is not None else
            "EXPIRED" if row.expires_at <= now else "ACTIVE"
        )
        return ResidentInvitationResponse(
            invitation_id=row.invitation_id,
            society_id=row.society_id,
            unit_id=row.unit_id,
            issued_by_user_id=row.issued_by_user_id,
            created_at=row.created_at,
            expires_at=row.expires_at,
            redeemed_at=row.redeemed_at,
            revoked_at=row.revoked_at,
            status=state,
        )

    @staticmethod
    def _require_invitation_society(db: Session, society_id: UUID) -> None:
        society = db.get(Society, society_id)
        if society is None or society.status != "ACTIVE":
            raise HTTPException(404, "Active society not found.")

    def issue_invitation(
        self, db: Session, tenant: TenantContext, data: ResidentInvitationCreate,
    ) -> ResidentInvitationIssued:
        self._require_invitation_society(db, tenant.society_id)
        if data.unit_id is not None and self.repo.invitation_unit(db, tenant.society_id, data.unit_id) is None:
            raise HTTPException(404, "Unit not available in this society.")
        now = db.execute(select(func.clock_timestamp())).scalar_one()
        credential = "ri_" + token_urlsafe(32)
        row = ResidentInvitation(
            society_id=tenant.society_id,
            unit_id=data.unit_id,
            issued_by_user_id=tenant.user_id,
            credential_hash=hashlib.sha256(credential.encode("ascii")).hexdigest(),
            created_at=now,
            expires_at=now + timedelta(hours=data.expires_in_hours),
        )
        db.add(row)
        db.flush()
        audit_service.record(
            db, action="RESIDENT_INVITATION_ISSUED", entity_type="resident_invitation",
            entity_id=row.invitation_id, actor_user_id=tenant.user_id, society_id=row.society_id,
        )
        result = ResidentInvitationIssued(
            **self._invitation_response(row, now).model_dump(), invitation_reference=credential,
        )
        db.commit()
        return result

    def list_invitations(
        self, db: Session, tenant: TenantContext, limit: int, offset: int,
    ) -> ResidentInvitationPage:
        self._require_invitation_society(db, tenant.society_id)
        rows, total = self.repo.list_invitations(db, tenant.society_id, limit, offset)
        now = db.execute(select(func.clock_timestamp())).scalar_one()
        return ResidentInvitationPage(
            items=[self._invitation_response(row, now) for row in rows], total=total, limit=limit, offset=offset,
        )

    def revoke_invitation(
        self, db: Session, tenant: TenantContext, invitation_id: UUID,
    ) -> ResidentInvitationResponse:
        self._require_invitation_society(db, tenant.society_id)
        row = self.repo.lock_invitation(db, tenant.society_id, invitation_id)
        if row is None:
            raise HTTPException(404, "Invitation not found.")
        now = db.execute(select(func.clock_timestamp())).scalar_one()
        if row.redeemed_at is not None or (row.revoked_at is None and row.expires_at <= now):
            raise HTTPException(409, "Only active invitations can be revoked.")
        if row.revoked_at is None:
            row.revoked_at = now
            audit_service.record(
                db, action="RESIDENT_INVITATION_REVOKED", entity_type="resident_invitation",
                entity_id=row.invitation_id, actor_user_id=tenant.user_id, society_id=row.society_id,
            )
        result = self._invitation_response(row, now)
        db.commit()
        return result

    def _lock_redeemable_invitation(
        self, db: Session, reference: str,
    ) -> tuple[ResidentInvitation, Society, Unit | None, datetime]:
        unavailable = HTTPException(404, "Invitation unavailable.")
        if INVITATION_REFERENCE.fullmatch(reference) is None:
            raise unavailable
        digest = hashlib.sha256(reference.encode("ascii")).hexdigest()
        row = self.repo.invitation_for_redemption(db, digest)
        now = db.execute(select(func.clock_timestamp())).scalar_one()
        if row is None or row.revoked_at is not None or row.redeemed_at is not None or row.expires_at <= now:
            raise unavailable
        society = db.get(Society, row.society_id)
        if society is None or society.status != "ACTIVE":
            raise unavailable
        unit = None
        if row.unit_id is not None:
            unit = self.repo.invitation_unit(db, row.society_id, row.unit_id)
            if unit is None:
                raise unavailable
        return row, society, unit, now

    def resolve_society(
        self, db: Session, user: User, data: ResolveSocietyRequest
    ) -> ResolveSocietyResponse:
        invitation = unit = None
        if data.invitation_reference is not None:
            invitation, society, unit, now = self._lock_redeemable_invitation(
                db, data.invitation_reference.get_secret_value(),
            )
        else:
            society = self.repo.find_society_by_code(db, (data.society_code or "").strip())
            if society is None:
                raise HTTPException(404, "Society not found.")
            now = datetime.now(UTC)

        selection = OnboardingSelection(
            user_id=user.user_id,
            society_id=society.society_id,
            restricted_building_id=unit.building_id if unit is not None else None,
            restricted_unit_id=unit.unit_id if unit is not None else None,
            expires_at=now + timedelta(minutes=SELECTION_TTL_MINUTES),
        )
        db.add(selection)
        db.flush()
        if invitation is not None:
            invitation.selection_id = selection.selection_id
            invitation.redeemed_at = now
            audit_service.record(
                db, action="RESIDENT_INVITATION_REDEEMED", entity_type="resident_invitation",
                entity_id=invitation.invitation_id, actor_user_id=user.user_id, society_id=society.society_id,
            )
        result = ResolveSocietyResponse(
            selection_id=selection.selection_id,
            society_id=society.society_id,
            society_name=society.name,
            expires_at=selection.expires_at,
        )
        db.commit()
        return result

    def list_selection_buildings(
        self, db: Session, user: User, selection_id: UUID
    ) -> list[SelectionBuildingOption]:
        selection = self.repo.get_selection(db, selection_id, user.user_id)
        if selection is None or selection.expires_at <= datetime.now(UTC):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Selection not found or expired.")
        buildings = self.repo.list_buildings_for_selection(
            db, selection.society_id, selection.restricted_building_id
        )
        return [SelectionBuildingOption(building_id=b.building_id, name=b.name) for b in buildings]

    def list_selection_units(
        self, db: Session, user: User, selection_id: UUID, building_id: UUID
    ) -> list[SelectionUnitOption]:
        selection = self.repo.get_selection(db, selection_id, user.user_id)
        if selection is None or selection.expires_at <= datetime.now(UTC):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Selection not found or expired.")
        if selection.restricted_building_id and selection.restricted_building_id != building_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Building not found in selection.")
        building = db.scalar(
            select(Building).where(Building.building_id == building_id, Building.society_id == selection.society_id)
        )
        if building is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Building not found.")
        units = self.repo.list_units_for_selection(
            db, selection.society_id, building_id, selection.restricted_unit_id
        )
        return [SelectionUnitOption(unit_id=u.unit_id, unit_number=u.unit_number) for u in units]

    # ------------------------------------------------------------------
    # Applicant Approval Lifecycle
    # ------------------------------------------------------------------

    def create_draft(
        self,
        db: Session,
        user: User,
        data: ApprovalDraftCreate,
        idempotency_key: str | None = None,
    ) -> ApprovalResponse:
        target_id = f"{data.society_id}:{data.unit_id}:{data.request_type}"
        payload_hash = self._payload_hash(data.model_dump(mode="json"))
        cached = self._check_idempotency(
            db,
            actor_user_id=user.user_id,
            operation="CREATE_DRAFT",
            target_id=target_id,
            idempotency_key=idempotency_key,
            payload_hash=payload_hash,
        )
        if cached is not None:
            return ApprovalResponse.model_validate(cached)

        self._validate_selection_and_unit(db, user, data.selection_id, data.society_id, data.unit_id)

        duplicate = self.repo.find_active_duplicate(
            db,
            requester_user_id=user.user_id,
            society_id=data.society_id,
            unit_id=data.unit_id,
            request_type=data.request_type,
        )
        if duplicate is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An onboarding request already exists for this unit and request type.",
            )

        rel_data = self._extract_relationship_payload(
            data.request_type, data.ownership, data.lease, data.occupant
        )
        profile_data = data.profile.model_dump(mode="json") if data.profile else {}
        consent_data = (
            {
                **data.consent.model_dump(mode="json"),
                "recorded_at": datetime.now(UTC).isoformat(),
                "actor_user_id": str(user.user_id),
            }
            if data.consent
            else {}
        )

        req = ApprovalRequest(
            society_id=data.society_id,
            unit_id=data.unit_id,
            selection_id=data.selection_id,
            requester_user_id=user.user_id,
            request_type=data.request_type,
            status="DRAFT",
            submission_version=1,
            profile_data=profile_data,
            occupancy_requested=data.occupancy_requested,
            move_in_date=data.move_in_date,
            relationship_data=rel_data,
            family_members_data=[m.model_dump(mode="json") for m in data.family_members],
            emergency_contacts_data=[c.model_dump(mode="json") for c in data.emergency_contacts],
            consent_data=consent_data,
            identity_match_flagged=self._detect_identity_match(db, user, profile_data),
        )
        db.add(req)
        try:
            db.flush()
        except IntegrityError:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An onboarding request already exists for this unit and request type.",
            )

        self._record_history(
            db,
            req=req,
            actor_user_id=user.user_id,
            action="DRAFT_CREATED",
            from_status=None,
            to_status="DRAFT",
        )
        audit_service.record(
            db,
            action="APPROVAL_DRAFT_CREATED",
            entity_type="approval_request",
            entity_id=req.request_id,
            actor_user_id=user.user_id,
            society_id=req.society_id,
            after_data={"request_type": req.request_type, "unit_id": str(req.unit_id), "status": "DRAFT"},
        )
        resp = self._to_response(req, is_applicant=True)
        self._save_idempotency(
            db,
            actor_user_id=user.user_id,
            operation="CREATE_DRAFT",
            target_id=target_id,
            idempotency_key=idempotency_key,
            payload_hash=payload_hash,
            status_code=201,
            response_body=resp.model_dump(mode="json"),
        )
        return self._commit_with_idempotency(
            db,
            actor_user_id=user.user_id,
            operation="CREATE_DRAFT",
            target_id=target_id,
            idempotency_key=idempotency_key,
            payload_hash=payload_hash,
            resp=resp,
        )

    def list_my_requests(
        self, db: Session, user: User, status_filter: str | None, limit: int, offset: int
    ) -> PaginatedMyApprovals:
        items, total = self.repo.list_my_requests(
            db, requester_user_id=user.user_id, status=status_filter, limit=limit, offset=offset
        )
        return PaginatedMyApprovals(
            items=[self._to_response(r, is_applicant=True) for r in items],
            total=total,
            limit=limit,
            offset=offset,
        )

    def get_request_detail(self, db: Session, user: User, request_id: UUID) -> ApprovalResponse:
        req = self.repo.get_request(db, request_id)
        if req is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval request not found.")
        is_applicant = self._authorize_read_access(db, user, req, "approval:read")
        return self._to_response(req, is_applicant=is_applicant)

    def update_draft(
        self, db: Session, user: User, request_id: UUID, data: ApprovalDraftUpdate
    ) -> ApprovalResponse:
        req = self.repo.get_request(db, request_id, for_update=True)
        if req is None or req.requester_user_id != user.user_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval request not found.")
        if req.status not in ("DRAFT", "CLARIFICATION_REQUIRED", "REJECTED"):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Only draft, clarification-required, or rejected applications can be edited.",
            )

        if data.profile is not None:
            req.profile_data = data.profile.model_dump(mode="json")
            req.identity_match_flagged = self._detect_identity_match(db, user, req.profile_data)
        if data.occupancy_requested is not None:
            req.occupancy_requested = data.occupancy_requested
        if data.move_in_date is not None:
            req.move_in_date = data.move_in_date
        if any(x is not None for x in (data.ownership, data.lease, data.occupant)):
            req.relationship_data = self._extract_relationship_payload(
                req.request_type, data.ownership, data.lease, data.occupant
            )
        if data.family_members is not None:
            req.family_members_data = [m.model_dump(mode="json") for m in data.family_members]
        if data.emergency_contacts is not None:
            req.emergency_contacts_data = [c.model_dump(mode="json") for c in data.emergency_contacts]
        if data.consent is not None:
            req.consent_data = {
                **data.consent.model_dump(mode="json"),
                "recorded_at": datetime.now(UTC).isoformat(),
                "actor_user_id": str(user.user_id),
            }

        audit_service.record(
            db,
            action="APPROVAL_DRAFT_UPDATED",
            entity_type="approval_request",
            entity_id=req.request_id,
            actor_user_id=user.user_id,
            society_id=req.society_id,
            after_data={"status": req.status, "submission_version": req.submission_version},
        )
        db.commit()
        db.refresh(req)
        return self._to_response(req, is_applicant=True)

    def submit_request(
        self, db: Session, user: User, request_id: UUID, idempotency_key: str | None = None
    ) -> ApprovalResponse:
        payload_hash = self._payload_hash({"request_id": str(request_id), "op": "SUBMIT"})
        cached = self._check_idempotency(
            db,
            actor_user_id=user.user_id,
            operation="SUBMIT",
            target_id=str(request_id),
            idempotency_key=idempotency_key,
            payload_hash=payload_hash,
        )
        if cached is not None:
            return ApprovalResponse.model_validate(cached)

        req = self.repo.get_request(db, request_id, for_update=True)
        if req is None or req.requester_user_id != user.user_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval request not found.")
        if req.status != "DRAFT":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Only DRAFT applications can be submitted.",
            )

        self._validate_ready_for_submission(db, req)

        prev_status = req.status
        req.status = "SUBMITTED"
        req.submitted_at = datetime.now(UTC)
        req.submitted_snapshot = {
            "submission_version": req.submission_version,
            "profile_data": req.profile_data,
            "occupancy_requested": req.occupancy_requested,
            "move_in_date": req.move_in_date.isoformat() if req.move_in_date else None,
            "relationship_data": req.relationship_data,
            "family_members_data": req.family_members_data,
            "emergency_contacts_data": req.emergency_contacts_data,
            "consent_data": req.consent_data,
        }

        self._record_history(
            db,
            req=req,
            actor_user_id=user.user_id,
            action="SUBMITTED",
            from_status=prev_status,
            to_status="SUBMITTED",
        )
        audit_service.record(
            db,
            action="APPROVAL_SUBMITTED",
            entity_type="approval_request",
            entity_id=req.request_id,
            actor_user_id=user.user_id,
            society_id=req.society_id,
            before_data={"status": prev_status},
            after_data={"status": "SUBMITTED", "submission_version": req.submission_version},
        )
        resp = self._to_response(req, is_applicant=True)
        self._save_idempotency(
            db,
            actor_user_id=user.user_id,
            operation="SUBMIT",
            target_id=str(request_id),
            idempotency_key=idempotency_key,
            payload_hash=payload_hash,
            status_code=200,
            response_body=resp.model_dump(mode="json"),
        )
        return self._commit_with_idempotency(
            db,
            actor_user_id=user.user_id,
            operation="SUBMIT",
            target_id=str(request_id),
            idempotency_key=idempotency_key,
            payload_hash=payload_hash,
            resp=resp,
        )

    def resubmit_request(
        self, db: Session, user: User, request_id: UUID, idempotency_key: str | None = None
    ) -> ApprovalResponse:
        payload_hash = self._payload_hash({"request_id": str(request_id), "op": "RESUBMIT"})
        cached = self._check_idempotency(
            db,
            actor_user_id=user.user_id,
            operation="RESUBMIT",
            target_id=str(request_id),
            idempotency_key=idempotency_key,
            payload_hash=payload_hash,
        )
        if cached is not None:
            return ApprovalResponse.model_validate(cached)

        req = self.repo.get_request(db, request_id, for_update=True)
        if req is None or req.requester_user_id != user.user_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval request not found.")
        if req.status not in ("CLARIFICATION_REQUIRED", "REJECTED"):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Only CLARIFICATION_REQUIRED or REJECTED applications can be resubmitted.",
            )

        self._validate_ready_for_submission(db, req)

        prev_snapshot = req.submitted_snapshot or {}
        previous_profile = prev_snapshot.get("profile_data") or {}
        current_profile = req.profile_data or {}
        profile_changed = previous_profile != current_profile
        name_changed = any(
            previous_profile.get(field) != current_profile.get(field)
            for field in ("first_name", "last_name")
        )
        rel_changed = (
            prev_snapshot.get("relationship_data") != req.relationship_data
            or prev_snapshot.get("occupancy_requested") != req.occupancy_requested
            or prev_snapshot.get("move_in_date")
            != (req.move_in_date.isoformat() if req.move_in_date else None)
        )

        invalidated_types: set[str] = set()
        if profile_changed:
            invalidated_types.update({"IDENTITY_PROOF", "SUPPORTING_DOCUMENT"})
        if name_changed:
            invalidated_types.add("OWNERSHIP_PROOF")
        if rel_changed:
            invalidated_types.update(
                {
                    "OWNERSHIP_PROOF",
                    "RENTAL_AGREEMENT",
                    "OCCUPANCY_AUTHORIZATION",
                    "RELATIONSHIP_PROOF",
                    "SUPPORTING_DOCUMENT",
                }
            )

        if invalidated_types:
            docs = self.repo.list_documents(db, req.society_id, req.request_id)
            for doc in docs:
                if doc.document_type in invalidated_types and doc.verification_status == "VERIFIED":
                    doc.verification_status = "PENDING"
                    doc.verified_by_user_id = None
                    doc.verified_at = None
                    doc.verification_remarks = "Invalidated due to application changes on resubmission."

        prev_status = req.status
        req.submission_version += 1
        req.status = "RESUBMITTED"
        req.submitted_at = datetime.now(UTC)
        req.requested_corrections = None
        req.submitted_snapshot = {
            "submission_version": req.submission_version,
            "profile_data": req.profile_data,
            "occupancy_requested": req.occupancy_requested,
            "move_in_date": req.move_in_date.isoformat() if req.move_in_date else None,
            "relationship_data": req.relationship_data,
            "family_members_data": req.family_members_data,
            "emergency_contacts_data": req.emergency_contacts_data,
            "consent_data": req.consent_data,
        }

        self._record_history(
            db,
            req=req,
            actor_user_id=user.user_id,
            action="RESUBMITTED",
            from_status=prev_status,
            to_status="RESUBMITTED",
        )
        audit_service.record(
            db,
            action="APPROVAL_RESUBMITTED",
            entity_type="approval_request",
            entity_id=req.request_id,
            actor_user_id=user.user_id,
            society_id=req.society_id,
            before_data={"status": prev_status},
            after_data={"status": "RESUBMITTED", "submission_version": req.submission_version},
        )
        resp = self._to_response(req, is_applicant=True)
        self._save_idempotency(
            db,
            actor_user_id=user.user_id,
            operation="RESUBMIT",
            target_id=str(request_id),
            idempotency_key=idempotency_key,
            payload_hash=payload_hash,
            status_code=200,
            response_body=resp.model_dump(mode="json"),
        )
        return self._commit_with_idempotency(
            db,
            actor_user_id=user.user_id,
            operation="RESUBMIT",
            target_id=str(request_id),
            idempotency_key=idempotency_key,
            payload_hash=payload_hash,
            resp=resp,
        )

    def get_history(self, db: Session, user: User, request_id: UUID) -> list[ApprovalHistoryItem]:
        req = self.repo.get_request(db, request_id)
        if req is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval request not found.")
        is_applicant = self._authorize_read_access(db, user, req, "approval:read")
        rows = self.repo.list_history(db, req.society_id, req.request_id, applicant_only=is_applicant)
        return [
            ApprovalHistoryItem(
                action=h.action,
                status=h.to_status,
                submission_version=h.submission_version,
                reason=h.reason,
                created_at=h.created_at,
            )
            for h in rows
        ]

    # ------------------------------------------------------------------
    # Reviewer Queue & Decisions
    # ------------------------------------------------------------------

    def list_society_queue(
        self,
        db: Session,
        tenant: TenantContext,
        status_filter: str | None,
        request_type: str | None,
        limit: int,
        offset: int,
    ) -> PaginatedApprovalQueue:
        if status_filter == "DRAFT":
            return PaginatedApprovalQueue(items=[], total=0, limit=limit, offset=offset)
        rows, total = self.repo.list_society_queue(
            db,
            society_id=tenant.society_id,
            status=status_filter,
            request_type=request_type,
            limit=limit,
            offset=offset,
        )
        items = []
        for req, unit_number in rows:
            if req.status == "DRAFT":
                continue
            profile = req.profile_data or {}
            name = f"{profile.get('first_name', '')} {profile.get('last_name', '')}".strip() or "Applicant"
            items.append(
                ApprovalQueueItem(
                    request_id=req.request_id,
                    applicant_name=name,
                    request_type=req.request_type,
                    unit_number=unit_number,
                    status=req.status,
                    submission_version=req.submission_version,
                    submitted_at=req.submitted_at,
                )
            )
        return PaginatedApprovalQueue(items=items, total=total, limit=limit, offset=offset)

    def start_review(
        self,
        db: Session,
        user: User,
        request_id: UUID,
        data: ReviewStartRequest,
        idempotency_key: str | None = None,
    ) -> ApprovalResponse:
        req = self.repo.get_request(db, request_id, for_update=True)
        if req is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval request not found.")
        self._require_reviewer(db, user, req, "approval:read", "approval:review")

        payload_hash = self._payload_hash(data.model_dump(mode="json"))
        cached = self._check_idempotency(
            db,
            actor_user_id=user.user_id,
            operation="START_REVIEW",
            target_id=str(request_id),
            idempotency_key=idempotency_key,
            payload_hash=payload_hash,
        )
        if cached is not None:
            return ApprovalResponse.model_validate(cached)

        if req.submission_version != data.submission_version:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Stale submission_version.")
        if req.status not in ("SUBMITTED", "RESUBMITTED"):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Only SUBMITTED or RESUBMITTED applications can enter review.",
            )

        prev_status = req.status
        req.status = "UNDER_REVIEW"
        req.reviewer_user_id = user.user_id

        self._record_history(
            db,
            req=req,
            actor_user_id=user.user_id,
            action="REVIEW_STARTED",
            from_status=prev_status,
            to_status="UNDER_REVIEW",
        )
        audit_service.record(
            db,
            action="APPROVAL_REVIEW_STARTED",
            entity_type="approval_request",
            entity_id=req.request_id,
            actor_user_id=user.user_id,
            society_id=req.society_id,
            before_data={"status": prev_status},
            after_data={"status": "UNDER_REVIEW", "submission_version": req.submission_version},
        )
        resp = self._to_response(req, is_applicant=False)
        self._save_idempotency(
            db,
            actor_user_id=user.user_id,
            operation="START_REVIEW",
            target_id=str(request_id),
            idempotency_key=idempotency_key,
            payload_hash=payload_hash,
            status_code=200,
            response_body=resp.model_dump(mode="json"),
        )
        return self._commit_with_idempotency(
            db,
            actor_user_id=user.user_id,
            operation="START_REVIEW",
            target_id=str(request_id),
            idempotency_key=idempotency_key,
            payload_hash=payload_hash,
            resp=resp,
        )

    def request_clarification(
        self,
        db: Session,
        user: User,
        request_id: UUID,
        data: ClarificationRequest,
        idempotency_key: str | None = None,
    ) -> ApprovalResponse:
        req = self.repo.get_request(db, request_id, for_update=True)
        if req is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval request not found.")
        self._require_reviewer(db, user, req, "approval:read", "approval:review")

        payload_hash = self._payload_hash(data.model_dump(mode="json"))
        cached = self._check_idempotency(
            db,
            actor_user_id=user.user_id,
            operation="CLARIFICATION",
            target_id=str(request_id),
            idempotency_key=idempotency_key,
            payload_hash=payload_hash,
        )
        if cached is not None:
            return ApprovalResponse.model_validate(cached)

        if req.submission_version != data.submission_version:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Stale submission_version.")
        if req.status != "UNDER_REVIEW":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Clarification can only be requested while UNDER_REVIEW.",
            )

        prev_status = req.status
        req.status = "CLARIFICATION_REQUIRED"
        req.reviewer_user_id = user.user_id
        req.review_remarks = data.reason.strip()
        req.requested_corrections = data.requested_corrections
        req.reviewed_at = datetime.now(UTC)

        self._record_history(
            db,
            req=req,
            actor_user_id=user.user_id,
            action="CLARIFICATION_REQUESTED",
            from_status=prev_status,
            to_status="CLARIFICATION_REQUIRED",
            reason=req.review_remarks,
            metadata={"requested_corrections": data.requested_corrections},
        )
        audit_service.record(
            db,
            action="APPROVAL_CLARIFICATION_REQUESTED",
            entity_type="approval_request",
            entity_id=req.request_id,
            actor_user_id=user.user_id,
            society_id=req.society_id,
            before_data={"status": prev_status},
            after_data={"status": "CLARIFICATION_REQUIRED", "requested_corrections": data.requested_corrections},
        )
        resp = self._to_response(req, is_applicant=False)
        self._save_idempotency(
            db,
            actor_user_id=user.user_id,
            operation="CLARIFICATION",
            target_id=str(request_id),
            idempotency_key=idempotency_key,
            payload_hash=payload_hash,
            status_code=200,
            response_body=resp.model_dump(mode="json"),
        )
        return self._commit_with_idempotency(
            db,
            actor_user_id=user.user_id,
            operation="CLARIFICATION",
            target_id=str(request_id),
            idempotency_key=idempotency_key,
            payload_hash=payload_hash,
            resp=resp,
        )

    def reject_request(
        self,
        db: Session,
        user: User,
        request_id: UUID,
        data: RejectRequest,
        idempotency_key: str | None = None,
    ) -> ApprovalResponse:
        req = self.repo.get_request(db, request_id, for_update=True)
        if req is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval request not found.")
        self._require_reviewer(db, user, req, "approval:read", "approval:decide")

        payload_hash = self._payload_hash(data.model_dump(mode="json"))
        cached = self._check_idempotency(
            db,
            actor_user_id=user.user_id,
            operation="REJECT",
            target_id=str(request_id),
            idempotency_key=idempotency_key,
            payload_hash=payload_hash,
        )
        if cached is not None:
            return ApprovalResponse.model_validate(cached)

        if req.submission_version != data.submission_version:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Stale submission_version.")
        if req.status != "UNDER_REVIEW":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Only UNDER_REVIEW applications can be rejected.",
            )

        prev_status = req.status
        req.status = "REJECTED"
        req.reviewer_user_id = user.user_id
        req.review_remarks = data.reason.strip()
        req.reviewed_at = datetime.now(UTC)

        self._record_history(
            db,
            req=req,
            actor_user_id=user.user_id,
            action="REJECTED",
            from_status=prev_status,
            to_status="REJECTED",
            reason=req.review_remarks,
        )
        audit_service.record(
            db,
            action="APPROVAL_REJECTED",
            entity_type="approval_request",
            entity_id=req.request_id,
            actor_user_id=user.user_id,
            society_id=req.society_id,
            before_data={"status": prev_status},
            after_data={"status": "REJECTED"},
        )
        resp = self._to_response(req, is_applicant=False)
        self._save_idempotency(
            db,
            actor_user_id=user.user_id,
            operation="REJECT",
            target_id=str(request_id),
            idempotency_key=idempotency_key,
            payload_hash=payload_hash,
            status_code=200,
            response_body=resp.model_dump(mode="json"),
        )
        return self._commit_with_idempotency(
            db,
            actor_user_id=user.user_id,
            operation="REJECT",
            target_id=str(request_id),
            idempotency_key=idempotency_key,
            payload_hash=payload_hash,
            resp=resp,
        )

    def approve_request(
        self,
        db: Session,
        user: User,
        request_id: UUID,
        data: ApproveRequest,
        idempotency_key: str | None = None,
    ) -> ApprovalResponse:
        req = self.repo.get_request(db, request_id, for_update=True)
        if req is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval request not found.")
        self._require_reviewer(db, user, req, "approval:read", "approval:decide")

        payload_hash = self._payload_hash(data.model_dump(mode="json"))
        cached = self._check_idempotency(
            db,
            actor_user_id=user.user_id,
            operation="APPROVE",
            target_id=str(request_id),
            idempotency_key=idempotency_key,
            payload_hash=payload_hash,
        )
        if cached is not None:
            return ApprovalResponse.model_validate(cached)

        if req.submission_version != data.submission_version:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Stale submission_version.")
        if req.status != "UNDER_REVIEW":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Only UNDER_REVIEW applications can be approved.",
            )

        # 1. Verify all active documents are VERIFIED
        docs = self.repo.list_documents(db, req.society_id, req.request_id)
        replaced_ids = {d.replaces_document_id for d in docs if d.replaces_document_id is not None}
        active_docs = [d for d in docs if d.document_id not in replaced_ids]
        if not active_docs or any(d.verification_status != "VERIFIED" for d in active_docs):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="All required supporting documents must be VERIFIED before approval.",
            )

        if req.identity_match_flagged and not data.reconcile_identity:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Flagged identity match requires explicit reconciliation before approval.",
            )
        self._validate_unit_reference(db, req)

        try:
            # 2. Resolve requester user & person (no duplicates)
            applicant = db.scalar(select(User).where(User.user_id == req.requester_user_id))
            if applicant is None or not applicant.is_active:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Applicant account is not active.")
            person = db.scalar(select(Person).where(Person.person_id == applicant.person_id))
            if person is None:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Applicant person record missing.")

            profile = req.profile_data or {}
            if profile.get("first_name") and profile.get("last_name"):
                person.full_name = f"{profile['first_name']} {profile['last_name']}".strip()
            if profile.get("mobile"):
                person.mobile = profile["mobile"]
            if profile.get("gender"):
                person.gender = profile["gender"]
            if profile.get("dob"):
                person.date_of_birth = date.fromisoformat(str(profile["dob"]))

            # 3. Establish relationship (Ownership / Lease) & Resident linkage
            rel = req.relationship_data or {}
            if req.request_type == "OWNER":
                existing_ownership = db.scalar(
                    select(Ownership).where(
                        Ownership.society_id == req.society_id,
                        Ownership.unit_id == req.unit_id,
                        Ownership.person_id == person.person_id,
                        Ownership.status == "ACTIVE",
                    )
                )
                if existing_ownership is None:
                    db.add(
                        Ownership(
                            society_id=req.society_id,
                            unit_id=req.unit_id,
                            person_id=person.person_id,
                            ownership_type="PRIMARY",
                            share_percentage=Decimal(str(rel["share_percentage"])),
                            start_date=date.fromisoformat(str(rel["start_date"])),
                            status="ACTIVE",
                        )
                    )
            elif req.request_type == "TENANT":
                existing_lease = db.scalar(
                    select(Lease).where(
                        Lease.society_id == req.society_id,
                        Lease.unit_id == req.unit_id,
                        Lease.tenant_person_id == person.person_id,
                        Lease.status == "ACTIVE",
                    )
                )
                if existing_lease is None:
                    db.add(
                        Lease(
                            society_id=req.society_id,
                            unit_id=req.unit_id,
                            tenant_person_id=person.person_id,
                            lease_start=date.fromisoformat(str(rel["lease_start"])),
                            lease_end=(
                                date.fromisoformat(str(rel["lease_end"])) if rel.get("lease_end") else None
                            ),
                            status="ACTIVE",
                        )
                    )

            should_create_resident = req.request_type != "OWNER" or req.occupancy_requested
            if should_create_resident:
                resident = db.scalar(
                    select(Resident).where(
                        Resident.society_id == req.society_id,
                        Resident.unit_id == req.unit_id,
                        Resident.person_id == person.person_id,
                        Resident.status == "ACTIVE",
                    )
                )
                if resident is None:
                    resident = Resident(
                        society_id=req.society_id,
                        unit_id=req.unit_id,
                        person_id=person.person_id,
                        resident_type=req.request_type,
                        is_primary=(req.request_type in ("OWNER", "TENANT")),
                        status="ACTIVE",
                    )
                    db.add(resident)
                    db.flush()

                for fm in req.family_members_data or []:
                    db.add(
                        FamilyMember(
                            society_id=req.society_id,
                            resident_id=resident.resident_id,
                            relationship=fm["relationship"],
                            emergency_contact=bool(fm.get("emergency_contact", False)),
                            app_access_enabled=False,
                            status="ACTIVE",
                        )
                    )
                for ec in req.emergency_contacts_data or []:
                    db.add(
                        EmergencyContact(
                            society_id=req.society_id,
                            resident_id=resident.resident_id,
                            name=ec.get("name"),
                            relationship=ec.get("relationship"),
                            mobile=ec.get("mobile"),
                            priority=ec.get("priority"),
                        )
                    )

            if req.occupancy_requested and req.move_in_date is not None:
                existing_occ = db.scalar(
                    select(OccupancyHistory).where(
                        OccupancyHistory.society_id == req.society_id,
                        OccupancyHistory.unit_id == req.unit_id,
                        OccupancyHistory.person_id == person.person_id,
                        OccupancyHistory.status == "ACTIVE",
                    )
                )
                if existing_occ is None:
                    occupancy_service.check_in(
                        db,
                        req.society_id,
                        OccupancyCheckIn(
                            unit_id=req.unit_id,
                            person_id=person.person_id,
                            occupancy_type=req.request_type,
                            move_in_date=req.move_in_date,
                        ),
                        actor_user_id=user.user_id,
                        commit=False,
                    )

            # 4. Create or activate SocietyMembership & assign ONLY the intended role
            membership = db.scalar(
                select(SocietyMembership).where(
                    SocietyMembership.user_id == applicant.user_id,
                    SocietyMembership.society_id == req.society_id,
                )
            )
            if membership is not None and membership.status == "SUSPENDED":
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Suspended membership requires separate review before reactivation.",
                )
            if membership is None:
                membership = SocietyMembership(
                    user_id=applicant.user_id,
                    society_id=req.society_id,
                    status="ACTIVE",
                )
                db.add(membership)
                db.flush()
            elif membership.status != "ACTIVE":
                membership.status = "ACTIVE"
                membership.left_at = None
                prior_roles = db.scalars(
                    select(UserRole).where(
                        UserRole.membership_id == membership.membership_id,
                        UserRole.status == "ACTIVE",
                    )
                ).all()
                for prior_role in prior_roles:
                    prior_role.status = "REVOKED"
                db.flush()

            role_code = ROLE_CODE_BY_REQUEST_TYPE[req.request_type]
            role = db.scalar(select(Role).where(Role.code == role_code, Role.is_active.is_(True)))
            if role is None:
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail=f"Configured role '{role_code}' is missing.",
                )
            existing_user_role = db.scalar(
                select(UserRole).where(
                    UserRole.membership_id == membership.membership_id,
                    UserRole.role_id == role.role_id,
                )
            )
            if existing_user_role is None:
                db.add(
                    UserRole(
                        membership_id=membership.membership_id,
                        role_id=role.role_id,
                        status="ACTIVE",
                    )
                )

            elif existing_user_role.status != "ACTIVE":
                existing_user_role.status = "ACTIVE"
                existing_user_role.valid_from = func.now()
                existing_user_role.valid_to = None

            # 5. Finalize ApprovalRequest, History, and Audit
            prev_status = req.status
            req.status = "APPROVED"
            req.reviewer_user_id = user.user_id
            req.review_remarks = data.remarks.strip() if data.remarks else None
            req.reviewed_at = datetime.now(UTC)
            req.resolved_person_id = person.person_id

            self._record_history(
                db,
                req=req,
                actor_user_id=user.user_id,
                action="APPROVED",
                from_status=prev_status,
                to_status="APPROVED",
                reason=req.review_remarks,
                metadata={"role_code": role_code, "membership_id": str(membership.membership_id)},
            )
            audit_service.record(
                db,
                action="APPROVAL_APPROVED_AND_ACTIVATED",
                entity_type="approval_request",
                entity_id=req.request_id,
                actor_user_id=user.user_id,
                society_id=req.society_id,
                before_data={"status": prev_status},
                after_data={
                    "status": "APPROVED",
                    "membership_id": str(membership.membership_id),
                    "role_code": role_code,
                },
            )
            resp = self._to_response(req, is_applicant=False)
            self._save_idempotency(
                db,
                actor_user_id=user.user_id,
                operation="APPROVE",
                target_id=str(request_id),
                idempotency_key=idempotency_key,
                payload_hash=payload_hash,
                status_code=200,
                response_body=resp.model_dump(mode="json"),
            )
            return self._commit_with_idempotency(
                db,
                actor_user_id=user.user_id,
                operation="APPROVE",
                target_id=str(request_id),
                idempotency_key=idempotency_key,
                payload_hash=payload_hash,
                resp=resp,
            )
        except Exception:
            db.rollback()
            raise

    # ------------------------------------------------------------------
    # Documents: Upload, List, Signed Download, Verify
    # ------------------------------------------------------------------

    async def upload_document(
        self,
        db: Session,
        user: User,
        request_id: UUID,
        document_type: str,
        file: UploadFile,
        replaces_document_id: UUID | None = None,
    ) -> DocumentResponse:
        req = self.repo.get_request(db, request_id, for_update=True)
        if req is None or req.requester_user_id != user.user_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval request not found.")
        if req.status not in ("DRAFT", "CLARIFICATION_REQUIRED", "REJECTED"):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Documents can only be uploaded for editable applications.",
            )
        if file.content_type not in ALLOWED_MEDIA_TYPES:
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail="Unsupported file type. Allowed: PDF, JPEG, PNG.",
            )

        content = await file.read()
        if not content:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Uploaded file is empty.")
        if len(content) > MAX_UPLOAD_BYTES:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail="File exceeds maximum allowed size of 5 MB.",
            )
        valid_sigs = MAGIC_SIGNATURES.get(file.content_type, ())
        if not any(content.startswith(sig) for sig in valid_sigs):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="File content does not match the declared media type.",
            )

        version = 1
        if replaces_document_id is not None:
            prev_doc = self.repo.get_document(db, req.society_id, req.request_id, replaces_document_id)
            if prev_doc is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Replaced document not found.")
            version = prev_doc.version + 1

        safe_name = Path(file.filename or "document").name[:255]
        storage_rel = f"{req.society_id}/{req.request_id}/{uuid4().hex}_{safe_name}"
        target_path = PRIVATE_STORAGE_ROOT / storage_rel
        target_path.parent.mkdir(parents=True, exist_ok=True)
        target_path.write_bytes(content)

        doc = ApprovalDocument(
            society_id=req.society_id,
            request_id=req.request_id,
            document_type=document_type,
            file_name=safe_name,
            storage_key=storage_rel,
            media_type=file.content_type,
            file_size_bytes=len(content),
            version=version,
            replaces_document_id=replaces_document_id,
            submission_version=req.submission_version,
            verification_status="PENDING",
            uploaded_by_user_id=user.user_id,
        )
        db.add(doc)
        db.flush()

        audit_service.record(
            db,
            action="APPROVAL_DOCUMENT_UPLOADED",
            entity_type="approval_document",
            entity_id=doc.document_id,
            actor_user_id=user.user_id,
            society_id=req.society_id,
            after_data={"document_type": document_type, "version": version},
        )
        db.commit()
        db.refresh(doc)
        return DocumentResponse.model_validate(doc)

    def list_documents(self, db: Session, user: User, request_id: UUID) -> list[DocumentResponse]:
        req = self.repo.get_request(db, request_id)
        if req is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval request not found.")
        self._authorize_read_access(db, user, req, "approval:read", "approval:document:read")
        docs = self.repo.list_documents(db, req.society_id, req.request_id)
        return [DocumentResponse.model_validate(d) for d in docs]

    def get_document_download(
        self, db: Session, user: User, request_id: UUID, document_id: UUID
    ) -> DocumentDownloadResponse:
        req = self.repo.get_request(db, request_id)
        if req is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval request not found.")
        self._authorize_read_access(db, user, req, "approval:read", "approval:document:read")
        doc = self.repo.get_document(db, req.society_id, req.request_id, document_id)
        if doc is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")

        expires_at = datetime.now(UTC) + timedelta(minutes=DOWNLOAD_URL_TTL_MINUTES)
        token = jwt.encode(
            {
                "sub": str(user.user_id),
                "doc_id": str(doc.document_id),
                "req_id": str(req.request_id),
                "token_type": "document_download",
                "exp": expires_at,
            },
            settings.jwt_secret_key.get_secret_value(),
            algorithm=ALGORITHM,
        )
        audit_service.record(
            db,
            action="APPROVAL_DOCUMENT_DOWNLOAD_AUTHORIZED",
            entity_type="approval_document",
            entity_id=doc.document_id,
            actor_user_id=user.user_id,
            society_id=req.society_id,
        )
        db.commit()
        return DocumentDownloadResponse(
            download_url=f"/api/v1/approvals/{req.request_id}/documents/{doc.document_id}/content?token={token}",
            expires_at=expires_at,
        )

    def verify_document(
        self,
        db: Session,
        user: User,
        request_id: UUID,
        document_id: UUID,
        data: DocumentVerifyRequest,
    ) -> DocumentResponse:
        req = self.repo.get_request(db, request_id, for_update=True)
        if req is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval request not found.")
        self._require_reviewer(
            db, user, req, "approval:read", "approval:document:read", "approval:document:verify"
        )
        if req.status != "UNDER_REVIEW":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Documents can only be verified while the application is UNDER_REVIEW.",
            )
        if req.submission_version != data.submission_version:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Stale submission_version.")

        doc = self.repo.get_document(db, req.society_id, req.request_id, document_id)
        if doc is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")

        prev_status = doc.verification_status
        doc.verification_status = data.verification_status
        doc.verification_remarks = data.remarks.strip() if data.remarks else None
        doc.verified_by_user_id = user.user_id
        doc.verified_at = datetime.now(UTC)

        self._record_history(
            db,
            req=req,
            actor_user_id=user.user_id,
            action=f"DOCUMENT_{data.verification_status}",
            from_status=req.status,
            to_status=req.status,
            reason=doc.verification_remarks,
            metadata={"document_id": str(doc.document_id), "document_type": doc.document_type},
        )
        audit_service.record(
            db,
            action=f"APPROVAL_DOCUMENT_{data.verification_status}",
            entity_type="approval_document",
            entity_id=doc.document_id,
            actor_user_id=user.user_id,
            society_id=req.society_id,
            before_data={"verification_status": prev_status},
            after_data={"verification_status": doc.verification_status},
        )
        db.commit()
        db.refresh(doc)
        return DocumentResponse.model_validate(doc)

    def resolve_document_content(
        self, db: Session, user: User, request_id: UUID, document_id: UUID, token: str
    ) -> tuple[Path, str, str]:
        try:
            payload = jwt.decode(
                token,
                settings.jwt_secret_key.get_secret_value(),
                algorithms=[ALGORITHM],
                options={"require": ["sub", "doc_id", "req_id", "token_type", "exp"]},
            )
        except jwt.InvalidTokenError:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired download token.",
            )

        if (
            payload.get("token_type") != "document_download"
            or payload.get("req_id") != str(request_id)
            or payload.get("doc_id") != str(document_id)
            or payload.get("sub") != str(user.user_id)
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Download token scope mismatch.",
            )

        req = self.repo.get_request(db, request_id)
        if req is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")
        self._authorize_read_access(db, user, req, "approval:read", "approval:document:read")

        doc = self.repo.get_document(db, req.society_id, req.request_id, document_id)
        if doc is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")

        file_path = PRIVATE_STORAGE_ROOT / doc.storage_key
        if not file_path.is_file():
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Stored file not found.")
        return file_path, doc.media_type, doc.file_name


onboarding_service = OnboardingService()