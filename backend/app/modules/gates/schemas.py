from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, StringConstraints, model_validator


GateName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
GateStatus = Literal["ACTIVE", "INACTIVE"]


class GateCreate(BaseModel):
    name: GateName


class GateUpdate(BaseModel):
    name: GateName | None = None
    status: GateStatus | None = None

    @model_validator(mode="after")
    def require_changes(self):
        if not self.model_fields_set or any(getattr(self, field) is None for field in self.model_fields_set):
            raise ValueError("Supply a name or status. Null values are not supported.")
        return self


class GateResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    gate_id: UUID
    society_id: UUID
    name: str
    status: GateStatus


class AssignmentCreate(BaseModel):
    membership_id: UUID
    starts_at: AwareDatetime
    ends_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def validate_period(self):
        if self.ends_at is not None and self.ends_at <= self.starts_at:
            raise ValueError("ends_at must be later than starts_at.")
        return self


class AssignmentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    assignment_id: UUID
    society_id: UUID
    gate_id: UUID
    membership_id: UUID
    starts_at: datetime
    ends_at: datetime | None
    revoked_at: datetime | None
    status: Literal["SCHEDULED", "ACTIVE", "EXPIRED", "REVOKED"]


class GuardGateOption(AssignmentResponse):
    gate_name: str


class DeviceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    device_id: UUID
    society_id: UUID
    assignment_id: UUID
    expires_at: datetime
    enrolled_at: datetime | None
    revoked_at: datetime | None
    status: Literal["PENDING", "ACTIVE", "EXPIRED", "REVOKED"]


class DeviceCredentialResponse(BaseModel):
    device_id: UUID
    device_key: str
    expires_at: datetime


class GuardAuthorizationResponse(BaseModel):
    user_id: UUID
    society_id: UUID
    gate_id: UUID
    assignment_id: UUID
    device_id: UUID
    offline_admission_enabled: Literal[False] = False


class EligibleGuard(BaseModel):
    display_name: str
    user_id: UUID
    membership_id: UUID


class EligibleGuardPage(BaseModel):
    items: list[EligibleGuard]
    total: int
    limit: int
    offset: int
