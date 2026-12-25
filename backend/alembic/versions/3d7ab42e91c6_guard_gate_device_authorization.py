"""Add society gates, guard assignments and device enrollment."""

from alembic import op
import sqlalchemy as sa


revision = "3d7ab42e91c6"
down_revision = "0ce6915ab2df"
branch_labels = None
depends_on = None


def timestamps():
    return (
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )


def upgrade() -> None:
    op.create_unique_constraint(
        "uq_memberships_society_id", "society_memberships", ["society_id", "membership_id"],
    )
    op.create_table(
        "gates",
        sa.Column("gate_id", sa.Uuid(), primary_key=True),
        sa.Column("society_id", sa.Uuid(), sa.ForeignKey("societies.society_id"), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("status", sa.String(20), server_default="ACTIVE", nullable=False),
        *timestamps(),
        sa.UniqueConstraint("society_id", "gate_id", name="uq_gates_society_id"),
        sa.UniqueConstraint("society_id", "name", name="uq_gates_society_name"),
        sa.CheckConstraint("status IN ('ACTIVE', 'INACTIVE')", name="ck_gates_status"),
        sa.CheckConstraint("name = btrim(name) AND name <> ''", name="ck_gates_name"),
    )
    op.create_table(
        "guard_assignments",
        sa.Column("assignment_id", sa.Uuid(), primary_key=True),
        sa.Column("society_id", sa.Uuid(), nullable=False),
        sa.Column("gate_id", sa.Uuid(), nullable=False),
        sa.Column("membership_id", sa.Uuid(), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True)),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        *timestamps(),
        sa.UniqueConstraint("society_id", "assignment_id", name="uq_guard_assignments_society_id"),
        sa.ForeignKeyConstraint(
            ["society_id", "gate_id"], ["gates.society_id", "gates.gate_id"],
            name="fk_guard_assignments_gate",
        ),
        sa.ForeignKeyConstraint(
            ["society_id", "membership_id"],
            ["society_memberships.society_id", "society_memberships.membership_id"],
            name="fk_guard_assignments_membership",
        ),
        sa.CheckConstraint("ends_at IS NULL OR ends_at > starts_at", name="ck_guard_assignments_period"),
    )
    op.execute("""
        ALTER TABLE guard_assignments ADD CONSTRAINT ex_guard_assignments_overlap
        EXCLUDE USING gist (
            gate_id WITH =,
            membership_id WITH =,
            tstzrange(starts_at, ends_at, '[)') WITH &&
        ) WHERE (revoked_at IS NULL)
    """)
    op.create_index("ix_guard_assignments_gate", "guard_assignments", ["society_id", "gate_id"])
    op.create_index("ix_guard_assignments_membership", "guard_assignments", ["society_id", "membership_id"])
    op.create_table(
        "guard_devices",
        sa.Column("device_id", sa.Uuid(), primary_key=True),
        sa.Column("society_id", sa.Uuid(), nullable=False),
        sa.Column("assignment_id", sa.Uuid(), nullable=False),
        sa.Column("credential_hash", sa.String(64), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("enrolled_at", sa.DateTime(timezone=True)),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        *timestamps(),
        sa.ForeignKeyConstraint(
            ["society_id", "assignment_id"],
            ["guard_assignments.society_id", "guard_assignments.assignment_id"],
            name="fk_guard_devices_assignment",
        ),
        sa.UniqueConstraint("credential_hash", name="uq_guard_devices_credential_hash"),
        sa.CheckConstraint("expires_at > created_at", name="ck_guard_devices_expiry"),
    )
    op.create_index("ix_guard_devices_assignment", "guard_devices", ["society_id", "assignment_id"])


def downgrade() -> None:
    op.drop_table("guard_devices")
    op.drop_table("guard_assignments")
    op.drop_table("gates")
    op.drop_constraint("uq_memberships_society_id", "society_memberships", type_="unique")
