from __future__ import annotations

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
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


class VisitorInvitation(Base, TimestampMixin):
    __tablename__ = "visitor_invitations"
    __table_args__ = (
        UniqueConstraint("society_id", "invitation_id", name="uq_visitor_invitations_society_id"),
        ForeignKeyConstraint(
            ["society_id", "gate_id"],
            ["gates.society_id", "gates.gate_id"],
            name="fk_visitor_invitations_gate",
        ),
        CheckConstraint(
            "status IN ('DRAFT', 'APPROVED', 'CANCELLED', 'REDEEMED', 'EXPIRED')",
            name="ck_visitor_invitations_status",
        ),
        CheckConstraint("valid_until > valid_from", name="ck_visitor_invitations_window"),
        CheckConstraint("version >= 1", name="ck_visitor_invitations_version"),
        Index("ix_visitor_invitations_society_unit", "society_id", "unit_id", "status"),
        Index("ix_visitor_invitations_credential_hash", "credential_hash", unique=True),
    )

    invitation_id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    society_id: Mapped[UUID] = mapped_column(ForeignKey("societies.society_id"), nullable=False)
    unit_id: Mapped[UUID] = mapped_column(ForeignKey("units.unit_id"), nullable=False)
    gate_id: Mapped[UUID] = mapped_column(nullable=False)
    host_user_id: Mapped[UUID] = mapped_column(ForeignKey("users.user_id"), nullable=False)

    visitor_name_hint: Mapped[str | None] = mapped_column(String(150), nullable=True)
    purpose: Mapped[str | None] = mapped_column(String(200), nullable=True)
    valid_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    valid_until: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    status: Mapped[str] = mapped_column(String(20), server_default="DRAFT", nullable=False)
    version: Mapped[int] = mapped_column(Integer, server_default="1", nullable=False)

    credential_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    credential_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    approved_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.user_id"), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancelled_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.user_id"), nullable=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancel_reason_code: Mapped[str | None] = mapped_column(String(50), nullable=True)
    redeemed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Visit(Base, TimestampMixin):
    __tablename__ = "visits"
    __table_args__ = (
        UniqueConstraint("society_id", "visit_id", name="uq_visits_society_id"),
        ForeignKeyConstraint(
            ["society_id", "invitation_id"],
            ["visitor_invitations.society_id", "visitor_invitations.invitation_id"],
            name="fk_visits_invitation",
        ),
        ForeignKeyConstraint(
            ["society_id", "gate_id"],
            ["gates.society_id", "gates.gate_id"],
            name="fk_visits_gate",
        ),
        CheckConstraint(
            "status IN ('SCHEDULED', 'CHECKED_IN', 'CHECKED_OUT', 'CANCELLED', 'RECONCILED')",
            name="ck_visits_status",
        ),
        CheckConstraint("valid_until > valid_from", name="ck_visits_window"),
        CheckConstraint("version >= 1", name="ck_visits_version"),
        Index("ix_visits_society_status", "society_id", "status", "valid_from"),
        Index("ix_visits_society_unit", "society_id", "unit_id"),
    )

    visit_id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    society_id: Mapped[UUID] = mapped_column(ForeignKey("societies.society_id"), nullable=False)
    invitation_id: Mapped[UUID | None] = mapped_column(nullable=True)
    unit_id: Mapped[UUID] = mapped_column(ForeignKey("units.unit_id"), nullable=False)
    gate_id: Mapped[UUID] = mapped_column(nullable=False)
    host_user_id: Mapped[UUID] = mapped_column(ForeignKey("users.user_id"), nullable=False)

    visitor_name: Mapped[str] = mapped_column(String(150), nullable=False)
    visitor_mobile: Mapped[str] = mapped_column(String(20), nullable=False)
    visitor_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    purpose: Mapped[str | None] = mapped_column(String(200), nullable=True)

    status: Mapped[str] = mapped_column(String(20), server_default="SCHEDULED", nullable=False)
    version: Mapped[int] = mapped_column(Integer, server_default="1", nullable=False)
    valid_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    valid_until: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    checked_in_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    checked_out_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class VisitorPass(Base, TimestampMixin):
    __tablename__ = "visitor_passes"
    __table_args__ = (
        UniqueConstraint("society_id", "pass_id", name="uq_visitor_passes_society_id"),
        UniqueConstraint("society_id", "visit_id", "pass_version", name="uq_visitor_passes_visit_version"),
        ForeignKeyConstraint(
            ["society_id", "visit_id"],
            ["visits.society_id", "visits.visit_id"],
            name="fk_visitor_passes_visit",
        ),
        ForeignKeyConstraint(
            ["society_id", "gate_id"],
            ["gates.society_id", "gates.gate_id"],
            name="fk_visitor_passes_gate",
        ),
        CheckConstraint("status IN ('ACTIVE', 'REVOKED', 'EXPIRED')", name="ck_visitor_passes_status"),
        CheckConstraint("valid_until > valid_from", name="ck_visitor_passes_window"),
        CheckConstraint("pass_version >= 1", name="ck_visitor_passes_version"),
        Index("ix_visitor_passes_visit", "society_id", "visit_id"),
    )

    pass_id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    society_id: Mapped[UUID] = mapped_column(ForeignKey("societies.society_id"), nullable=False)
    visit_id: Mapped[UUID] = mapped_column(nullable=False)
    gate_id: Mapped[UUID] = mapped_column(nullable=False)
    pass_version: Mapped[int] = mapped_column(Integer, server_default="1", nullable=False)
    qr_kid: Mapped[str] = mapped_column(String(64), nullable=False)

    status: Mapped[str] = mapped_column(String(20), server_default="ACTIVE", nullable=False)
    valid_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    valid_until: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_by_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.user_id"), nullable=True)
    revoke_reason: Mapped[str | None] = mapped_column(String(100), nullable=True)


