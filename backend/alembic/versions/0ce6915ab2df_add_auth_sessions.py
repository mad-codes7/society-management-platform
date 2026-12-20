"""Add revocable authentication sessions and login rate windows.

Revision ID: 0ce6915ab2df
Revises: f1a2b3c4d5e6
"""

from alembic import op
import sqlalchemy as sa


revision = "0ce6915ab2df"
down_revision = "f1a2b3c4d5e6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "auth_sessions",
        sa.Column("session_id", sa.Uuid(), primary_key=True),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.user_id", ondelete="CASCADE"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("expires_at > created_at", name="ck_auth_sessions_expiry"),
    )
    op.create_index("ix_auth_sessions_user_id", "auth_sessions", ["user_id"])
    op.create_index("ix_auth_sessions_expires_at", "auth_sessions", ["expires_at"])
    op.create_table(
        "auth_refresh_credentials",
        sa.Column("token_hash", sa.String(64), primary_key=True),
        sa.Column("session_id", sa.Uuid(), sa.ForeignKey("auth_sessions.session_id", ondelete="CASCADE"), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_auth_refresh_credentials_session_id", "auth_refresh_credentials", ["session_id"])
    op.create_index(
        "uq_auth_refresh_credentials_unconsumed", "auth_refresh_credentials", ["session_id"],
        unique=True, postgresql_where=sa.text("consumed_at IS NULL"),
    )
    op.create_table(
        "auth_login_rate_windows",
        sa.Column("window_start", sa.DateTime(timezone=True), primary_key=True),
        sa.Column("source_key", sa.String(64), primary_key=True),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.CheckConstraint("attempts > 0", name="ck_auth_login_rate_window_attempts"),
    )


def downgrade() -> None:
    op.drop_table("auth_login_rate_windows")
    op.drop_table("auth_refresh_credentials")
    op.drop_table("auth_sessions")
