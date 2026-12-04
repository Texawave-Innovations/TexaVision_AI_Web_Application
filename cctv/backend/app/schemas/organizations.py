from __future__ import annotations

import re
import uuid

from pydantic import BaseModel, EmailStr, Field, field_validator

from .common import IdTimestamps

_SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def check_slug(v: str) -> str:
    if not _SLUG.match(v):
        raise ValueError("slug must be lowercase letters, digits and hyphens")
    return v


class OrganizationCreate(BaseModel):
    name: str = Field(min_length=2, max_length=255)
    slug: str = Field(min_length=2, max_length=100)
    _slug = field_validator("slug")(check_slug)


class OrganizationRead(IdTimestamps):
    name: str
    slug: str
    domain: str | None = None
    logo_url: str | None = None
    is_active: bool
    max_cameras: int
    max_users: int
    timezone: str = "UTC"


class OrganizationUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=255)
    timezone: str | None = Field(default=None, max_length=64)
    domain: str | None = Field(default=None, max_length=255)
    logo_url: str | None = Field(default=None, max_length=512)

    @field_validator("timezone")
    @classmethod
    def _tz(cls, v):
        if v is not None:
            from ..analytics.compute import get_tz
            get_tz(v)                      # raises ValueError -> 422 for an unknown IANA name
        return v


class PlatformOrganizationUpdate(OrganizationUpdate):
    is_active: bool | None = None
    max_cameras: int | None = Field(default=None, ge=0, le=100000)
    max_users: int | None = Field(default=None, ge=1, le=100000)


class BranchCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    address: str | None = None
    city: str | None = Field(default=None, max_length=100)
    country: str | None = Field(default=None, max_length=100)
    timezone: str = Field(default="UTC", max_length=64)


class BranchUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    address: str | None = None
    city: str | None = Field(default=None, max_length=100)
    country: str | None = Field(default=None, max_length=100)
    timezone: str | None = Field(default=None, max_length=64)
    is_active: bool | None = None


class BranchRead(IdTimestamps):
    name: str
    address: str | None
    city: str | None
    country: str | None
    timezone: str
    is_active: bool


class DepartmentCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    description: str | None = None
    branch_id: uuid.UUID | None = None


class DepartmentUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = None
    branch_id: uuid.UUID | None = None
    is_active: bool | None = None


class DepartmentRead(IdTimestamps):
    name: str
    description: str | None
    branch_id: uuid.UUID | None
    is_active: bool


class TeamCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    description: str | None = None
    department_id: uuid.UUID | None = None


class TeamUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    description: str | None = None
    department_id: uuid.UUID | None = None
    is_active: bool | None = None


class TeamRead(IdTimestamps):
    name: str
    description: str | None
    department_id: uuid.UUID | None
    is_active: bool


class EmployeeCreate(BaseModel):
    employee_code: str = Field(min_length=1, max_length=64)
    full_name: str = Field(min_length=1, max_length=255)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=32)
    job_title: str | None = Field(default=None, max_length=255)
    branch_id: uuid.UUID | None = None
    department_id: uuid.UUID | None = None
    team_id: uuid.UUID | None = None
    user_id: uuid.UUID | None = None


class EmployeeUpdate(BaseModel):
    employee_code: str | None = Field(default=None, min_length=1, max_length=64)
    full_name: str | None = Field(default=None, min_length=1, max_length=255)
    email: EmailStr | None = None
    phone: str | None = Field(default=None, max_length=32)
    job_title: str | None = Field(default=None, max_length=255)
    branch_id: uuid.UUID | None = None
    department_id: uuid.UUID | None = None
    team_id: uuid.UUID | None = None
    user_id: uuid.UUID | None = None
    is_active: bool | None = None


class EmployeeRead(IdTimestamps):
    employee_code: str
    full_name: str
    email: str | None
    phone: str | None
    job_title: str | None
    branch_id: uuid.UUID | None
    department_id: uuid.UUID | None
    team_id: uuid.UUID | None
    user_id: uuid.UUID | None
    is_active: bool
