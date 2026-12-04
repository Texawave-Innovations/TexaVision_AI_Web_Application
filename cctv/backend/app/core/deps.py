"""FastAPI dependencies: authenticated user, permission checks, tenant (organization) context."""
from __future__ import annotations

import uuid
from datetime import timezone
from typing import Annotated

import jwt
from fastapi import Depends, Query
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.auth import Role, User
from ..models.organization import Organization
from .database import get_db
from .exceptions import ForbiddenError, UnauthorizedError
from .permissions import effective_permissions
from .security import decode_token
from .tenant import effective_org_id

_bearer = HTTPBearer(auto_error=False)


def _utc(dt):
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def password_version(user) -> int:
    """Milliseconds of the user's last password change (0 if never): embedded in access tokens so a change ends older sessions."""
    return int(_utc(user.password_changed_at).timestamp() * 1000) if user.password_changed_at else 0

DbSession = Annotated[AsyncSession, Depends(get_db)]


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    db: DbSession,
) -> User:
    if not credentials:
        raise UnauthorizedError()
    try:
        payload = decode_token(credentials.credentials)
        if payload.get("type") != "access":
            raise UnauthorizedError("Invalid token type")
        user_id = uuid.UUID(payload["sub"])
    except (jwt.InvalidTokenError, ValueError, KeyError):
        raise UnauthorizedError("Invalid or expired token")

    user = (await db.execute(select(User).where(User.id == user_id, User.is_active.is_(True)))).scalar_one_or_none()
    if not user:
        raise UnauthorizedError("User not found or inactive")
    if "pc" in payload:                          # token carries the password version (ms) it was issued under: must still match
        if int(payload["pc"]) != password_version(user):
            raise UnauthorizedError("Session ended by a password change; sign in again")
    elif user.password_changed_at is not None and int(payload.get("iat", 0)) < int(_utc(user.password_changed_at).timestamp()):
        raise UnauthorizedError("Session ended by a password change; sign in again")   # tokens issued before this claim existed
    if user.organization_id is not None:
        org = await db.get(Organization, user.organization_id)
        if org is None or not org.is_active:
            raise ForbiddenError("Organization is suspended")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_permissions(*perms: str):
    """Dependency factory: 403 unless the user's effective permissions include every given permission."""
    async def _check(user: CurrentUser, db: DbSession) -> User:
        have = await effective_permissions(db, user.role, user.organization_id)
        missing = [p for p in perms if p not in have]
        if missing:
            raise ForbiddenError(f"Missing permission: {', '.join(missing)}")
        return user
    return _check


def require_role(*roles: Role):
    async def _check(user: CurrentUser) -> User:
        if user.role not in roles:
            raise ForbiddenError(f"Required role: {[r.value for r in roles]}")
        return user
    return _check


async def org_context(user: CurrentUser, org_id: Annotated[uuid.UUID | None, Query()] = None) -> uuid.UUID:
    """The organization a request operates on. Regular users: always their own. Super admin: must pass ?org_id=."""
    return effective_org_id(user, org_id)


OrgId = Annotated[uuid.UUID, Depends(org_context)]


def perm(*perms: str):
    """Use as a parameter default: `actor: User = perm("users.manage")`."""
    return Depends(require_permissions(*perms))
