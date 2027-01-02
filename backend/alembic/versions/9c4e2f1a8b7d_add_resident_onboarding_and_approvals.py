"""Add resident onboarding and approval workflow tables."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "9c4e2f1a8b7d"
down_revision = "3d7ab42e91c6"
branch_labels = None
depends_on = None


def timestamps():
    return (
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )


def upgrade() -> None:
    op.create_table(
        "onboarding_selections",
        sa.Column("selection_id", sa.Uuid(), primary_key=True),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.user_id"), nullable=False),
        sa.Column("society_id", sa.Uuid(), sa.ForeignKey("societies.society_id"), nullable=False),
        sa.Column("restricted_building_id", sa.Uuid(), sa.ForeignKey("buildings.building_id"), nullable=True),
        sa.Column("restricted_unit_id", sa.Uuid(), sa.ForeignKey("units.unit_id"), nullable=True),
        sa.Column("invitation_reference", sa.String(100), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        *timestamps(),
        sa.CheckConstraint("expires_at > created_at", name="ck_onboarding_selections_expiry"),
    )
    op.create_index("ix_onboarding_selections_user", "onboarding_selections", ["user_id", "society_id"])

    op.create_table(
        "approval_requests",
        sa.Column("request_id", sa.Uuid(), primary_key=True),
        sa.Column("society_id", sa.Uuid(), sa.ForeignKey("societies.society_id"), nullable=False),
        sa.Column("unit_id", sa.Uuid(), sa.ForeignKey("units.unit_id"), nullable=False),
        sa.Column("selection_id", sa.Uuid(), sa.ForeignKey("onboarding_selections.selection_id"), nullable=False),
        sa.Column("requester_user_id", sa.Uuid(), sa.ForeignKey("users.user_id"), nullable=False),
        sa.Column("request_type", sa.String(20), nullable=False),
        sa.Column("status", sa.String(30), server_default="DRAFT", nullable=False),
        sa.Column("submission_version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("profile_data", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("occupancy_requested", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("move_in_date", sa.Date(), nullable=True),
        sa.Column("relationship_data", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("family_members_data", postgresql.JSONB(), server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column("emergency_contacts_data", postgresql.JSONB(), server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column("consent_data", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("submitted_snapshot", postgresql.JSONB(), nullable=True),
        sa.Column("identity_match_flagged", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("resolved_person_id", sa.Uuid(), sa.ForeignKey("persons.person_id"), nullable=True),
        sa.Column("reviewer_user_id", sa.Uuid(), sa.ForeignKey("users.user_id"), nullable=True),
        sa.Column("review_remarks", sa.Text(), nullable=True),
        sa.Column("requested_corrections", postgresql.JSONB(), nullable=True),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        *timestamps(),
        sa.UniqueConstraint("society_id", "request_id", name="uq_approval_requests_society_id"),
        sa.CheckConstraint("request_type IN ('OWNER', 'TENANT', 'OCCUPANT')", name="ck_approval_requests_type"),
        sa.CheckConstraint(
            "status IN ('DRAFT', 'SUBMITTED', 'UNDER_REVIEW', 'CLARIFICATION_REQUIRED', 'RESUBMITTED', 'APPROVED', 'REJECTED')",
            name="ck_approval_requests_status",
        ),
        sa.CheckConstraint("submission_version >= 1", name="ck_approval_requests_version"),
    )
    op.create_index(
        "uq_approval_requests_active_per_unit",
        "approval_requests",
        ["requester_user_id", "society_id", "unit_id", "request_type"],
        unique=True,
        postgresql_where=sa.text("status NOT IN ('APPROVED', 'REJECTED')"),
    )
    op.create_index(
        "ix_approval_requests_society_queue",
        "approval_requests",
        ["society_id", "status", "submitted_at", "request_id"],
    )
    op.create_index("ix_approval_requests_requester", "approval_requests", ["requester_user_id", "status"])

    op.create_table(
        "approval_documents",
        sa.Column("document_id", sa.Uuid(), primary_key=True),
        sa.Column("society_id", sa.Uuid(), nullable=False),
        sa.Column("request_id", sa.Uuid(), nullable=False),
        sa.Column("document_type", sa.String(40), nullable=False),
        sa.Column("file_name", sa.String(255), nullable=False),
        sa.Column("storage_key", sa.String(512), nullable=False),
        sa.Column("media_type", sa.String(100), nullable=False),
        sa.Column("file_size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("replaces_document_id", sa.Uuid(), sa.ForeignKey("approval_documents.document_id"), nullable=True),
        sa.Column("submission_version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("verification_status", sa.String(20), server_default="PENDING", nullable=False),
        sa.Column("verification_remarks", sa.Text(), nullable=True),
        sa.Column("verified_by_user_id", sa.Uuid(), sa.ForeignKey("users.user_id"), nullable=True),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("uploaded_by_user_id", sa.Uuid(), sa.ForeignKey("users.user_id"), nullable=False),
        sa.Column("uploaded_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        *timestamps(),
        sa.ForeignKeyConstraint(
            ["society_id", "request_id"],
            ["approval_requests.society_id", "approval_requests.request_id"],
            name="fk_approval_documents_request",
        ),
        sa.UniqueConstraint("storage_key", name="uq_approval_documents_storage_key"),
        sa.CheckConstraint(
            "document_type IN ('IDENTITY_PROOF', 'OWNERSHIP_PROOF', 'RENTAL_AGREEMENT', 'OCCUPANCY_AUTHORIZATION', 'RELATIONSHIP_PROOF', 'SUPPORTING_DOCUMENT')",
            name="ck_approval_documents_type",
        ),
        sa.CheckConstraint(
            "verification_status IN ('PENDING', 'VERIFIED', 'REJECTED')",
            name="ck_approval_documents_status",
        ),
        sa.CheckConstraint("file_size_bytes > 0", name="ck_approval_documents_size"),
        sa.CheckConstraint("version >= 1", name="ck_approval_documents_version"),
        sa.CheckConstraint("submission_version >= 1", name="ck_approval_documents_sub_version"),
    )
    op.create_index("ix_approval_documents_request", "approval_documents", ["society_id", "request_id"])

    op.create_table(
        "approval_history",
        sa.Column("history_id", sa.Uuid(), primary_key=True),
        sa.Column("society_id", sa.Uuid(), nullable=False),
        sa.Column("request_id", sa.Uuid(), nullable=False),
        sa.Column("actor_user_id", sa.Uuid(), sa.ForeignKey("users.user_id"), nullable=False),
        sa.Column("action", sa.String(50), nullable=False),
        sa.Column("from_status", sa.String(30), nullable=True),
        sa.Column("to_status", sa.String(30), nullable=False),
        sa.Column("submission_version", sa.Integer(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("metadata_json", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("is_applicant_visible", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(
            ["society_id", "request_id"],
            ["approval_requests.society_id", "approval_requests.request_id"],
            name="fk_approval_history_request",
        ),
    )
    op.create_index(
        "ix_approval_history_request_created",
        "approval_history",
        ["society_id", "request_id", "created_at"],
    )

    op.create_table(
        "approval_idempotency_keys",
        sa.Column("idempotency_record_id", sa.Uuid(), primary_key=True),
        sa.Column("actor_user_id", sa.Uuid(), sa.ForeignKey("users.user_id"), nullable=False),
        sa.Column("operation", sa.String(60), nullable=False),
        sa.Column("target_id", sa.String(128), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("request_hash", sa.String(64), nullable=False),
        sa.Column("response_status_code", sa.Integer(), nullable=False),
        sa.Column("response_body", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint(
            "actor_user_id",
            "operation",
            "target_id",
            "idempotency_key",
            name="uq_approval_idempotency_scope",
        ),
    )


def downgrade() -> None:
    op.drop_table("approval_idempotency_keys")
    op.drop_table("approval_history")
    op.drop_table("approval_documents")
    op.drop_table("approval_requests")
    op.drop_table("onboarding_selections")