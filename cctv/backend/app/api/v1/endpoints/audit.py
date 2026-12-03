from __future__ import annotations

import uuid

from fastapi import APIRouter, Query
from sqlalchemy import func, select

from ....core.deps import DbSession, OrgId, perm
from ....models.auth import AuditLog, User
from ....schemas.auth import AuditLogRead
from ....schemas.common import Page

router = APIRouter(tags=["audit"])


@router.get("/audit-logs", response_model=Page[AuditLogRead])
async def list_audit_logs(db: DbSession, org_id: OrgId, _: User = perm("audit.read"),
                          action: str | None = Query(None, max_length=100), user_id: uuid.UUID | None = None,
                          limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)):
    stmt = select(AuditLog).where(AuditLog.organization_id == org_id)
    if action:
        stmt = stmt.where(AuditLog.action == action)
    if user_id:
        stmt = stmt.where(AuditLog.user_id == user_id)
    total = (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (await db.execute(stmt.order_by(AuditLog.created_at.desc()).limit(limit).offset(offset))).scalars().all()
    return Page[AuditLogRead](items=[AuditLogRead.model_validate(r) for r in rows], total=total)
