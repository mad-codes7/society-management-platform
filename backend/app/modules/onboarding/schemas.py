from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, SecretStr, model_validator

RequestType = Literal["OWNER", "TENANT", "OCCUPANT"]
ApprovalStatus = Literal[
    "DRAFT",
    "SUBMITTED",
    "UNDER_REVIEW",
    "CLARIFICATION_REQUIRED",
    "RESUBMITTED",
    "APPROVED",
    "REJECTED",
]
DocumentType = Literal[
    "IDENTITY_PROOF",
    "OWNERSHIP_PROOF",
    "RENTAL_AGREEMENT",
    "OCCUPANCY_AUTHORIZATION",
    "RELATIONSHIP_PROOF",
    "SUPPORTING_DOCUMENT",
]
VerificationStatus = Literal["PENDING", "VERIFIED", "REJECTED"]


# --- Onboarding: Registration & Property Selection ---


class OnboardingRegisterRequest(BaseModel):
    first_name: str = Field(min_length=1, max_length=75)
    last_name: str = Field(min_length=1, max_length=75)
    email: EmailStr
    mobile: str = Field(min_length=7, max_length=20)
    password: str = Field(min_length=8, max_length=128)


class OnboardingRegisterResponse(BaseModel):
    user_id: UUID


class ResolveSocietyRequest(BaseModel):
    society_code: str | None = Field(default=None, min_length=1, max_length=50)
    invitation_reference: SecretStr | None = Field(default=None, min_length=1, max_length=100)

    @model_validator(mode="after")
    def validate_exactly_one(self) -> ResolveSocietyRequest:
        if bool(self.society_code) == bool(self.invitation_reference):
            raise ValueError("Provide exactly one of society_code or invitation_reference.")
        return self


class ResolveSocietyResponse(BaseModel):
    selection_id: UUID
    society_id: UUID
    society_name: str
    expires_at: datetime


class ResidentInvitationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    unit_id: UUID | None = None
    expires_in_hours: int = Field(default=24, ge=1, le=168, strict=True)


class ResidentInvitationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    invitation_id: UUID
    society_id: UUID
    unit_id: UUID | None
    issued_by_user_id: UUID
    created_at: datetime
    expires_at: datetime
    revoked_at: datetime | None
    redeemed_at: datetime | None
    status: Literal["ACTIVE", "EXPIRED", "REVOKED", "REDEEMED"]


class ResidentInvitationIssued(ResidentInvitationResponse):
    invitation_reference: str = Field(repr=False)


class ResidentInvitationPage(BaseModel):
    items: list[ResidentInvitationResponse]
    total: int
    limit: int
    offset: int


class SelectionBuildingOption(BaseModel):
    building_id: UUID
    name: str


class SelectionUnitOption(BaseModel):
    unit_id: UUID
    unit_number: str


# --- Approvals: Nested Application Payloads ---


class ProfileInput(BaseModel):
    first_name: str = Field(min_length=1, max_length=75)
    last_name: str = Field(min_length=1, max_length=75)
    mobile: str = Field(min_length=7, max_length=20)
    dob: date | None = None
    gender: str | None = Field(default=None, max_length=30)


class OwnershipInput(BaseModel):
    start_date: date
    share_percentage: Decimal = Field(gt=0, le=100)


class LeaseInput(BaseModel):
    owner_reference: str = Field(min_length=1, max_length=150)
    lease_start: date
    lease_end: date | None = None

    @model_validator(mode="after")
    def validate_dates(self) -> LeaseInput:
        if self.lease_end is not None and self.lease_end < self.lease_start:
            raise ValueError("lease_end must be on or after lease_start.")
        return self


class OccupantInput(BaseModel):
    host_reference: str = Field(min_length=1, max_length=150)
    relationship: str = Field(min_length=1, max_length=50)


