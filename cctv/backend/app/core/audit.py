"""Audit trail helper. Entries are flushed with the caller's transaction (or committed explicitly by the caller)."""
from __future__ import annotations

import uuid

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.auth import AuditLog, User


def record(db: AsyncSession, *, action: str, user: User | None = None, org_id: uuid.UUID | None = None,
           resource_type: str | None = None, resource_id: object | None = None, detail: str | None = None,
           request: Request | None = None) -> None:
    """Never put passwords, tokens or secrets in `detail`."""
    db.add(AuditLog(
        user_id=user.id if user else None,
        organization_id=org_id if org_id is not None else (user.organization_id if user else None),
        action=action, resource_type=resource_type,
        resource_id=str(resource_id) if resource_id is not None else None,
        detail=detail,
        ip_address=(request.client.host if request and request.client else None),
        user_agent=(request.headers.get("user-agent", "")[:512] if request else None),
    ))
