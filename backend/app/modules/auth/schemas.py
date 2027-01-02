from datetime import date, datetime
from typing import Literal, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, SecretStr

from app.core.security import MIN_PASSWORD_LENGTH


class LoginRequest(BaseModel):
    email: EmailStr = Field(max_length=150)
    password: SecretStr = Field(min_length=1, max_length=1024)


class TokenResponse(BaseModel):
    access_token: str = Field(repr=False)
    token_type: Literal["bearer"] = "bearer"
    expires_in: int = Field(gt=0)
    refresh_token: str = Field(repr=False)
    refresh_expires_at: datetime


class RefreshTokenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    refresh_token: SecretStr = Field(min_length=43, max_length=43)


class MembershipSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    membership_id: UUID
    society_id: UUID
    status: str = Field(max_length=20)
    society_name: str
    roles: list[str]
    permissions: list[str]


class CurrentUserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    user_id: UUID
    email: EmailStr
    person_id: UUID | None
    is_super_admin: bool
    is_active: bool
    memberships: list[MembershipSummary] = Field(default_factory=list)


class SocietyAdminCreateRequest(BaseModel):
    first_name: str = Field(min_length=1, max_length=100)
    last_name: str = Field(min_length=1, max_length=100)
    email: EmailStr = Field(max_length=150)
    phone: str | None = Field(default=None, max_length=20)
    gender: str | None = Field(default=None, max_length=30)
    dob: date | None = None
    initial_password: SecretStr = Field(min_length=MIN_PASSWORD_LENGTH, max_length=1024)


class SocietyAdminPersonResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    person_id: UUID
    full_name: str
    email: EmailStr | None
    mobile: str | None
    gender: str | None
    date_of_birth: date | None
    profile_photo_path: str | None
    status: str


class SocietyAdminCreateResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    user_id: UUID
    email: EmailStr
    is_active: bool
    is_super_admin: bool
    person: SocietyAdminPersonResponse


class SocietyMembershipCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    society_id: UUID


class SocietyMembershipUpdateRequest(BaseModel):
    status: Literal["ACTIVE", "INACTIVE"]


class SocietyAdminUpdateRequest(BaseModel):
    email: Optional[EmailStr] = None
    first_name: Optional[str] = Field(default=None, min_length=1, max_length=100)
    last_name: Optional[str] = Field(default=None, min_length=1, max_length=100)
    phone: Optional[str] = Field(default=None, max_length=20)
    gender: Optional[str] = Field(default=None, max_length=30)
    dob: Optional[date] = None
    is_active: Optional[bool] = None


class SocietyMembershipCreateResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    membership_id: UUID
    user_id: UUID
    society_id: UUID
    status: str
    created_at: datetime
    updated_at: datetime


class SocietyAdminResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    user_id: UUID
    email: EmailStr
    is_active: bool
    is_super_admin: bool
    person: SocietyAdminPersonResponse | None


class SocietyAdminDirectoryItem(BaseModel):
    display_name: str
    user_id: UUID
    membership_id: UUID
    is_active: bool
    membership_status: str
    joined_at: datetime
    left_at: datetime | None
    role_valid_to: datetime | None


class SocietyAdminDirectoryPage(BaseModel):
    items: list[SocietyAdminDirectoryItem]
    total: int
    limit: int
    offset: int