class GateEvent(Base):
    """Append-only receipts ledger for online and offline gate observations."""

    __tablename__ = "gate_events"
    __table_args__ = (
        UniqueConstraint("device_id", "device_seq", name="uq_gate_events_device_seq"),
        ForeignKeyConstraint(
            ["society_id", "gate_id"],
            ["gates.society_id", "gates.gate_id"],
            name="fk_gate_events_gate",
        ),
        CheckConstraint("event_type IN ('ENTRY', 'EXIT')", name="ck_gate_events_type"),
        CheckConstraint(
            "status IN ('accepted', 'duplicate', 'retry', 'rejected', 'conflict')",
            name="ck_gate_events_status",
        ),
        CheckConstraint("device_seq >= 1", name="ck_gate_events_device_seq"),
        CheckConstraint("elapsed_ms >= 0", name="ck_gate_events_elapsed_ms"),
        Index(
            "uq_gate_events_accepted_visit_type",
            "society_id",
            "visit_id",
            "event_type",
            unique=True,
            postgresql_where=text("status = 'accepted' AND visit_id IS NOT NULL"),
        ),
        Index("ix_gate_events_society_visit", "society_id", "visit_id", "received_at"),
        Index("ix_gate_events_society_gate", "society_id", "gate_id", "received_at"),
    )

    event_id: Mapped[UUID] = mapped_column(primary_key=True)
    society_id: Mapped[UUID] = mapped_column(ForeignKey("societies.society_id"), nullable=False)
    gate_id: Mapped[UUID] = mapped_column(nullable=False)
    guard_user_id: Mapped[UUID] = mapped_column(ForeignKey("users.user_id"), nullable=False)
    device_id: Mapped[UUID] = mapped_column(ForeignKey("guard_devices.device_id"), nullable=False)
    device_seq: Mapped[int] = mapped_column(BigInteger, nullable=False)

    event_type: Mapped[str] = mapped_column(String(10), nullable=False)
    entry_event_id: Mapped[UUID | None] = mapped_column(nullable=True)

    # Submitted / resolved target identifiers
    visit_id: Mapped[UUID | None] = mapped_column(nullable=True)
    pass_id: Mapped[UUID | None] = mapped_column(nullable=True)
    pass_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    snapshot_id: Mapped[UUID | None] = mapped_column(nullable=True)

    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    elapsed_ms: Mapped[int] = mapped_column(BigInteger, server_default="0", nullable=False)
    payload_digest: Mapped[str] = mapped_column(String(64), nullable=False)

    status: Mapped[str] = mapped_column(String(20), nullable=False)
    reason_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class VisitReconciliation(Base):
    __tablename__ = "visit_reconciliations"
    __table_args__ = (
        ForeignKeyConstraint(
            ["society_id", "visit_id"],
            ["visits.society_id", "visits.visit_id"],
            name="fk_visit_reconciliations_visit",
        ),
        CheckConstraint(
            "resolution IN ('FORCE_CHECK_OUT', 'DISMISS_CONFLICT', 'MARK_CANCELLED', 'ACCEPT_LATE_EXIT')",
            name="ck_visit_reconciliations_resolution",
        ),
        Index("ix_visit_reconciliations_visit", "society_id", "visit_id", "created_at"),
    )

    reconciliation_id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    society_id: Mapped[UUID] = mapped_column(ForeignKey("societies.society_id"), nullable=False)
    visit_id: Mapped[UUID] = mapped_column(nullable=False)
    event_id: Mapped[UUID | None] = mapped_column(ForeignKey("gate_events.event_id"), nullable=True)
    actor_user_id: Mapped[UUID] = mapped_column(ForeignKey("users.user_id"), nullable=False)
    expected_visit_version: Mapped[int] = mapped_column(Integer, nullable=False)
    resolution: Mapped[str] = mapped_column(String(30), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class VisitorIdempotencyKey(Base):
    __tablename__ = "visitor_idempotency_keys"
    __table_args__ = (
        UniqueConstraint(
            "actor_scope",
            "operation",
            "target_id",
            "idempotency_key",
            name="uq_visitor_idempotency_scope",
        ),
    )

    idempotency_record_id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    actor_scope: Mapped[str] = mapped_column(String(128), nullable=False)
    operation: Mapped[str] = mapped_column(String(60), nullable=False)
    target_id: Mapped[str] = mapped_column(String(128), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    response_status_code: Mapped[int] = mapped_column(Integer, nullable=False)
    response_body: Mapped[dict] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )