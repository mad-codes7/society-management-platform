"""Add visitor invitations, visits, passes, append-only gate events, reconciliations, and idempotency keys.

Revision ID: 7b8c9d0e1f2a
Revises: 3d7ab42e91c6
Create Date: 2026-12-31 23:59:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "7b8c9d0e1f2a"
down_revision: str | Sequence[str] | None = "ce71ab42d905"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "visitor_invitations",
        sa.Column("invitation_id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("society_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("societies.society_id"), nullable=False),
        sa.Column("unit_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("units.unit_id"), nullable=False),
        sa.Column("gate_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("host_user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.user_id"), nullable=False),
        sa.Column("visitor_name_hint", sa.String(length=150), nullable=True),
        sa.Column("purpose", sa.String(length=200), nullable=True),
        sa.Column("valid_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("valid_until", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=20), server_default="DRAFT", nullable=False),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("credential_hash", sa.String(length=64), nullable=True),
        sa.Column("credential_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("approved_by_user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.user_id"), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_by_user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.user_id"), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancel_reason_code", sa.String(length=50), nullable=True),
        sa.Column("redeemed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.UniqueConstraint("society_id", "invitation_id", name="uq_visitor_invitations_society_id"),
        sa.ForeignKeyConstraint(
            ["society_id", "gate_id"],
            ["gates.society_id", "gates.gate_id"],
            name="fk_visitor_invitations_gate",
        ),
        sa.CheckConstraint(
            "status IN ('DRAFT', 'APPROVED', 'CANCELLED', 'REDEEMED', 'EXPIRED')",
            name="ck_visitor_invitations_status",
        ),
        sa.CheckConstraint("valid_until > valid_from", name="ck_visitor_invitations_window"),
        sa.CheckConstraint("version >= 1", name="ck_visitor_invitations_version"),
    )
    op.create_index("ix_visitor_invitations_society_unit", "visitor_invitations", ["society_id", "unit_id", "status"])
    op.create_index("ix_visitor_invitations_credential_hash", "visitor_invitations", ["credential_hash"], unique=True)

    op.create_table(
        "visits",
        sa.Column("visit_id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("society_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("societies.society_id"), nullable=False),
        sa.Column("invitation_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("unit_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("units.unit_id"), nullable=False),
        sa.Column("gate_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("host_user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.user_id"), nullable=False),
        sa.Column("visitor_name", sa.String(length=150), nullable=False),
        sa.Column("visitor_mobile", sa.String(length=20), nullable=False),
        sa.Column("visitor_email", sa.String(length=255), nullable=True),
        sa.Column("purpose", sa.String(length=200), nullable=True),
        sa.Column("status", sa.String(length=20), server_default="SCHEDULED", nullable=False),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("valid_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("valid_until", sa.DateTime(timezone=True), nullable=False),
        sa.Column("checked_in_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("checked_out_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.UniqueConstraint("society_id", "visit_id", name="uq_visits_society_id"),
        sa.ForeignKeyConstraint(
            ["society_id", "invitation_id"],
            ["visitor_invitations.society_id", "visitor_invitations.invitation_id"],
            name="fk_visits_invitation",
        ),
        sa.ForeignKeyConstraint(
            ["society_id", "gate_id"],
            ["gates.society_id", "gates.gate_id"],
            name="fk_visits_gate",
        ),
        sa.CheckConstraint(
            "status IN ('SCHEDULED', 'CHECKED_IN', 'CHECKED_OUT', 'CANCELLED', 'RECONCILED')",
            name="ck_visits_status",
        ),
        sa.CheckConstraint("valid_until > valid_from", name="ck_visits_window"),
        sa.CheckConstraint("version >= 1", name="ck_visits_version"),
    )
    op.create_index("ix_visits_society_status", "visits", ["society_id", "status", "valid_from"])
    op.create_index("ix_visits_society_unit", "visits", ["society_id", "unit_id"])

    op.create_table(
        "visitor_passes",
        sa.Column("pass_id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("society_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("societies.society_id"), nullable=False),
        sa.Column("visit_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("gate_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("pass_version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("qr_kid", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=20), server_default="ACTIVE", nullable=False),
        sa.Column("valid_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("valid_until", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_by_user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.user_id"), nullable=True),
        sa.Column("revoke_reason", sa.String(length=100), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.UniqueConstraint("society_id", "pass_id", name="uq_visitor_passes_society_id"),
        sa.UniqueConstraint("society_id", "visit_id", "pass_version", name="uq_visitor_passes_visit_version"),
        sa.ForeignKeyConstraint(
            ["society_id", "visit_id"],
            ["visits.society_id", "visits.visit_id"],
            name="fk_visitor_passes_visit",
        ),
        sa.ForeignKeyConstraint(
            ["society_id", "gate_id"],
            ["gates.society_id", "gates.gate_id"],
            name="fk_visitor_passes_gate",
        ),
        sa.CheckConstraint("status IN ('ACTIVE', 'REVOKED', 'EXPIRED')", name="ck_visitor_passes_status"),
        sa.CheckConstraint("valid_until > valid_from", name="ck_visitor_passes_window"),
        sa.CheckConstraint("pass_version >= 1", name="ck_visitor_passes_version"),
    )
    op.create_index("ix_visitor_passes_visit", "visitor_passes", ["society_id", "visit_id"])

    op.create_table(
        "gate_events",
        sa.Column("event_id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("society_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("societies.society_id"), nullable=False),
        sa.Column("gate_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("guard_user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.user_id"), nullable=False),
        sa.Column("device_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("guard_devices.device_id"), nullable=False),
        sa.Column("device_seq", sa.BigInteger(), nullable=False),
        sa.Column("event_type", sa.String(length=10), nullable=False),
        sa.Column("entry_event_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("visit_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("pass_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("pass_version", sa.Integer(), nullable=True),
        sa.Column("snapshot_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("elapsed_ms", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("payload_digest", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("reason_code", sa.String(length=64), nullable=True),
        sa.Column("received_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("applied_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("device_id", "device_seq", name="uq_gate_events_device_seq"),
        sa.ForeignKeyConstraint(
            ["society_id", "gate_id"],
            ["gates.society_id", "gates.gate_id"],
            name="fk_gate_events_gate",
        ),
        sa.CheckConstraint("event_type IN ('ENTRY', 'EXIT')", name="ck_gate_events_type"),
        sa.CheckConstraint(
            "status IN ('accepted', 'duplicate', 'retry', 'rejected', 'conflict')",
            name="ck_gate_events_status",
        ),
        sa.CheckConstraint("device_seq >= 1", name="ck_gate_events_device_seq"),
        sa.CheckConstraint("elapsed_ms >= 0", name="ck_gate_events_elapsed_ms"),
    )
    op.create_index(
        "uq_gate_events_accepted_visit_type",
        "gate_events",
        ["society_id", "visit_id", "event_type"],
        unique=True,
        postgresql_where=sa.text("status = 'accepted' AND visit_id IS NOT NULL"),
    )
    op.create_index("ix_gate_events_society_visit", "gate_events", ["society_id", "visit_id", "received_at"])
    op.create_index("ix_gate_events_society_gate", "gate_events", ["society_id", "gate_id", "received_at"])

    op.create_table(
        "visit_reconciliations",
        sa.Column("reconciliation_id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("society_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("societies.society_id"), nullable=False),
        sa.Column("visit_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("event_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("gate_events.event_id"), nullable=True),
        sa.Column("actor_user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.user_id"), nullable=False),
        sa.Column("expected_visit_version", sa.Integer(), nullable=False),
        sa.Column("resolution", sa.String(length=30), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["society_id", "visit_id"],
            ["visits.society_id", "visits.visit_id"],
            name="fk_visit_reconciliations_visit",
        ),
        sa.CheckConstraint(
            "resolution IN ('FORCE_CHECK_OUT', 'DISMISS_CONFLICT', 'MARK_CANCELLED', 'ACCEPT_LATE_EXIT')",
            name="ck_visit_reconciliations_resolution",
        ),
    )
    op.create_index("ix_visit_reconciliations_visit", "visit_reconciliations", ["society_id", "visit_id", "created_at"])

    op.create_table(
        "visitor_idempotency_keys",
        sa.Column("idempotency_record_id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("actor_scope", sa.String(length=128), nullable=False),
        sa.Column("operation", sa.String(length=60), nullable=False),
        sa.Column("target_id", sa.String(length=128), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("response_status_code", sa.Integer(), nullable=False),
        sa.Column("response_body", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.UniqueConstraint(
            "actor_scope",
            "operation",
            "target_id",
            "idempotency_key",
            name="uq_visitor_idempotency_scope",
        ),
    )


def downgrade() -> None:
    op.drop_table("visitor_idempotency_keys")
    op.drop_table("visit_reconciliations")
    op.drop_table("gate_events")
    op.drop_table("visitor_passes")
    op.drop_table("visits")
    op.drop_table("visitor_invitations")