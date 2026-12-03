"""Permission catalog + default role permissions. Organizations may override defaults (role_permissions table)."""
from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.auth import Role, RolePermission

ORG_PERMISSIONS: dict[str, str] = {
    "org.read": "View organization details",
    "org.manage": "Edit organization settings",
    "users.read": "View users and roles",
    "users.manage": "Create, edit and deactivate users",
    "roles.manage": "Change role permissions",
    "employees.read": "View employees",
    "employees.manage": "Create, edit and deactivate employees",
    "structure.read": "View branches, departments and teams",
    "structure.manage": "Manage branches, departments and teams",
    "audit.read": "View the audit log",
    "cameras.read": "View cameras, status and live streams",
    "cameras.manage": "Register, edit, test and remove cameras; run discovery",
    "occupancy.read": "View workstations, seats, live occupancy and vacancy history",
    "occupancy.manage": "Manage workstations, seat regions and occupancy policy",
    "notifications.manage": "Manage alert rules, notification templates and delivery settings",
    "analytics.read": "View occupancy analytics",
    "reports.export": "Export occupancy reports (CSV/PDF)",
}
PLATFORM_PERMISSIONS: dict[str, str] = {"platform.manage": "Manage all organizations on the platform"}
ALL_PERMISSIONS = {**ORG_PERMISSIONS, **PLATFORM_PERMISSIONS}

_ALL_ORG = frozenset(ORG_PERMISSIONS)
DEFAULT_ROLE_PERMISSIONS: dict[Role, frozenset[str]] = {
    Role.SUPER_ADMIN: frozenset(ALL_PERMISSIONS),
    Role.COMPANY_ADMIN: _ALL_ORG,
    Role.MANAGER: frozenset({"org.read", "users.read", "employees.read", "employees.manage", "structure.read", "structure.manage",
                           "cameras.read", "cameras.manage", "occupancy.read", "occupancy.manage",
                           "notifications.manage", "analytics.read", "reports.export"}),
    Role.TEAM_LEAD: frozenset({"org.read", "employees.read", "structure.read", "cameras.read", "occupancy.read",
                               "analytics.read"}),
    Role.EMPLOYEE: frozenset({"org.read"}),
    Role.VIEWER: frozenset({"org.read", "employees.read", "structure.read", "cameras.read", "occupancy.read"}),
}
LOCKED_ROLES = frozenset({Role.SUPER_ADMIN, Role.COMPANY_ADMIN})  # cannot be customized


async def effective_permissions(db: AsyncSession, role: Role, org_id: uuid.UUID | None) -> set[str]:
    perms = set(DEFAULT_ROLE_PERMISSIONS[role])
    if role in LOCKED_ROLES or org_id is None:
        return perms
    rows = (await db.execute(
        select(RolePermission).where(RolePermission.organization_id == org_id, RolePermission.role == role.value)
    )).scalars()
    for r in rows:
        if r.permission not in ORG_PERMISSIONS:
            continue
        (perms.add if r.granted else perms.discard)(r.permission)
    return perms
