from datetime import datetime, time
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_serializer, field_validator


class UserBrief(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    full_name: str
    role: str


class GroupScheduleSlotCreate(BaseModel):
    weekday: int = Field(ge=1, le=7)
    start_time: time
    duration_minutes: Literal[60, 120]


class GroupScheduleSlotResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    weekday: int
    start_time: time
    duration_minutes: int

    @field_serializer("start_time")
    def serialize_start_time(self, value: time) -> str:
        return value.strftime("%H:%M")


def _validate_unique_slots(
    slots: list[GroupScheduleSlotCreate] | None,
) -> list[GroupScheduleSlotCreate] | None:
    if slots is None:
        return None
    keys = [(slot.weekday, slot.start_time) for slot in slots]
    if len(set(keys)) != len(keys):
        raise ValueError("Duplicate schedule slots by (weekday, start_time)")
    return slots


class GroupCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255, pattern=r"\S")
    default_duration_minutes: Literal[60, 120]
    trainer_ids: list[Annotated[int, Field(ge=1)]] = Field(min_length=1)
    schedule_slots: list[GroupScheduleSlotCreate] = Field(default_factory=list)

    _check_slots = field_validator("schedule_slots")(_validate_unique_slots)


class GroupResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    default_duration_minutes: int
    created_at: datetime
    updated_at: datetime
    trainers: list[UserBrief]
    schedule_slots: list[GroupScheduleSlotResponse]


class GroupClientResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    full_name: str
    status: str
    balance_minutes: int
    active_subscription: dict[str, Any] | None = None


class GroupDetailResponse(GroupResponse):
    client_count: int
    clients: list[GroupClientResponse]


class GroupUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255, pattern=r"\S")
    default_duration_minutes: Literal[60, 120] | None = None
    trainer_ids: list[Annotated[int, Field(ge=1)]] | None = Field(
        min_length=1, default=None
    )
    schedule_slots: list[GroupScheduleSlotCreate] | None = Field(default=None)

    @field_validator(
        "name", "default_duration_minutes", "trainer_ids", "schedule_slots"
    )
    @classmethod
    def reject_explicit_null(cls, value: object) -> object:
        if value is None:
            raise ValueError("Field cannot be null")
        return value

    _check_slots = field_validator("schedule_slots")(_validate_unique_slots)


class GroupBriefResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str


class ClientCreate(BaseModel):
    full_name: str = Field(min_length=1, max_length=255, pattern=r"\S")
    phone: str | None = Field(default=None, max_length=64)
    contact_info: str | None = Field(default=None)
    group_ids: list[Annotated[int, Field(ge=1)]] = Field(default_factory=list)


class GroupClientCreate(BaseModel):
    full_name: str = Field(min_length=1, max_length=255, pattern=r"\S")
    phone: str | None = Field(default=None, max_length=64)
    contact_info: str | None = Field(default=None)


class ClientResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    full_name: str
    phone: str | None
    contact_info: str | None
    status: str
    balance_minutes: int
    groups: list[GroupBriefResponse]


class ClientListResponse(BaseModel):
    items: list[ClientResponse]
    total: int
    limit: int
    offset: int


class ClientDetailResponse(ClientResponse):
    active_subscription: dict | None = None
    recent_attendances: list[dict] = Field(default_factory=list)


class ClientUpdate(BaseModel):
    full_name: str | None = Field(
        default=None, min_length=1, max_length=255, pattern=r"\S"
    )
    phone: str | None = Field(default=None, max_length=64)
    contact_info: str | None = None
    status: Literal["active", "inactive"] | None = None
    group_ids: list[Annotated[int, Field(ge=1)]] | None = None

    @field_validator("full_name", "status", "group_ids")
    @classmethod
    def reject_explicit_null(cls, value: object) -> object:
        if value is None:
            raise ValueError("Field cannot be null")
        return value


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=255)


class AuthUserResponse(BaseModel):
    user: UserBrief


class LogoutResponse(BaseModel):
    success: bool


class MetaResponse(BaseModel):
    currency: str
    timezone: str
    duration_options_minutes: list[int]
    client_statuses: list[str]
    absence_reasons: list[str | None]


class TariffCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255, pattern=r"\S")
    minutes: int = Field(ge=60, le=60000)
    price_minor: int = Field(ge=0, le=1_000_000_000)
    validity_days: int = Field(ge=1, le=3650)
    description: str | None = Field(default=None)


class TariffResponse(BaseModel):
    id: int
    name: str
    minutes: int
    price_minor: int
    currency: str
    validity_days: int
    description: str | None


class TariffListResponse(BaseModel):
    items: list[TariffResponse]


class TariffUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255, pattern=r"\S")
    minutes: int | None = Field(default=None, ge=60, le=60000)
    price_minor: int | None = Field(default=None, ge=0, le=1_000_000_000)
    validity_days: int | None = Field(default=None, ge=1, le=3650)
    description: str | None = None

    @field_validator("name", "minutes", "price_minor", "validity_days")
    @classmethod
    def reject_explicit_null(cls, value: object) -> object:
        if value is None:
            raise ValueError("Field cannot be null")
        return value
