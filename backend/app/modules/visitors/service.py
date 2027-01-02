from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import jwt
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.dependencies import TenantContext
from app.core.rbac import check_tenant_permission
from app.models.property import Unit
from app.models.user import User
from app.models.visitor import (
    GateEvent,
    Visit,
    VisitorIdempotencyKey,
    VisitorInvitation,
    VisitorPass,
    VisitReconciliation,
)
from app.modules.audit.service import audit_service
from app.modules.visitors.qr import (
    ACTIVE_QR_KID,
    decode_signed_pass_qr,
    generate_invitation_credential,
    hash_secret,
    issue_offline_lease_token,
    issue_signed_pass_qr,
)
from app.modules.visitors.repository import VisitorRepository
from app.modules.visitors.schemas import (
    DeviceProofRequest,
    GateEventInput,
    GateEventSyncRequest,
    GateEventSyncResponse,
    GateEventSyncResult,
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
    RevokedPassEntry,
    VisitHistoryEventItem,
    VisitHistoryResponse,
    VisitorRequestCreate,
    VisitorRequestResponse,
    VisitReconciliationItem,
)

INVITATION_CREDENTIAL_TTL_HOURS = 24
MAX_OFFLINE_MINUTES = 30
MAX_SYNC_BATCH_SIZE = 50
MAX_DELIVERY_DELAY_HOURS = 24


