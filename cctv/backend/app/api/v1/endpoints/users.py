from __future__ import annotations

import uuid

from fastapi import APIRouter, Query, Request
from sqlalchemy import func, select

from ....core import audit, quota
from ....core.deps import CurrentUser, DbSession, OrgId, perm
from ....core.exceptions import ConflictError, ForbiddenError, ValidationError
from ....core.security import hash_password
from ....core.tenant import get_scoped, save, scoped
from ....models.auth import Role, User
from ....models.organization import Organization
from ....schemas.auth import UserCreate, UserRead, UserUpdate
from ....schemas.common import Page

router = APIRouter(prefix="/users", tags=["users"])


async def _active_admin_count(db, org_id: uuid.UUID) -> int:
    return (await db.execute(select(func.count()).select_from(User).where(
        User.organization_id == org_id, User.role == Role.COMPANY_ADMIN, User.is_active.is_(True)))).scalar_one()


@router.get("", response_model=Page[UserRead])
async def list_users(db: DbSession, org_id: OrgId, _: User = perm("users.read"),
                     limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)):
    q = scoped(User, org_id)
    total = (await db.execute(select(func.count()).select_from(q.subquery()))).scalar_one()
    rows = (await db.execute(q.order_by(User.created_at).limit(limit).offset(offset))).scalars().all()
    return Page[UserRead](items=[UserRead.model_validate(r) for r in rows], total=total)


@router.post("", response_model=UserRead, status_code=201)
async def create_user(body: UserCreate, request: Request, db: DbSession, org_id: OrgId,
                      actor: User = perm("users.manage")):
    if body.role == Role.SUPER_ADMIN:
        raise ForbiddenError("Cannot create platform administrators here")
    email = body.email.lower()
    if (await db.execute(select(User.id).where(User.email == email))).first():
        raise ConflictError("Email already registered")
    org = await db.get(Organization, org_id)
    await quota.enforce(db, org_id, "users")
    active = (await db.execute(select(func.count()).select_from(User).where(
        User.organization_id == org_id, User.is_active.is_(True)))).scalar_one()
    if active >= org.max_users:
        raise ForbiddenError(f"User limit reached ({org.max_users}). Upgrade the subscription.")
    user = User(organization_id=org_id, email=email, hashed_password=hash_password(body.password),
                full_name=body.full_name.strip(), role=body.role)
    db.add(user)
    await db.flush()
    audit.record(db, action="user.create", user=actor, org_id=org_id, resource_type="user", resource_id=user.id,
                 detail=f"role={body.role.value}", request=request)
    return user


@router.patch("/{user_id}", response_model=UserRead)
async def update_user(user_id: uuid.UUID, body: UserUpdate, request: Request, db: DbSession, org_id: OrgId,
                      actor: User = perm("users.manage")):
    target = await get_scoped(db, User, org_id, user_id)
    if body.role == Role.SUPER_ADMIN:
        raise ForbiddenError("Cannot assign platform administrator role")
    if target.id == actor.id and (body.is_active is False or (body.role and body.role != target.role)):
        raise ValidationError("You cannot deactivate or change the role of your own account")
    losing_admin = target.role == Role.COMPANY_ADMIN and target.is_active and (
        body.is_active is False or (body.role is not None and body.role != Role.COMPANY_ADMIN))
    if losing_admin and await _active_admin_count(db, org_id) <= 1:
        raise ValidationError("An organization must keep at least one active Company Admin")
    changes = []
    for field in ("full_name", "role", "is_active"):
        val = getattr(body, field)
        if val is not None and val != getattr(target, field):
            changes.append(f"{field}={getattr(val, 'value', val)}")
            setattr(target, field, val)
    if changes:
        audit.record(db, action="user.update", user=actor, org_id=org_id, resource_type="user", resource_id=target.id,
                     detail=", ".join(changes), request=request)
    await save(db, target)
    return target
