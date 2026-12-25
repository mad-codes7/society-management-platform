from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint, Index, String, UniqueConstraint, func, literal_column, text
from sqlalchemy.dialects.postgresql import ExcludeConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class Gate(Base, TimestampMixin):
    __tablename__ = "gates"
    __table_args__ = (
        UniqueConstraint("society_id", "gate_id", name="uq_gates_society_id"),
        UniqueConstraint("society_id", "name", name="uq_gates_society_name"),
        CheckConstraint("status IN ('ACTIVE', 'INACTIVE')", name="ck_gates_status"),
        CheckConstraint("name = btrim(name) AND name <> ''", name="ck_gates_name"),
    )

    gate_id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    society_id: Mapped[UUID] = mapped_column(ForeignKey("societies.society_id"), nullable=False)
    name: Mapped[str] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(20), server_default="ACTIVE")


class GuardAssignment(Base, TimestampMixin):
    __tablename__ = "guard_assignments"
    __table_args__ = (
        UniqueConstraint("society_id", "assignment_id", name="uq_guard_assignments_society_id"),
        ForeignKeyConstraint(
            ["society_id", "gate_id"], ["gates.society_id", "gates.gate_id"],
            name="fk_guard_assignments_gate",
        ),
        ForeignKeyConstraint(
            ["society_id", "membership_id"],
            ["society_memberships.society_id", "society_memberships.membership_id"],
            name="fk_guard_assignments_membership",
        ),
        CheckConstraint("ends_at IS NULL OR ends_at > starts_at", name="ck_guard_assignments_period"),
        ExcludeConstraint(
            ("gate_id", "="), ("membership_id", "="),
            (func.tstzrange(literal_column("starts_at"), literal_column("ends_at"), "[)"), "&&"),
            where=text("revoked_at IS NULL"), name="ex_guard_assignments_overlap",
        ),
        Index("ix_guard_assignments_gate", "society_id", "gate_id"),
        Index("ix_guard_assignments_membership", "society_id", "membership_id"),
    )

    assignment_id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    society_id: Mapped[UUID]
    gate_id: Mapped[UUID]
    membership_id: Mapped[UUID]
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    @property
    def status(self) -> str:
        now = datetime.now(UTC)
        if self.revoked_at is not None:
            return "REVOKED"
        if self.starts_at > now:
            return "SCHEDULED"
        if self.ends_at is not None and self.ends_at <= now:
            return "EXPIRED"
        return "ACTIVE"


class GuardDevice(Base, TimestampMixin):
    __tablename__ = "guard_devices"
    __table_args__ = (
        ForeignKeyConstraint(
            ["society_id", "assignment_id"],
            ["guard_assignments.society_id", "guard_assignments.assignment_id"],
            name="fk_guard_devices_assignment",
        ),
        UniqueConstraint("credential_hash", name="uq_guard_devices_credential_hash"),
        CheckConstraint("expires_at > created_at", name="ck_guard_devices_expiry"),
        Index("ix_guard_devices_assignment", "society_id", "assignment_id"),
    )

    device_id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    society_id: Mapped[UUID]
    assignment_id: Mapped[UUID]
    credential_hash: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    enrolled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    @property
    def status(self) -> str:
        if self.revoked_at is not None:
            return "REVOKED"
        if self.expires_at <= datetime.now(UTC):
            return "EXPIRED"
        return "ACTIVE" if self.enrolled_at is not None else "PENDING"
