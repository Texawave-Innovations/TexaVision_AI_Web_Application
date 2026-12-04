from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, EmailStr, Field

from ..models.auth import Role
from .common import ORMModel

Password = Field(min_length=10, max_length=128)


class RegisterRequest(BaseModel):
    company_name: str = Field(min_length=2, max_length=255)
    slug: str | None = Field(default=None, min_length=2, max_length=100)
    full_name: str = Field(min_length=1, max_length=255)
    email: EmailStr
    password: str = Password


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class RefreshRequest(BaseModel):
    refresh_token: str


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class UserCreate(BaseModel):
    email: EmailStr
    password: str = Password
    full_name: str = Field(min_length=1, max_length=255)
    role: Role = Role.EMPLOYEE


class UserUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=255)
    role: Role | None = None
    is_active: bool | None = None


class UserRead(ORMModel):
    id: uuid.UUID
    email: EmailStr
    full_name: str
    role: Role
    organization_id: uuid.UUID | None
    is_active: bool
    last_login: datetime | None = None


class MeRead(BaseModel):
    user: UserRead
    organization_name: str | None
    permissions: list[str]


class AuthResponse(TokenPair):
    user: UserRead
    organization_id: uuid.UUID | None


class RolePermissionsUpdate(BaseModel):
    permissions: list[str]


class RoleRead(BaseModel):
    role: Role
    locked: bool
    permissions: list[str]


class AuditLogRead(ORMModel):
    id: uuid.UUID
    user_id: uuid.UUID | None
    action: str
    resource_type: str | None
    resource_id: str | None
    detail: str | None
    ip_address: str | None
    created_at: datetime


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=20, max_length=200)
    new_password: str = Password


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Password
