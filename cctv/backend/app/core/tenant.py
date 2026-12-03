"""Tenant isolation helpers. Every organization-level query must go through these."""
from __future__ import annotations

import uuid
from typing import Any, TypeVar

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.auth import Role, User
from .exceptions import ForbiddenError, NotFoundError

T = TypeVar("T")


def effective_org_id(user: User, requested_org_id: uuid.UUID | None = None) -> uuid.UUID:
    """Org a user may act on. Super admins may target any org; everyone else only their own."""
    if user.role == Role.SUPER_ADMIN:
        if requested_org_id is None:
            raise ForbiddenError("organization_id required for platform admin")
        return requested_org_id
    if user.organization_id is None:
        raise ForbiddenError("User has no organization")
    if requested_org_id is not None and requested_org_id != user.organization_id:
        raise ForbiddenError("Cross-organization access denied")
    return user.organization_id


def scoped(model: type[T], org_id: uuid.UUID) -> Select[tuple[T]]:
    """SELECT restricted to one organization."""
    return select(model).where(model.organization_id == org_id)  # type: ignore[attr-defined]


async def get_scoped(db: AsyncSession, model: type[T], org_id: uuid.UUID, obj_id: uuid.UUID) -> T:
    row = (await db.execute(scoped(model, org_id).where(model.id == obj_id))).scalar_one_or_none()  # type: ignore[attr-defined]
    if row is None:
        raise NotFoundError(f"{model.__name__} not found")
    return row


async def save(db: AsyncSession, obj: Any) -> None:
    """Flush an UPDATE and reload server-generated columns (e.g. updated_at) so the object can be serialized."""
    await db.flush()
    await db.refresh(obj)


def assert_same_org(obj: Any, org_id: uuid.UUID) -> None:
    if getattr(obj, "organization_id", None) != org_id:
        raise ForbiddenError("Cross-organization access denied")
