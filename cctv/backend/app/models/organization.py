"""Organization, Branch, Department, Team — platform-level tenant data."""
from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..core.database import Base
from .base import TimestampMixin, UUIDMixin

if TYPE_CHECKING:
    from .auth import User
    from .cameras import CameraRegistry
    from .platform import Subscription


class Organization(UUIDMixin, TimestampMixin, Base):
    """Top-level tenant. Each company = one organization."""
    __tablename__ = "organizations"

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    slug: Mapped[str] = mapped_column(String(100), unique=True, nullable=False, index=True)
    domain: Mapped[str | None] = mapped_column(String(255), nullable=True)
    logo_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    # Phase 6: IANA timezone used for day/week/month boundaries in analytics and reports (a request may override it).
    timezone: Mapped[str] = mapped_column(String(64), default="UTC", server_default="UTC", nullable=False)

    # Limits enforced by subscription
    max_cameras: Mapped[int] = mapped_column(Integer, default=5, nullable=False)
    max_users: Mapped[int] = mapped_column(Integer, default=10, nullable=False)

    # Relationships
    users: Mapped[list["User"]] = relationship("User", back_populates="organization", lazy="select", passive_deletes=True)
    branches: Mapped[list["Branch"]] = relationship("Branch", back_populates="organization", lazy="select", passive_deletes=True)
    departments: Mapped[list["Department"]] = relationship("Department", back_populates="organization", lazy="select", passive_deletes=True)
    cameras: Mapped[list["CameraRegistry"]] = relationship("CameraRegistry", back_populates="organization", lazy="select", passive_deletes=True)
    subscriptions: Mapped[list["Subscription"]] = relationship("Subscription", back_populates="organization", lazy="select", passive_deletes=True)

    def __repr__(self) -> str:
        return f"<Organization {self.slug}>"


class Branch(UUIDMixin, TimestampMixin, Base):
    """Office/site location within an organization."""
    __tablename__ = "branches"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    city: Mapped[str | None] = mapped_column(String(100), nullable=True)
    country: Mapped[str | None] = mapped_column(String(100), nullable=True)
    timezone: Mapped[str] = mapped_column(String(64), default="UTC", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    organization: Mapped["Organization"] = relationship("Organization", back_populates="branches")
    departments: Mapped[list["Department"]] = relationship("Department", back_populates="branch", lazy="select")


class Department(UUIDMixin, TimestampMixin, Base):
    """Department within a branch."""
    __tablename__ = "departments"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    branch_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("branches.id", ondelete="SET NULL"), nullable=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    organization: Mapped["Organization"] = relationship("Organization", back_populates="departments")
    branch: Mapped["Branch | None"] = relationship("Branch", back_populates="departments")
    teams: Mapped[list["Team"]] = relationship("Team", back_populates="department", lazy="select")


class Team(UUIDMixin, TimestampMixin, Base):
    """Team within a department."""
    __tablename__ = "teams"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    department_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("departments.id", ondelete="SET NULL"), nullable=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    department: Mapped["Department | None"] = relationship("Department", back_populates="teams")


class Employee(UUIDMixin, TimestampMixin, Base):
    """Employee record. May optionally be linked to a login User."""
    __tablename__ = "employees"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, unique=True
    )
    branch_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("branches.id", ondelete="SET NULL"), nullable=True)
    department_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("departments.id", ondelete="SET NULL"), nullable=True)
    team_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("teams.id", ondelete="SET NULL"), nullable=True)

    employee_code: Mapped[str] = mapped_column(String(64), nullable=False)
    full_name: Mapped[str] = mapped_column(String(255), nullable=False)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    job_title: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    __table_args__ = (UniqueConstraint("organization_id", "employee_code", name="uq_employee_org_code"),)