class FamilyMemberInput(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    relationship: str = Field(min_length=1, max_length=50)
    emergency_contact: bool = False
    app_access_requested: bool = False


class EmergencyContactInput(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    relationship: str = Field(min_length=1, max_length=50)
    mobile: str = Field(min_length=7, max_length=20)
    priority: int | None = Field(default=None, ge=1, le=10)


class ConsentInput(BaseModel):
    identity_verification: bool
    document_review: bool
    notice_version: str | None = Field(default="v1", max_length=30)


# --- Approvals: Applicant & Reviewer Requests ---


class ApprovalDraftCreate(BaseModel):
    selection_id: UUID
    society_id: UUID
    unit_id: UUID
    request_type: RequestType
    profile: ProfileInput | None = None
    occupancy_requested: bool = False
    move_in_date: date | None = None
    ownership: OwnershipInput | None = None
    lease: LeaseInput | None = None
    occupant: OccupantInput | None = None
    family_members: list[FamilyMemberInput] = Field(default_factory=list)
    emergency_contacts: list[EmergencyContactInput] = Field(default_factory=list)
    consent: ConsentInput | None = None


class ApprovalDraftUpdate(BaseModel):
    profile: ProfileInput | None = None
    occupancy_requested: bool | None = None
    move_in_date: date | None = None
    ownership: OwnershipInput | None = None
    lease: LeaseInput | None = None
    occupant: OccupantInput | None = None
    family_members: list[FamilyMemberInput] | None = None
    emergency_contacts: list[EmergencyContactInput] | None = None
    consent: ConsentInput | None = None


class ReviewStartRequest(BaseModel):
    submission_version: int = Field(ge=1)


class ApproveRequest(BaseModel):
    submission_version: int = Field(ge=1)
    remarks: str | None = Field(default=None, max_length=1000)
    reconcile_identity: bool = False


class RejectRequest(BaseModel):
    submission_version: int = Field(ge=1)
    reason: str = Field(min_length=1, max_length=1000)


class ClarificationRequest(BaseModel):
    submission_version: int = Field(ge=1)
    reason: str = Field(min_length=1, max_length=1000)
    requested_corrections: list[str] = Field(min_length=1)


# --- Approvals: Responses ---


class ApprovalResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    request_id: UUID
    society_id: UUID
    unit_id: UUID
    request_type: RequestType
    status: ApprovalStatus
    submission_version: int
    profile_data: dict[str, Any]
    occupancy_requested: bool
    move_in_date: date | None = None
    relationship_data: dict[str, Any]
    family_members_data: list[dict[str, Any]]
    emergency_contacts_data: list[dict[str, Any]]
    consent_data: dict[str, Any]
    review_remarks: str | None = None
    requested_corrections: list[str] | None = None
    identity_match_flagged: bool | None = None
    submitted_at: datetime | None = None
    reviewed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class ApprovalQueueItem(BaseModel):
    request_id: UUID
    applicant_name: str
    request_type: RequestType
    unit_number: str
    status: ApprovalStatus
    submission_version: int
    submitted_at: datetime | None = None


class PaginatedApprovalQueue(BaseModel):
    items: list[ApprovalQueueItem]
    total: int
    limit: int
    offset: int


class PaginatedMyApprovals(BaseModel):
    items: list[ApprovalResponse]
    total: int
    limit: int
    offset: int


class ApprovalHistoryItem(BaseModel):
    action: str
    status: ApprovalStatus
    submission_version: int
    reason: str | None = None
    created_at: datetime


# --- Documents ---


class DocumentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    document_id: UUID
    document_type: DocumentType
    file_name: str
    media_type: str
    file_size_bytes: int
    verification_status: VerificationStatus
    verification_remarks: str | None = None
    version: int
    submission_version: int
    replaces_document_id: UUID | None = None
    uploaded_at: datetime
    verified_at: datetime | None = None


class DocumentDownloadResponse(BaseModel):
    download_url: str
    expires_at: datetime


class DocumentVerifyRequest(BaseModel):
    submission_version: int = Field(ge=1)
    verification_status: Literal["VERIFIED", "REJECTED"]
    remarks: str | None = Field(default=None, max_length=1000)

    @model_validator(mode="after")
    def require_remarks_on_reject(self) -> DocumentVerifyRequest:
        if self.verification_status == "REJECTED" and not (self.remarks and self.remarks.strip()):
            raise ValueError("Remarks are required when rejecting a document.")
        return self