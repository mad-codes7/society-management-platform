from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, model_validator

InvitationStatus = Literal["DRAFT", "APPROVED", "CANCELLED", "REDEEMED", "EXPIRED"]
VisitStatus = Literal["SCHEDULED", "CHECKED_IN", "CHECKED_OUT", "CANCELLED", "RECONCILED"]
PassStatus = Literal["ACTIVE", "REVOKED", "EXPIRED"]
GateEventType = Literal["ENTRY", "EXIT"]
GateEventStatus = Literal["accepted", "duplicate", "retry", "rejected", "conflict"]
ReconciliationResolution = Literal[
    "FORCE_CHECK_OUT", "DISMISS_CONFLICT", "MARK_CANCELLED", "ACCEPT_LATE_EXIT"
]


# --- Invitations ---


class InvitationCreateRequest(BaseModel):
    unit_id: UUID
    gate_id: UUID
    visitor_name_hint: str | None = Field(default=None, max_length=150)
    purpose: str | None = Field(default=None, max_length=200)
    valid_from: datetime
    valid_until: datetime

    @model_validator(mode="after")
    def validate_window(self) -> InvitationCreateRequest:
        if self.valid_until <= self.valid_from:
            raise ValueError("valid_until must be after valid_from.")
        return self


class InvitationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    invitation_id: UUID
    society_id: UUID
    unit_id: UUID
    gate_id: UUID
    host_user_id: UUID
    visitor_name_hint: str | None = None
    purpose: str | None = None
    valid_from: datetime
    valid_until: datetime
    status: InvitationStatus
    version: int
    approved_at: datetime | None = None
    cancelled_at: datetime | None = None
    cancel_reason_code: str | None = None
    redeemed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class InvitationApproveRequest(BaseModel):
    expected_version: int = Field(ge=1)


class InvitationApproveResponse(InvitationResponse):
    invitation_credential: str
    credential_expires_at: datetime


class InvitationCancelRequest(BaseModel):
    expected_version: int = Field(ge=1)
    reason_code: str = Field(min_length=1, max_length=50)


# --- Visitor Request Redemption & Pass Issuance ---


class VisitorRequestCreate(BaseModel):
    invitation_credential: str = Field(min_length=16, max_length=256)
    visitor_name: str = Field(min_length=1, max_length=150)
    visitor_mobile: str = Field(min_length=7, max_length=20)
    visitor_email: EmailStr | None = None
    purpose: str | None = Field(default=None, max_length=200)


class VisitorRequestResponse(BaseModel):
    visit_id: UUID
    pass_id: UUID
    pass_version: int
    society_id: UUID
    gate_id: UUID
    status: VisitStatus
    valid_from: datetime
    valid_until: datetime
    signed_qr: str


class PassRevokeRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=100)


class PassResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    pass_id: UUID
    society_id: UUID
    visit_id: UUID
    gate_id: UUID
    pass_version: int
    status: PassStatus
    valid_from: datetime
    valid_until: datetime
    revoked_at: datetime | None = None
    revoke_reason: str | None = None


# --- Guard Gate Operations: Snapshot, Verify, Sync ---


class DeviceProofRequest(BaseModel):
    device_id: UUID
    device_credential: str = Field(min_length=8, max_length=256)


class RevokedPassEntry(BaseModel):
    pass_id: UUID
    pass_version: int
    revoked_at: datetime


class OfflineSnapshotResponse(BaseModel):
    snapshot_id: UUID
    society_id: UUID
    gate_id: UUID
    device_id: UUID
    guard_user_id: UUID
    server_time: datetime
    offline_lease_expires_at: datetime
    max_offline_minutes: int
    max_batch_size: int
    qr_verification_kid: str
    assignment_lease_token: str
    revoked_passes: list[RevokedPassEntry]


class PassVerifyRequest(DeviceProofRequest):
    signed_qr: str = Field(min_length=16, max_length=2048)


class PassVerifyResponse(BaseModel):
    valid: bool
    decision: Literal["ALLOW", "DENY"]
    reason_code: str
    visit_id: UUID | None = None
    pass_id: UUID | None = None
    pass_version: int | None = None
    visit_status: VisitStatus | None = None
    valid_until: datetime | None = None


class GateEventInput(BaseModel):
    event_id: UUID
    device_seq: int = Field(ge=1)
    type: GateEventType
    entry_event_id: UUID | None = None
    visit_id: UUID
    pass_id: UUID
    pass_version: int = Field(ge=1)
    snapshot_id: UUID | None = None
    captured_at: datetime
    elapsed_ms: int = Field(default=0, ge=0)
    qr_proof: str | None = Field(default=None, max_length=2048)

    @model_validator(mode="after")
    def validate_event_fields(self) -> GateEventInput:
        if self.type == "ENTRY" and not self.qr_proof:
            raise ValueError("qr_proof is required for ENTRY events.")
        if self.type == "EXIT" and self.entry_event_id is None:
            raise ValueError("entry_event_id is required for EXIT events.")
        return self


class GateEventSyncRequest(DeviceProofRequest):
    events: list[GateEventInput] = Field(min_length=1, max_length=50)


class GateEventSyncResult(BaseModel):
    event_id: UUID
    status: GateEventStatus
    reason_code: str | None = None
    applied_at: datetime | None = None


class GateEventSyncResponse(BaseModel):
    results: list[GateEventSyncResult]


# --- Visit History & Supervisor Reconciliation ---


class VisitHistoryEventItem(BaseModel):
    event_id: UUID
    event_type: GateEventType
    gate_id: UUID
    status: GateEventStatus
    reason_code: str | None = None
    captured_at: datetime
    received_at: datetime
    applied_at: datetime | None = None


class VisitReconciliationItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    reconciliation_id: UUID
    event_id: UUID | None = None
    actor_user_id: UUID
    expected_visit_version: int
    resolution: ReconciliationResolution
    reason: str
    created_at: datetime


class VisitHistoryResponse(BaseModel):
    visit_id: UUID
    society_id: UUID
    unit_id: UUID
    gate_id: UUID
    status: VisitStatus
    version: int
    valid_from: datetime
    valid_until: datetime
    checked_in_at: datetime | None = None
    checked_out_at: datetime | None = None
    events: list[VisitHistoryEventItem]
    reconciliations: list[VisitReconciliationItem]


class ReconciliationCreateRequest(BaseModel):
    event_id: UUID | None = None
    expected_visit_version: int = Field(ge=1)
    resolution: ReconciliationResolution
    reason: str = Field(min_length=3, max_length=1000)


class ReconciliationResponse(VisitReconciliationItem):
    visit_status: VisitStatus
    visit_version: int
    metadata: dict[str, Any] = Field(default_factory=dict)