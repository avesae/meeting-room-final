from datetime import datetime
from typing import Literal

from pydantic import AwareDatetime, BaseModel, Field

BookingStatus = Literal["pending", "confirmed", "cancelled"]


class TokenRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class ResourceInput(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    capacity: int = Field(ge=1, le=500)
    is_active: bool = True


class ResourceOutput(ResourceInput):
    id: int
    created_at: datetime


class BookingInput(BaseModel):
    resource_id: int = Field(gt=0, le=2**63 - 1)
    starts_at: AwareDatetime
    ends_at: AwareDatetime
    comment: str | None = Field(default=None, max_length=500)


class BookingOutput(BookingInput):
    id: int
    user_id: int
    created_at: datetime
    status: BookingStatus
    calendar_data_stale: bool
