"""Request / response models for the admin login endpoints."""

from datetime import datetime

from pydantic import BaseModel, Field

from app.core.security import Role


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=200)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_at: datetime
    username: str
    role: Role


class MeResponse(BaseModel):
    username: str
    role: Role
