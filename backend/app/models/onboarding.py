from datetime import date, datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class OnboardingSelection(Base, TimestampMixin):
    __tablename__ = "onboarding_selections"
    __table_args__ = (
        CheckConstraint("expires_at > created_at", name="ck_onboarding_selections_expiry"),
        Index("ix_onboarding_selections_user", "user_id", "society_id"),
    )

    selection_id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.user_id"), nullable=False)
    society_id: Mapped[UUID] = mapped_column(ForeignKey("societies.society_id"), nullable=False)
    restricted_building_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("buildings.building_id"), nullable=True
    )
    restricted_unit_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("units.unit_id"), nullable=True
    )
    invitation_reference: Mapped[str | None] = mapped_column(String(100), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ResidentInvitation(Base):
    __tablename__ = "resident_invitations"
    __table_args__ = (
        ForeignKeyConstraint(
            ["society_id", "unit_id"], ["units.society_id", "units.unit_id"],
            name="fk_resident_invitations_society_unit",
        ),
        UniqueConstraint("credential_hash", name="uq_resident_invitations_hash"),
        UniqueConstraint("selection_id", name="uq_resident_invitations_selection"),
        CheckConstraint("expires_at > created_at", name="ck_resident_invitations_expiry"),
        CheckConstraint(
            "(redeemed_at IS NULL) = (selection_id IS NULL) AND "
            "(redeemed_at IS NULL OR revoked_at IS NULL)",
            name="ck_resident_invitations_state",
        ),
        Index("ix_resident_invitations_society_list", "society_id", "created_at", "invitation_id"),
    )

    invitation_id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    society_id: Mapped[UUID] = mapped_column(ForeignKey("societies.society_id"), nullable=False)
    unit_id: Mapped[UUID | None] = mapped_column(nullable=True)
    issued_by_user_id: Mapped[UUID] = mapped_column(ForeignKey("users.user_id"), nullable=False)
    credential_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    redeemed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    selection_id: Mapped[UUID | None] = mapped_column(ForeignKey("onboarding_selections.selection_id"))


class ApprovalRequest(Base, TimestampMixin):
    __tablename__ = "approval_requests"
    __table_args__ = (
        UniqueConstraint("society_id", "request_id", name="uq_approval_requests_society_id"),
        CheckConstraint(
            "request_type IN ('OWNER', 'TENANT', 'OCCUPANT')",
            name="ck_approval_requests_type",
        ),
        CheckConstraint(
            "status IN ('DRAFT', 'SUBMITTED', 'UNDER_REVIEW', 'CLARIFICATION_REQUIRED', 'RESUBMITTED', 'APPROVED', 'REJECTED')",
            name="ck_approval_requests_status",
        ),
        CheckConstraint("submission_version >= 1", name="ck_approval_requests_version"),
        Index(
            "uq_approval_requests_active_per_unit",
            "requester_user_id",
            "society_id",
            "unit_id",
            "request_type",
            unique=True,
            postgresql_where=text("status NOT IN ('APPROVED', 'REJECTED')"),
        ),
        Index(
            "ix_approval_requests_society_queue",
            "society_id",
            "status",
            "submitted_at",
            "request_id",
        ),
        Index("ix_approval_requests_requester", "requester_user_id", "status"),
    )

    request_id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    society_id: Mapped[UUID] = mapped_column(ForeignKey("societies.society_id"), nullable=False)
    unit_id: Mapped[UUID] = mapped_column(ForeignKey("units.unit_id"), nullable=False)
    selection_id: Mapped[UUID] = mapped_column(
        ForeignKey("onboarding_selections.selection_id"), nullable=False
    )
    requester_user_id: Mapped[UUID] = mapped_column(ForeignKey("users.user_id"), nullable=False)
    request_type: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(30), server_default="DRAFT", nullable=False)
    submission_version: Mapped[int] = mapped_column(Integer, server_default="1", nullable=False)

    profile_data: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'::jsonb"), nullable=False)
    occupancy_requested: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), nullable=False)
    move_in_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    relationship_data: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'::jsonb"), nullable=False)
    family_members_data: Mapped[list] = mapped_column(JSONB, server_default=text("'[]'::jsonb"), nullable=False)
    emergency_contacts_data: Mapped[list] = mapped_column(JSONB, server_default=text("'[]'::jsonb"), nullable=False)
    consent_data: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'::jsonb"), nullable=False)
    submitted_snapshot: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    identity_match_flagged: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), nullable=False)
    resolved_person_id: Mapped[UUID | None] = mapped_column(ForeignKey("persons.person_id"), nullable=True)
    reviewer_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.user_id"), nullable=True)
    review_remarks: Mapped[str | None] = mapped_column(Text, nullable=True)
    requested_corrections: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ApprovalDocument(Base, TimestampMixin):
    __tablename__ = "approval_documents"
    __table_args__ = (
        ForeignKeyConstraint(
            ["society_id", "request_id"],
            ["approval_requests.society_id", "approval_requests.request_id"],
            name="fk_approval_documents_request",
        ),
        UniqueConstraint("storage_key", name="uq_approval_documents_storage_key"),
        CheckConstraint(
            "document_type IN ('IDENTITY_PROOF', 'OWNERSHIP_PROOF', 'RENTAL_AGREEMENT', 'OCCUPANCY_AUTHORIZATION', 'RELATIONSHIP_PROOF', 'SUPPORTING_DOCUMENT')",
            name="ck_approval_documents_type",
        ),
        CheckConstraint(
            "verification_status IN ('PENDING', 'VERIFIED', 'REJECTED')",
            name="ck_approval_documents_status",
        ),
        CheckConstraint("file_size_bytes > 0", name="ck_approval_documents_size"),
        CheckConstraint("version >= 1", name="ck_approval_documents_version"),
        CheckConstraint("submission_version >= 1", name="ck_approval_documents_sub_version"),
        Index("ix_approval_documents_request", "society_id", "request_id"),
    )

    document_id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    society_id: Mapped[UUID] = mapped_column(nullable=False)
    request_id: Mapped[UUID] = mapped_column(nullable=False)
    document_type: Mapped[str] = mapped_column(String(40), nullable=False)
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(512), nullable=False)
    media_type: Mapped[str] = mapped_column(String(100), nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    version: Mapped[int] = mapped_column(Integer, server_default="1", nullable=False)
    replaces_document_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("approval_documents.document_id"), nullable=True
    )
    submission_version: Mapped[int] = mapped_column(Integer, server_default="1", nullable=False)

    verification_status: Mapped[str] = mapped_column(String(20), server_default="PENDING", nullable=False)
    verification_remarks: Mapped[str | None] = mapped_column(Text, nullable=True)
    verified_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.user_id"), nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    uploaded_by_user_id: Mapped[UUID] = mapped_column(ForeignKey("users.user_id"), nullable=False)
    uploaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class ApprovalHistory(Base):
    __tablename__ = "approval_history"
    __table_args__ = (
        ForeignKeyConstraint(
            ["society_id", "request_id"],
            ["approval_requests.society_id", "approval_requests.request_id"],
            name="fk_approval_history_request",
        ),
        Index("ix_approval_history_request_created", "society_id", "request_id", "created_at"),
    )

    history_id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    society_id: Mapped[UUID] = mapped_column(nullable=False)
    request_id: Mapped[UUID] = mapped_column(nullable=False)
    actor_user_id: Mapped[UUID] = mapped_column(ForeignKey("users.user_id"), nullable=False)
    action: Mapped[str] = mapped_column(String(50), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(30), nullable=True)
    to_status: Mapped[str] = mapped_column(String(30), nullable=False)
    submission_version: Mapped[int] = mapped_column(Integer, nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    metadata_json: Mapped[dict] = mapped_column(JSONB, server_default=text("'{}'::jsonb"), nullable=False)
    is_applicant_visible: Mapped[bool] = mapped_column(Boolean, server_default=text("true"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class ApprovalIdempotencyKey(Base):
    __tablename__ = "approval_idempotency_keys"
    __table_args__ = (
        UniqueConstraint(
            "actor_user_id",
            "operation",
            "target_id",
            "idempotency_key",
            name="uq_approval_idempotency_scope",
        ),
    )

    idempotency_record_id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    actor_user_id: Mapped[UUID] = mapped_column(ForeignKey("users.user_id"), nullable=False)
    operation: Mapped[str] = mapped_column(String(60), nullable=False)
    target_id: Mapped[str] = mapped_column(String(128), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    response_status_code: Mapped[int] = mapped_column(Integer, nullable=False)
    response_body: Mapped[dict] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )