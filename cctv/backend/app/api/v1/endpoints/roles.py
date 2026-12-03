from __future__ import annotations

from fastapi import APIRouter, Request
from sqlalchemy import delete

from ....core import audit
from ....core.deps import CurrentUser, DbSession, OrgId, perm
from ....core.exceptions import ForbiddenError, ValidationError
from ....core.permissions import (DEFAULT_ROLE_PERMISSIONS, LOCKED_ROLES, ORG_PERMISSIONS, effective_permissions)
from ....models.auth import Role, RolePermission, User
from ....schemas.auth import RolePermissionsUpdate, RoleRead

router = APIRouter(tags=["roles"])


@router.get("/permissions")
async def permission_catalog(_: CurrentUser):
    return [{"code": c, "description": d} for c, d in ORG_PERMISSIONS.items()]


@router.get("/roles", response_model=list[RoleRead])
async def list_roles(db: DbSession, org_id: OrgId, _: User = perm("users.read")):
    out = []
    for role in Role:
        if role == Role.SUPER_ADMIN:
            continue
        perms = await effective_permissions(db, role, org_id)
        out.append(RoleRead(role=role, locked=role in LOCKED_ROLES, permissions=sorted(perms)))
    return out


@router.put("/roles/{role}/permissions", response_model=RoleRead)
async def set_role_permissions(role: Role, body: RolePermissionsUpdate, request: Request, db: DbSession, org_id: OrgId,
                               actor: User = perm("roles.manage")):
    """Replace the permission set of a role for this organization."""
    if role in LOCKED_ROLES:
        raise ValidationError("This role's permissions cannot be changed")
    wanted = set(body.permissions)
    unknown = wanted - set(ORG_PERMISSIONS)
    if unknown:
        raise ValidationError(f"Unknown permissions: {', '.join(sorted(unknown))}")
    if actor.role not in LOCKED_ROLES:  # prevent privilege escalation by delegated role managers
        mine = await effective_permissions(db, actor.role, org_id)
        if wanted - mine:
            raise ForbiddenError("You cannot grant permissions you do not have")
    defaults = DEFAULT_ROLE_PERMISSIONS[role]
    await db.execute(delete(RolePermission).where(RolePermission.organization_id == org_id,
                                                  RolePermission.role == role.value))
    for perm in ORG_PERMISSIONS:
        if (perm in wanted) != (perm in defaults):
            db.add(RolePermission(organization_id=org_id, role=role.value, permission=perm, granted=perm in wanted))
    audit.record(db, action="role.permissions_set", user=actor, org_id=org_id, resource_type="role",
                 resource_id=role.value, detail=",".join(sorted(wanted)), request=request)
    await db.flush()
    return RoleRead(role=role, locked=False, permissions=sorted(wanted))