class VisitorService:
    def __init__(self, repo: VisitorRepository | None = None) -> None:
        self.repo = repo or VisitorRepository()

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
        actor_scope: str,
        operation: str,
        target_id: str,
        idempotency_key: str | None,
        payload_hash: str,
    ) -> dict[str, Any] | None:
        if not idempotency_key:
            return None
        record = self.repo.get_idempotency(
            db,
            actor_scope=actor_scope,
            operation=operation,
            target_id=target_id,
            idempotency_key=idempotency_key,
        )
        if record is None:
            return None
        if record.request_hash != payload_hash:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Idempotency-Key reused with a different payload.",
            )
        return record.response_body

    def _save_idempotency(
        self,
        db: Session,
        *,
        actor_scope: str,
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
            VisitorIdempotencyKey(
                actor_scope=actor_scope,
                operation=operation,
                target_id=target_id,
                idempotency_key=idempotency_key,
                request_hash=payload_hash,
                response_status_code=status_code,
                response_body=response_body,
            )
        )

    def _verify_guard_gate_device(
        self,
        db: Session,
        tenant: TenantContext,
        gate_id: UUID,
        device_id: UUID,
        device_credential: str,
        now: datetime,
    ) -> None:
        if tenant.membership_id is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Guard gate operations require an active society membership and gate assignment.",
            )
        gate = self.repo.get_active_gate(db, tenant.society_id, gate_id)
        if gate is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Active gate not found.")
        ctx = self.repo.get_active_guard_device_context(
            db,
            society_id=tenant.society_id,
            gate_id=gate_id,
            membership_id=tenant.membership_id,
            device_id=device_id,
            credential_hash=hash_secret(device_credential),
            now=now,
        )
        if ctx is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Guard assignment or enrolled device credential is invalid, expired, or revoked.",
            )

    # ------------------------------------------------------------------
    # 1. Invitations: Create, Approve, Cancel
    # ------------------------------------------------------------------

    def create_invitation(
        self,
        db: Session,
        user: User,
        tenant: TenantContext,
        data: InvitationCreateRequest,
        idempotency_key: str | None = None,
    ) -> InvitationResponse:
        target_id = f"{tenant.society_id}:{data.unit_id}:{data.gate_id}"
        payload_hash = self._payload_hash(data.model_dump(mode="json"))
        cached = self._check_idempotency(
            db,
            actor_scope=str(user.user_id),
            operation="CREATE_INVITATION",
            target_id=target_id,
            idempotency_key=idempotency_key,
            payload_hash=payload_hash,
        )
        if cached is not None:
            return InvitationResponse.model_validate(cached)

        unit = db.scalar(
            select(Unit).where(Unit.unit_id == data.unit_id, Unit.society_id == tenant.society_id)
        )
        if unit is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unit not found in this society.")

        if not self.repo.has_active_host_unit_relationship(
            db, society_id=tenant.society_id, unit_id=data.unit_id, person_id=user.person_id
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Active host relationship to the unit is required to create an invitation.",
            )

        gate = self.repo.get_active_gate(db, tenant.society_id, data.gate_id)
        if gate is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Active gate not found.")

        inv = VisitorInvitation(
            society_id=tenant.society_id,
            unit_id=data.unit_id,
            gate_id=data.gate_id,
            host_user_id=user.user_id,
            visitor_name_hint=data.visitor_name_hint.strip() if data.visitor_name_hint else None,
            purpose=data.purpose.strip() if data.purpose else None,
            valid_from=data.valid_from,
            valid_until=data.valid_until,
            status="DRAFT",
            version=1,
        )
        db.add(inv)
        db.flush()

        audit_service.record(
            db,
            action="VISITOR_INVITATION_CREATED",
            entity_type="visitor_invitation",
            entity_id=inv.invitation_id,
            actor_user_id=user.user_id,
            society_id=tenant.society_id,
            after_data={"unit_id": str(inv.unit_id), "gate_id": str(inv.gate_id), "status": "DRAFT"},
        )
        resp = InvitationResponse.model_validate(inv)
        self._save_idempotency(
            db,
            actor_scope=str(user.user_id),
            operation="CREATE_INVITATION",
            target_id=target_id,
            idempotency_key=idempotency_key,
            payload_hash=payload_hash,
            status_code=201,
            response_body=resp.model_dump(mode="json"),
        )
        db.commit()
        return resp

    def approve_invitation(
        self,
        db: Session,
        user: User,
        tenant: TenantContext,
        invitation_id: UUID,
        data: InvitationApproveRequest,
        idempotency_key: str | None = None,
    ) -> InvitationApproveResponse:
        payload_hash = self._payload_hash(data.model_dump(mode="json"))
        cached = self._check_idempotency(
            db,
            actor_scope=str(user.user_id),
            operation="APPROVE_INVITATION",
            target_id=str(invitation_id),
            idempotency_key=idempotency_key,
            payload_hash=payload_hash,
        )
        if cached is not None:
            return InvitationApproveResponse.model_validate(cached)

        inv = self.repo.get_invitation(db, tenant.society_id, invitation_id, for_update=True)
        if inv is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invitation not found.")

        if not self.repo.has_active_host_unit_relationship(
            db, society_id=tenant.society_id, unit_id=inv.unit_id, person_id=user.person_id
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only an active host for the unit can approve this invitation.",
            )

        if inv.version != data.expected_version:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Stale invitation version.")
        if inv.status != "DRAFT":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Only DRAFT invitations can be approved.",
            )

        now = datetime.now(UTC)
        if inv.valid_until <= now:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Cannot approve an invitation whose visit window has already expired.",
            )

        raw_cred, cred_hash = generate_invitation_credential()
        cred_expires = min(inv.valid_until, now + timedelta(hours=INVITATION_CREDENTIAL_TTL_HOURS))

        inv.status = "APPROVED"
        inv.version += 1
        inv.credential_hash = cred_hash
        inv.credential_expires_at = cred_expires
        inv.approved_by_user_id = user.user_id
        inv.approved_at = now
        db.flush()

        audit_service.record(
            db,
            action="VISITOR_INVITATION_APPROVED",
            entity_type="visitor_invitation",
            entity_id=inv.invitation_id,
            actor_user_id=user.user_id,
            society_id=tenant.society_id,
            before_data={"status": "DRAFT", "version": data.expected_version},
            after_data={"status": "APPROVED", "version": inv.version},
        )

        resp = InvitationApproveResponse(
            **InvitationResponse.model_validate(inv).model_dump(),
            invitation_credential=raw_cred,
            credential_expires_at=cred_expires,
        )
        self._save_idempotency(
            db,
            actor_scope=str(user.user_id),
            operation="APPROVE_INVITATION",
            target_id=str(invitation_id),
            idempotency_key=idempotency_key,
            payload_hash=payload_hash,
            status_code=200,
            response_body=resp.model_dump(mode="json"),
        )
        db.commit()
        return resp

    def cancel_invitation(
        self,
        db: Session,
        user: User,
        tenant: TenantContext,
        invitation_id: UUID,
        data: InvitationCancelRequest,
    ) -> InvitationResponse:
        inv = self.repo.get_invitation(db, tenant.society_id, invitation_id, for_update=True)
        if inv is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Invitation not found.")

        is_host = inv.host_user_id == user.user_id and self.repo.has_active_host_unit_relationship(
            db, society_id=tenant.society_id, unit_id=inv.unit_id, person_id=user.person_id
        )
        if not is_host:
            check_tenant_permission(db, tenant, "visitor:revoke")

        if inv.version != data.expected_version:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Stale invitation version.")
        if inv.status not in ("DRAFT", "APPROVED"):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Only DRAFT or APPROVED invitations can be cancelled.",
            )

        prev_status = inv.status
        inv.status = "CANCELLED"
        inv.version += 1
        inv.cancelled_by_user_id = user.user_id
        inv.cancelled_at = datetime.now(UTC)
        inv.cancel_reason_code = data.reason_code.strip()
        db.flush()

        audit_service.record(
            db,
            action="VISITOR_INVITATION_CANCELLED",
            entity_type="visitor_invitation",
            entity_id=inv.invitation_id,
            actor_user_id=user.user_id,
            society_id=tenant.society_id,
            before_data={"status": prev_status},
            after_data={"status": "CANCELLED", "reason_code": inv.cancel_reason_code},
        )
        db.commit()
        db.refresh(inv)
        return InvitationResponse.model_validate(inv)

    # ------------------------------------------------------------------
    # 2. Visitor Request Redemption -> Visit + Signed QR Pass
    # ------------------------------------------------------------------

    def redeem_visitor_request(
        self,
        db: Session,
        data: VisitorRequestCreate,
        idempotency_key: str | None = None,
    ) -> VisitorRequestResponse:
        cred_hash = hash_secret(data.invitation_credential.strip())
        payload_hash = self._payload_hash(
            {
                "cred_hash": cred_hash,
                "visitor_name": data.visitor_name,
                "visitor_mobile": data.visitor_mobile,
                "visitor_email": data.visitor_email,
                "purpose": data.purpose,
            }
        )
        cached = self._check_idempotency(
            db,
            actor_scope=f"cred:{cred_hash[:24]}",
            operation="REDEEM_VISITOR_REQUEST",
            target_id=cred_hash[:32],
            idempotency_key=idempotency_key,
            payload_hash=payload_hash,
        )
        if cached is not None:
            return VisitorRequestResponse.model_validate(cached)

        inv = self.repo.get_invitation_by_credential_hash(db, cred_hash, for_update=True)
        if inv is None or inv.status != "APPROVED":
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Invitation credential is invalid or no longer redeemable.",
            )

        now = datetime.now(UTC)
        if (inv.credential_expires_at and inv.credential_expires_at <= now) or inv.valid_until <= now:
            inv.status = "EXPIRED"
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Invitation credential has expired.",
            )

        # Recheck active host eligibility & active gate
        host_user = db.scalar(select(User).where(User.user_id == inv.host_user_id))
        if (
            host_user is None
            or not host_user.is_active
            or not self.repo.has_active_host_unit_relationship(
                db, society_id=inv.society_id, unit_id=inv.unit_id, person_id=host_user.person_id
            )
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Host is no longer eligible for this unit.",
            )

        gate = self.repo.get_active_gate(db, inv.society_id, inv.gate_id)
        if gate is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Assigned gate is no longer active.",
            )

        visit = Visit(
            society_id=inv.society_id,
            invitation_id=inv.invitation_id,
            unit_id=inv.unit_id,
            gate_id=inv.gate_id,
            host_user_id=inv.host_user_id,
            visitor_name=data.visitor_name.strip(),
            visitor_mobile=data.visitor_mobile.strip(),
            visitor_email=str(data.visitor_email).lower() if data.visitor_email else None,
            purpose=(data.purpose or inv.purpose),
            status="SCHEDULED",
            version=1,
            valid_from=inv.valid_from,
            valid_until=inv.valid_until,
        )
        db.add(visit)
        db.flush()

        pass_id = uuid4()
        signed_qr, kid = issue_signed_pass_qr(
            pass_id=pass_id,
            visit_id=visit.visit_id,
            pass_version=1,
            society_id=visit.society_id,
            gate_id=visit.gate_id,
            valid_from=visit.valid_from,
            valid_until=visit.valid_until,
        )
        vpass = VisitorPass(
            pass_id=pass_id,
            society_id=visit.society_id,
            visit_id=visit.visit_id,
            gate_id=visit.gate_id,
            pass_version=1,
            qr_kid=kid,
            status="ACTIVE",
            valid_from=visit.valid_from,
            valid_until=visit.valid_until,
        )
        db.add(vpass)

        inv.status = "REDEEMED"
        inv.version += 1
        inv.redeemed_at = now
        db.flush()

        audit_service.record(
            db,
            action="VISITOR_PASS_ISSUED",
            entity_type="visitor_pass",
            entity_id=vpass.pass_id,
            actor_user_id=inv.host_user_id,
            society_id=visit.society_id,
            after_data={
                "visit_id": str(visit.visit_id),
                "gate_id": str(visit.gate_id),
                "pass_version": vpass.pass_version,
            },
        )

        resp = VisitorRequestResponse(
            visit_id=visit.visit_id,
            pass_id=vpass.pass_id,
            pass_version=vpass.pass_version,
            society_id=visit.society_id,
            gate_id=visit.gate_id,
            status=visit.status,
            valid_from=visit.valid_from,
            valid_until=visit.valid_until,
            signed_qr=signed_qr,
        )
        self._save_idempotency(
            db,
            actor_scope=f"cred:{cred_hash[:24]}",
            operation="REDEEM_VISITOR_REQUEST",
            target_id=cred_hash[:32],
            idempotency_key=idempotency_key,
            payload_hash=payload_hash,
            status_code=201,
            response_body=resp.model_dump(mode="json"),
        )
        db.commit()
        return resp

    def revoke_pass(
        self,
        db: Session,
        user: User,
        tenant: TenantContext,
        pass_id: UUID,
        data: PassRevokeRequest,
    ) -> PassResponse:
        vpass = self.repo.get_pass(db, tenant.society_id, pass_id, for_update=True)
        if vpass is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Visitor pass not found.")
        visit = self.repo.get_visit(db, tenant.society_id, vpass.visit_id, for_update=True)
        if visit is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Visit not found.")

        is_host = visit.host_user_id == user.user_id and self.repo.has_active_host_unit_relationship(
            db, society_id=tenant.society_id, unit_id=visit.unit_id, person_id=user.person_id
        )
        if not is_host:
            check_tenant_permission(db, tenant, "visitor:revoke")

        if vpass.status != "ACTIVE":
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Pass is not active.")

        now = datetime.now(UTC)
        vpass.status = "REVOKED"
        vpass.revoked_at = now
        vpass.revoked_by_user_id = user.user_id
        vpass.revoke_reason = data.reason.strip()
        if visit.status == "SCHEDULED":
            visit.status = "CANCELLED"
            visit.version += 1
        db.flush()

        audit_service.record(
            db,
            action="VISITOR_PASS_REVOKED",
            entity_type="visitor_pass",
            entity_id=vpass.pass_id,
            actor_user_id=user.user_id,
            society_id=tenant.society_id,
            after_data={"visit_id": str(visit.visit_id), "reason": vpass.revoke_reason},
        )
        db.commit()
        db.refresh(vpass)
        return PassResponse.model_validate(vpass)

    # ------------------------------------------------------------------
    # 3. Guard Gate Operations: Offline Snapshot, Online Verify, Sync
    # ------------------------------------------------------------------

    def get_offline_snapshot(
        self,
        db: Session,
        user: User,
        tenant: TenantContext,
        gate_id: UUID,
        data: DeviceProofRequest,
    ) -> OfflineSnapshotResponse:
        now = datetime.now(UTC)
        self._verify_guard_gate_device(db, tenant, gate_id, data.device_id, data.device_credential, now)

        snapshot_id = uuid4()
        lease_expires = now + timedelta(minutes=MAX_OFFLINE_MINUTES)
        lease_token = issue_offline_lease_token(
            snapshot_id=snapshot_id,
            society_id=tenant.society_id,
            gate_id=gate_id,
            device_id=data.device_id,
            guard_user_id=user.user_id,
            issued_at=now,
            expires_at=lease_expires,
        )
        revoked = self.repo.list_revoked_passes_for_gate(db, tenant.society_id, gate_id, now)

        audit_service.record(
            db,
            action="GATE_OFFLINE_SNAPSHOT_ISSUED",
            entity_type="gate",
            entity_id=gate_id,
            actor_user_id=user.user_id,
            society_id=tenant.society_id,
            after_data={"snapshot_id": str(snapshot_id), "device_id": str(data.device_id)},
        )
        db.commit()

        return OfflineSnapshotResponse(
            snapshot_id=snapshot_id,
            society_id=tenant.society_id,
            gate_id=gate_id,
            device_id=data.device_id,
            guard_user_id=user.user_id,
            server_time=now,
            offline_lease_expires_at=lease_expires,
            max_offline_minutes=MAX_OFFLINE_MINUTES,
            max_batch_size=MAX_SYNC_BATCH_SIZE,
            qr_verification_kid=ACTIVE_QR_KID,
            assignment_lease_token=lease_token,
            revoked_passes=[
                RevokedPassEntry(
                    pass_id=p.pass_id,
                    pass_version=p.pass_version,
                    revoked_at=p.revoked_at or now,
                )
                for p in revoked
            ],
        )

    def verify_pass_online(
        self,
        db: Session,
        user: User,
        tenant: TenantContext,
        gate_id: UUID,
        data: PassVerifyRequest,
    ) -> PassVerifyResponse:
        now = datetime.now(UTC)
        self._verify_guard_gate_device(db, tenant, gate_id, data.device_id, data.device_credential, now)

        try:
            claims = decode_signed_pass_qr(data.signed_qr, verify_exp=True, verify_nbf=True)
        except jwt.ExpiredSignatureError:
            return PassVerifyResponse(valid=False, decision="DENY", reason_code="pass_expired")
        except jwt.ImmatureSignatureError:
            return PassVerifyResponse(valid=False, decision="DENY", reason_code="pass_not_yet_valid")
        except jwt.InvalidTokenError:
            return PassVerifyResponse(valid=False, decision="DENY", reason_code="invalid_qr_signature")

        if claims["sid"] != str(tenant.society_id) or claims["gid"] != str(gate_id):
            return PassVerifyResponse(valid=False, decision="DENY", reason_code="scope_mismatch")

        pass_id = UUID(claims["pid"])
        visit_id = UUID(claims["vid"])
        pass_version = int(claims["pver"])

        vpass = self.repo.get_pass(db, tenant.society_id, pass_id)
        visit = self.repo.get_visit(db, tenant.society_id, visit_id)
        if vpass is None or visit is None or vpass.visit_id != visit.visit_id or vpass.pass_version != pass_version:
            return PassVerifyResponse(valid=False, decision="DENY", reason_code="pass_not_found")
        if vpass.status == "REVOKED":
            return PassVerifyResponse(
                valid=False,
                decision="DENY",
                reason_code="pass_revoked",
                visit_id=visit.visit_id,
                pass_id=vpass.pass_id,
                pass_version=vpass.pass_version,
                visit_status=visit.status,
            )
        if visit.status != "SCHEDULED":
            return PassVerifyResponse(
                valid=False,
                decision="DENY",
                reason_code="visit_not_admissible",
                visit_id=visit.visit_id,
                pass_id=vpass.pass_id,
                pass_version=vpass.pass_version,
                visit_status=visit.status,
            )

        return PassVerifyResponse(
            valid=True,
            decision="ALLOW",
            reason_code="valid_pass",
            visit_id=visit.visit_id,
            pass_id=vpass.pass_id,
            pass_version=vpass.pass_version,
            visit_status=visit.status,
            valid_until=vpass.valid_until,
        )

    def _event_digest(self, event: GateEventInput) -> str:
        return self._payload_hash(
            {
                "event_id": str(event.event_id),
                "device_seq": event.device_seq,
                "type": event.type,
                "entry_event_id": str(event.entry_event_id) if event.entry_event_id else None,
                "visit_id": str(event.visit_id),
                "pass_id": str(event.pass_id),
                "pass_version": event.pass_version,
                "snapshot_id": str(event.snapshot_id) if event.snapshot_id else None,
                "captured_at": event.captured_at.isoformat(),
                "elapsed_ms": event.elapsed_ms,
            }
        )

    def _process_single_event(
        self,
        db: Session,
        *,
        user: User,
        tenant: TenantContext,
        gate_id: UUID,
        device_id: UUID,
        event: GateEventInput,
        now: datetime,
    ) -> GateEventSyncResult:
        digest = self._event_digest(event)

        # 1. Check existing receipt by event_id
        existing = self.repo.get_gate_event(db, event.event_id, for_update=True)
        if existing is not None:
            if (
                existing.society_id != tenant.society_id
                or existing.gate_id != gate_id
                or existing.device_id != device_id
            ):
                return GateEventSyncResult(event_id=event.event_id, status="rejected", reason_code="event_id_conflict")
            if existing.payload_digest != digest:
                return GateEventSyncResult(
                    event_id=event.event_id, status="rejected", reason_code="payload_digest_mismatch"
                )
            if existing.status != "retry":
                return GateEventSyncResult(
                    event_id=existing.event_id,
                    status="duplicate",
                    reason_code=existing.reason_code,
                    applied_at=existing.applied_at,
                )
        else:
            # Check device_seq collision with different event_id
            seq_conflict = self.repo.get_gate_event_by_device_seq(db, device_id, event.device_seq)
            if seq_conflict is not None:
                return GateEventSyncResult(
                    event_id=event.event_id, status="rejected", reason_code="device_seq_conflict"
                )

        # 2. Check max delivery delay
        if now - event.captured_at > timedelta(hours=MAX_DELIVERY_DELAY_HOURS):
            return self._persist_event(
                db,
                existing=existing,
                event=event,
                society_id=tenant.society_id,
                gate_id=gate_id,
                guard_user_id=user.user_id,
                device_id=device_id,
                digest=digest,
                event_status="conflict",
                reason_code="delivery_delay_exceeded",
                applied_at=None,
            )

        # 3. Handle ENTRY vs EXIT
        if event.type == "ENTRY":
            return self._apply_entry_event(
                db,
                existing=existing,
                event=event,
                user=user,
                tenant=tenant,
                gate_id=gate_id,
                device_id=device_id,
                digest=digest,
                now=now,
            )
        return self._apply_exit_event(
            db,
            existing=existing,
            event=event,
            user=user,
            tenant=tenant,
            gate_id=gate_id,
            device_id=device_id,
            digest=digest,
            now=now,
        )

    def _persist_event(
        self,
        db: Session,
        *,
        existing: GateEvent | None,
        event: GateEventInput,
        society_id: UUID,
        gate_id: UUID,
        guard_user_id: UUID,
        device_id: UUID,
        digest: str,
        event_status: str,
        reason_code: str | None,
        applied_at: datetime | None,
    ) -> GateEventSyncResult:
        if existing is not None:
            existing.status = event_status
            existing.reason_code = reason_code
            existing.applied_at = applied_at
        else:
            db.add(
                GateEvent(
                    event_id=event.event_id,
                    society_id=society_id,
                    gate_id=gate_id,
                    guard_user_id=guard_user_id,
                    device_id=device_id,
                    device_seq=event.device_seq,
                    event_type=event.type,
                    entry_event_id=event.entry_event_id if event.type == "EXIT" else None,
                    visit_id=event.visit_id,
                    pass_id=event.pass_id,
                    pass_version=event.pass_version,
                    snapshot_id=event.snapshot_id,
                    captured_at=event.captured_at,
                    elapsed_ms=event.elapsed_ms,
                    payload_digest=digest,
                    status=event_status,
                    reason_code=reason_code,
                    applied_at=applied_at,
                )
            )
        db.flush()
        return GateEventSyncResult(
            event_id=event.event_id,
            status=event_status,
            reason_code=reason_code,
            applied_at=applied_at,
        )

    def _apply_entry_event(
        self,
        db: Session,
        *,
        existing: GateEvent | None,
        event: GateEventInput,
        user: User,
        tenant: TenantContext,
        gate_id: UUID,
        device_id: UUID,
        digest: str,
        now: datetime,
    ) -> GateEventSyncResult:
        # Validate QR signature & scope (check validity against captured_at)
        try:
            claims = decode_signed_pass_qr(event.qr_proof or "", verify_exp=False, verify_nbf=False)
        except jwt.InvalidTokenError:
            return self._persist_event(
                db,
                existing=existing,
                event=event,
                society_id=tenant.society_id,
                gate_id=gate_id,
                guard_user_id=user.user_id,
                device_id=device_id,
                digest=digest,
                event_status="rejected",
                reason_code="invalid_qr_signature",
                applied_at=None,
            )

        if (
            claims["sid"] != str(tenant.society_id)
            or claims["gid"] != str(gate_id)
            or claims["pid"] != str(event.pass_id)
            or claims["vid"] != str(event.visit_id)
            or int(claims["pver"]) != event.pass_version
        ):
            return self._persist_event(
                db,
                existing=existing,
                event=event,
                society_id=tenant.society_id,
                gate_id=gate_id,
                guard_user_id=user.user_id,
                device_id=device_id,
                digest=digest,
                event_status="rejected",
                reason_code="qr_scope_mismatch",
                applied_at=None,
            )

        captured_ts = int(event.captured_at.timestamp())
        if captured_ts < int(claims["nbf"]) or captured_ts > int(claims["exp"]):
            return self._persist_event(
                db,
                existing=existing,
                event=event,
                society_id=tenant.society_id,
                gate_id=gate_id,
                guard_user_id=user.user_id,
                device_id=device_id,
                digest=digest,
                event_status="rejected",
                reason_code="pass_outside_validity_window",
                applied_at=None,
            )

        visit = self.repo.get_visit(db, tenant.society_id, event.visit_id, for_update=True)
        vpass = self.repo.get_pass(db, tenant.society_id, event.pass_id, for_update=True)
        if visit is None or vpass is None or vpass.visit_id != visit.visit_id:
            return self._persist_event(
                db,
                existing=existing,
                event=event,
                society_id=tenant.society_id,
                gate_id=gate_id,
                guard_user_id=user.user_id,
                device_id=device_id,
                digest=digest,
                event_status="rejected",
                reason_code="pass_not_found",
                applied_at=None,
            )

        if vpass.status == "REVOKED":
            return self._persist_event(
                db,
                existing=existing,
                event=event,
                society_id=tenant.society_id,
                gate_id=gate_id,
                guard_user_id=user.user_id,
                device_id=device_id,
                digest=digest,
                event_status="conflict",
                reason_code="pass_revoked",
                applied_at=None,
            )

        prior_entry = self.repo.get_accepted_event_for_visit(db, tenant.society_id, visit.visit_id, "ENTRY")
        if prior_entry is not None or visit.status != "SCHEDULED":
            return self._persist_event(
                db,
                existing=existing,
                event=event,
                society_id=tenant.society_id,
                gate_id=gate_id,
                guard_user_id=user.user_id,
                device_id=device_id,
                digest=digest,
                event_status="conflict",
                reason_code="competing_entry",
                applied_at=None,
            )

        visit.status = "CHECKED_IN"
        visit.version += 1
        visit.checked_in_at = event.captured_at
        res = self._persist_event(
            db,
            existing=existing,
            event=event,
            society_id=tenant.society_id,
            gate_id=gate_id,
            guard_user_id=user.user_id,
            device_id=device_id,
            digest=digest,
            event_status="accepted",
            reason_code=None,
            applied_at=now,
        )
        audit_service.record(
            db,
            action="GATE_ENTRY_ACCEPTED",
            entity_type="visit",
            entity_id=visit.visit_id,
            actor_user_id=user.user_id,
            society_id=tenant.society_id,
            after_data={"event_id": str(event.event_id), "gate_id": str(gate_id), "device_id": str(device_id)},
        )
        return res

    def _apply_exit_event(
        self,
        db: Session,
        *,
        existing: GateEvent | None,
        event: GateEventInput,
        user: User,
        tenant: TenantContext,
        gate_id: UUID,
        device_id: UUID,
        digest: str,
        now: datetime,
    ) -> GateEventSyncResult:
        visit = self.repo.get_visit(db, tenant.society_id, event.visit_id, for_update=True)
        if visit is None:
            return self._persist_event(
                db,
                existing=existing,
                event=event,
                society_id=tenant.society_id,
                gate_id=gate_id,
                guard_user_id=user.user_id,
                device_id=device_id,
                digest=digest,
                event_status="rejected",
                reason_code="visit_not_found",
                applied_at=None,
            )

        assert event.entry_event_id is not None
        entry_ev = self.repo.get_gate_event(db, event.entry_event_id)
        if entry_ev is None:
            # Entry hasn't synced yet -> retryable dependency receipt
            return self._persist_event(
                db,
                existing=existing,
                event=event,
                society_id=tenant.society_id,
                gate_id=gate_id,
                guard_user_id=user.user_id,
                device_id=device_id,
                digest=digest,
                event_status="retry",
                reason_code="entry_pending",
                applied_at=None,
            )
        if (
            entry_ev.society_id != tenant.society_id
            or entry_ev.visit_id != visit.visit_id
            or entry_ev.event_type != "ENTRY"
            or entry_ev.status != "accepted"
        ):
            return self._persist_event(
                db,
                existing=existing,
                event=event,
                society_id=tenant.society_id,
                gate_id=gate_id,
                guard_user_id=user.user_id,
                device_id=device_id,
                digest=digest,
                event_status="conflict",
                reason_code="invalid_entry_reference",
                applied_at=None,
            )

        prior_exit = self.repo.get_accepted_event_for_visit(db, tenant.society_id, visit.visit_id, "EXIT")
        if prior_exit is not None or visit.status != "CHECKED_IN":
            return self._persist_event(
                db,
                existing=existing,
                event=event,
                society_id=tenant.society_id,
                gate_id=gate_id,
                guard_user_id=user.user_id,
                device_id=device_id,
                digest=digest,
                event_status="conflict",
                reason_code="competing_exit",
                applied_at=None,
            )

        visit.status = "CHECKED_OUT"
        visit.version += 1
        visit.checked_out_at = event.captured_at
        res = self._persist_event(
            db,
            existing=existing,
            event=event,
            society_id=tenant.society_id,
            gate_id=gate_id,
            guard_user_id=user.user_id,
            device_id=device_id,
            digest=digest,
            event_status="accepted",
            reason_code=None,
            applied_at=now,
        )
        audit_service.record(
            db,
            action="GATE_EXIT_ACCEPTED",
            entity_type="visit",
            entity_id=visit.visit_id,
            actor_user_id=user.user_id,
            society_id=tenant.society_id,
            after_data={"event_id": str(event.event_id), "entry_event_id": str(event.entry_event_id)},
        )
        return res

    def sync_gate_events(
        self,
        db: Session,
        user: User,
        tenant: TenantContext,
        gate_id: UUID,
        data: GateEventSyncRequest,
    ) -> GateEventSyncResponse:
        now = datetime.now(UTC)
        self._verify_guard_gate_device(db, tenant, gate_id, data.device_id, data.device_credential, now)

        results: list[GateEventSyncResult] = []
        for event in data.events:
            try:
                res = self._process_single_event(
                    db,
                    user=user,
                    tenant=tenant,
                    gate_id=gate_id,
                    device_id=data.device_id,
                    event=event,
                    now=now,
                )
                db.commit()
                results.append(res)
            except IntegrityError:
                db.rollback()
                results.append(
                    GateEventSyncResult(
                        event_id=event.event_id,
                        status="conflict",
                        reason_code="concurrent_write_conflict",
                    )
                )
        return GateEventSyncResponse(results=results)

    # ------------------------------------------------------------------
    # 4. Visit History & Supervisor Reconciliation
    # ------------------------------------------------------------------

    def get_visit_history(
        self,
        db: Session,
        user: User,
        tenant: TenantContext,
        visit_id: UUID,
    ) -> VisitHistoryResponse:
        visit = self.repo.get_visit(db, tenant.society_id, visit_id)
        if visit is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Visit not found.")

        is_host = visit.host_user_id == user.user_id
        is_assigned_guard = tenant.membership_id is not None and self.repo.has_active_guard_assignment_for_gate(
            db,
            society_id=tenant.society_id,
            gate_id=visit.gate_id,
            membership_id=tenant.membership_id,
            now=datetime.now(UTC),
        )
        if not (is_host or is_assigned_guard):
            check_tenant_permission(db, tenant, "visitor:audit:read")

        events = self.repo.list_visit_events(db, tenant.society_id, visit.visit_id)
        reconciliations = self.repo.list_visit_reconciliations(db, tenant.society_id, visit.visit_id)

        return VisitHistoryResponse(
            visit_id=visit.visit_id,
            society_id=visit.society_id,
            unit_id=visit.unit_id,
            gate_id=visit.gate_id,
            status=visit.status,
            version=visit.version,
            valid_from=visit.valid_from,
            valid_until=visit.valid_until,
            checked_in_at=visit.checked_in_at,
            checked_out_at=visit.checked_out_at,
            events=[
                VisitHistoryEventItem(
                    event_id=e.event_id,
                    event_type=e.event_type,
                    gate_id=e.gate_id,
                    status=e.status,
                    reason_code=e.reason_code,
                    captured_at=e.captured_at,
                    received_at=e.received_at,
                    applied_at=e.applied_at,
                )
                for e in events
            ],
            reconciliations=[VisitReconciliationItem.model_validate(r) for r in reconciliations],
        )

    def create_reconciliation(
        self,
        db: Session,
        user: User,
        tenant: TenantContext,
        visit_id: UUID,
        data: ReconciliationCreateRequest,
    ) -> ReconciliationResponse:
        visit = self.repo.get_visit(db, tenant.society_id, visit_id, for_update=True)
        if visit is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Visit not found.")
        if visit.version != data.expected_visit_version:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Stale visit version.")

        if data.event_id is not None:
            ev = self.repo.get_gate_event(db, data.event_id)
            if ev is None or ev.society_id != tenant.society_id or ev.visit_id != visit.visit_id:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Referenced gate event not found.")

        now = datetime.now(UTC)
        prev_status = visit.status
        if data.resolution in ("FORCE_CHECK_OUT", "ACCEPT_LATE_EXIT"):
            visit.status = "CHECKED_OUT"
            visit.checked_out_at = visit.checked_out_at or now
        elif data.resolution == "MARK_CANCELLED":
            visit.status = "CANCELLED"
        elif data.resolution == "DISMISS_CONFLICT":
            visit.status = "RECONCILED" if visit.status == "CHECKED_IN" else visit.status
        visit.version += 1

        rec = VisitReconciliation(
            society_id=tenant.society_id,
            visit_id=visit.visit_id,
            event_id=data.event_id,
            actor_user_id=user.user_id,
            expected_visit_version=data.expected_visit_version,
            resolution=data.resolution,
            reason=data.reason.strip(),
        )
        db.add(rec)
        db.flush()

        audit_service.record(
            db,
            action="VISIT_RECONCILED",
            entity_type="visit_reconciliation",
            entity_id=rec.reconciliation_id,
            actor_user_id=user.user_id,
            society_id=tenant.society_id,
            before_data={"status": prev_status, "version": data.expected_visit_version},
            after_data={"status": visit.status, "version": visit.version, "resolution": data.resolution},
        )
        db.commit()
        db.refresh(rec)

        return ReconciliationResponse(
            **VisitReconciliationItem.model_validate(rec).model_dump(),
            visit_status=visit.status,
            visit_version=visit.version,
        )


visitor_service = VisitorService()