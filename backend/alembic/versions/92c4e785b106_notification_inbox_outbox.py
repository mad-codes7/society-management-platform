"""Add society member inboxes and transactional in-app delivery."""

import sqlalchemy as sa
from alembic import op


revision = "92c4e785b106"
down_revision = "0ce6915ab2df"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "notifications",
        sa.Column("notification_id", sa.Uuid(), primary_key=True),
        sa.Column("society_id", sa.Uuid(), nullable=False),
        sa.Column("recipient_id", sa.Uuid(), nullable=False),
        sa.Column("event_key", sa.String(160), nullable=False),
        sa.Column("notification_type", sa.String(64), nullable=False),
        sa.Column("title", sa.String(160), nullable=False),
        sa.Column("message", sa.String(1000), nullable=False),
        sa.Column("resource_type", sa.String(64)),
        sa.Column("resource_id", sa.Uuid()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("published_at", sa.DateTime(timezone=True)),
        sa.Column("read_at", sa.DateTime(timezone=True)),
        sa.ForeignKeyConstraint(
            ["recipient_id", "society_id"],
            ["society_memberships.user_id", "society_memberships.society_id"],
            name="fk_notifications_recipient",
        ),
        sa.UniqueConstraint("society_id", "recipient_id", "event_key", name="uq_notifications_event"),
        sa.CheckConstraint(
            "btrim(event_key) <> '' AND btrim(notification_type) <> '' "
            "AND btrim(title) <> '' AND btrim(message) <> ''", name="ck_notifications_content",
        ),
        sa.CheckConstraint(
            "(resource_type IS NULL) = (resource_id IS NULL)", name="ck_notifications_reference",
        ),
        sa.CheckConstraint("read_at IS NULL OR published_at IS NOT NULL", name="ck_notifications_read"),
    )
    inbox_columns = ["society_id", "recipient_id", "created_at", "notification_id"]
    op.create_index("ix_notifications_inbox", "notifications", inbox_columns,
                    postgresql_where=sa.text("published_at IS NOT NULL"))
    op.create_index("ix_notifications_unread", "notifications", inbox_columns,
                    postgresql_where=sa.text("published_at IS NOT NULL AND read_at IS NULL"))
    op.create_table(
        "notification_outbox",
        sa.Column("notification_id", sa.Uuid(), sa.ForeignKey("notifications.notification_id"), primary_key=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="PENDING"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("delivered_at", sa.DateTime(timezone=True)),
        sa.Column("last_error_code", sa.String(40)),
        sa.CheckConstraint("status IN ('PENDING','RETRY','DELIVERED','FAILED')", name="ck_outbox_status"),
        sa.CheckConstraint("attempts >= 0", name="ck_outbox_attempts"),
        sa.CheckConstraint("(status = 'DELIVERED') = (delivered_at IS NOT NULL)", name="ck_outbox_delivery"),
    )
    op.create_index("ix_outbox_due", "notification_outbox", ["available_at", "notification_id"],
                    postgresql_where=sa.text("status IN ('PENDING','RETRY')"))


def downgrade() -> None:
    op.drop_table("notification_outbox")
    op.drop_table("notifications")
