from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


class NotificationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    society_id: UUID
    recipient_id: UUID
    event_key: str = Field(min_length=1, max_length=160)
    notification_type: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=160)
    message: str = Field(min_length=1, max_length=1000)
    resource_type: str | None = Field(default=None, min_length=1, max_length=64)
    resource_id: UUID | None = None

    @model_validator(mode="after")
    def paired_reference(self):
        if (self.resource_type is None) != (self.resource_id is None):
            raise ValueError("Supply both resource_type and resource_id or omit both.")
        return self


class NotificationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    notification_id: UUID
    society_id: UUID
    notification_type: str
    title: str
    message: str
    resource_type: str | None
    resource_id: UUID | None
    created_at: datetime
    read_at: datetime | None
    is_read: bool


class InboxResponse(BaseModel):
    items: list[NotificationResponse]
    total: int
    limit: int
    offset: int


class UnreadCount(BaseModel):
    unread_count: int
