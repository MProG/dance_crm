from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class GroupCreate(BaseModel):
    name: str = Field(min_length=1, max_length=225, pattern=r"\S")
    default_duration_hours: int = Field(ge=1, le=2)


class GroupResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    default_duration_hours: int
    created_at: datetime
    updated_at: datetime


class GroupUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=225, pattern=r"\S")
    default_duration_hours: int | None = Field(default=None, ge=1, le=2)


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=255)


class UserBrief(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    full_name: str
    role: str


class AuthUserResponse(BaseModel):
    user: UserBrief


class LogoutResponse(BaseModel):
    success: bool
