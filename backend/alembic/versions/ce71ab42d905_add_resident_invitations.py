"""Add expiring single-use resident invitations.

Revision ID: ce71ab42d905
Revises: b52a1e971c04
"""

import sqlalchemy as sa
from alembic import op

revision = "ce71ab42d905"
down_revision = "b52a1e971c04"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "resident_invitations",
        sa.Column("invitation_id", sa.Uuid(), primary_key=True),
        sa.Column("society_id", sa.Uuid(), sa.ForeignKey("societies.society_id"), nullable=False),
        sa.Column("unit_id", sa.Uuid()),
        sa.Column("issued_by_user_id", sa.Uuid(), sa.ForeignKey("users.user_id"), nullable=False),
        sa.Column("credential_hash", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.Column("redeemed_at", sa.DateTime(timezone=True)),
        sa.Column("selection_id", sa.Uuid(), sa.ForeignKey("onboarding_selections.selection_id")),
        sa.ForeignKeyConstraint(
            ["society_id", "unit_id"], ["units.society_id", "units.unit_id"],
            name="fk_resident_invitations_society_unit",
        ),
        sa.UniqueConstraint("credential_hash", name="uq_resident_invitations_hash"),
        sa.UniqueConstraint("selection_id", name="uq_resident_invitations_selection"),
        sa.CheckConstraint("expires_at > created_at", name="ck_resident_invitations_expiry"),
        sa.CheckConstraint(
            "(redeemed_at IS NULL) = (selection_id IS NULL) AND "
            "(redeemed_at IS NULL OR revoked_at IS NULL)",
            name="ck_resident_invitations_state",
        ),
    )
    op.create_index(
        "ix_resident_invitations_society_list", "resident_invitations",
        ["society_id", "created_at", "invitation_id"],
    )


def downgrade() -> None:
    op.drop_table("resident_invitations")
