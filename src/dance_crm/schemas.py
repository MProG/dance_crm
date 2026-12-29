from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class UserBrief(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    full_name: str
    role: str


class GroupCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255, pattern=r"\S")
    default_duration_minutes: Literal[60, 120]
    trainer_ids: list[Annotated[int, Field(ge=1)]] = Field(min_length=1)


class GroupResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    default_duration_minutes: int
    created_at: datetime
    updated_at: datetime
    trainers: list[UserBrief]


class GroupUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255, pattern=r"\S")
    default_duration_minutes: Literal[60, 120] | None = None
    trainer_ids: list[Annotated[int, Field(ge=1)]] | None = Field(
        min_length=1, default=None
    )

    @field_validator("name", "default_duration_minutes", "trainer_ids")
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
