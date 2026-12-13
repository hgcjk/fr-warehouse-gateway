"""Request / response models for user and merchant management (T022)."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.core.security import Role


class MerchantOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    name: str
    created_at: datetime


class MerchantCreate(BaseModel):
    code: str = Field(min_length=2, max_length=32, pattern=r"^[A-Z0-9_]{2,32}$")
    name: str = Field(min_length=1, max_length=200)


class MerchantCreated(MerchantOut):
    api_key: str


class ApiKeyResponse(BaseModel):
    api_key: str


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    role: Role
    created_at: datetime


class UserCreate(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=8, max_length=200)
    role: Role


class UserUpdate(BaseModel):
    role: Role | None = None
    password: str | None = Field(default=None, min_length=8, max_length=200)
