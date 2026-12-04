"""Notification centre API (Phase 6B): a user's own in-app notifications and delivery preferences.

Scoping: every query is restricted to the caller's organization AND the caller's own user id (and the in-app channel).
Another user's notification, in the same or another organization, is simply "not found" (404) - its existence is never
confirmed. No extra permission is required: every authenticated, active organization member owns a notification inbox.
Mutating endpoints commit BEFORE responding so a client that re-reads immediately never sees stale state.
E-mail (Phase 6C) is opt-in per user and sent by the background dispatcher; /notifications/delivery and /test-email are admin tools.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Query, Request
from sqlalchemy import func, select, update

from ....core import audit
from ....core.deps import CurrentUser, DbSession, OrgId, perm
from ....core.exceptions import ConflictError, ForbiddenError, NotFoundError
from ....models.auth import User
from ....models.notifications import Notification, NotificationChannel, NotificationPreference, NotificationStatus
from ....notifications import mailer
from ....notifications.service import DEFAULT_EMAIL, DEFAULT_IN_APP, EVENT_TYPES, dialect_insert
from ....schemas.common import Page
from ....schemas.notifications import NotificationRead, PreferenceRead, PreferencesUpdate, ReadAllResult, UnreadCount

router = APIRouter(tags=["notifications"])


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _mine(user: User):
    """The caller's own in-app notifications. A platform user (no organization) has none."""
    return select(Notification).where(
        Notification.user_id == user.id, Notification.organization_id == user.organization_id,
        Notification.channel == NotificationChannel.IN_APP)


def _read(n: Notification) -> NotificationRead:
    return NotificationRead(id=n.id, subject=n.subject, body=n.body, created_at=n.created_at, read_at=n.read_at,
                            is_read=n.read_at is not None, resource_type=n.resource_type, resource_id=n.resource_id)


@router.get("/notifications", response_model=Page[NotificationRead])
async def list_notifications(user: CurrentUser, db: DbSession, unread: bool = False,
                             limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0)):
    if user.organization_id is None:
        return Page[NotificationRead](items=[], total=0)
    stmt = _mine(user)
    if unread:
        stmt = stmt.where(Notification.read_at.is_(None))
    total = (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (await db.execute(stmt.order_by(Notification.created_at.desc(), Notification.id.desc())
                             .limit(limit).offset(offset))).scalars().all()
    return Page[NotificationRead](items=[_read(n) for n in rows], total=total)


@router.get("/notifications/unread-count", response_model=UnreadCount)
async def unread_count(user: CurrentUser, db: DbSession):
    if user.organization_id is None:
        return UnreadCount(unread=0)
    stmt = _mine(user).where(Notification.read_at.is_(None))
    return UnreadCount(unread=(await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one())


@router.post("/notifications/read-all", response_model=ReadAllResult)
async def read_all(user: CurrentUser, db: DbSession):
    if user.organization_id is None:
        return ReadAllResult(updated=0)
    res = await db.execute(update(Notification).where(
        Notification.user_id == user.id, Notification.organization_id == user.organization_id,
        Notification.channel == NotificationChannel.IN_APP, Notification.read_at.is_(None)
    ).values(read_at=_now(), status=NotificationStatus.READ).execution_options(synchronize_session=False))
    await db.commit()
    return ReadAllResult(updated=res.rowcount or 0)


async def _preferences(db, user: User) -> list[PreferenceRead]:
    stored: dict[str, NotificationPreference] = {}
    if user.organization_id is not None:
        stored = {p.event_type: p for p in (await db.execute(select(NotificationPreference).where(
            NotificationPreference.organization_id == user.organization_id,
            NotificationPreference.user_id == user.id))).scalars()}
    out = []
    for et, description in EVENT_TYPES.items():
        p = stored.get(et)
        out.append(PreferenceRead(event_type=et, description=description, is_default=p is None,
                                  in_app=p.in_app if p else DEFAULT_IN_APP, email=p.email if p else DEFAULT_EMAIL))
    return out


@router.get("/notifications/preferences", response_model=list[PreferenceRead])
async def get_preferences(user: CurrentUser, db: DbSession):
    return await _preferences(db, user)


@router.put("/notifications/preferences", response_model=list[PreferenceRead])
async def update_preferences(body: PreferencesUpdate, request: Request, user: CurrentUser, db: DbSession):
    if user.organization_id is None:
        raise ForbiddenError("Platform accounts have no organization notification preferences")
    ins = dialect_insert(db)(NotificationPreference)
    for item in body.items:
        await db.execute(ins.values(organization_id=user.organization_id, user_id=user.id, event_type=item.event_type,
                                    in_app=item.in_app, email=item.email)
                         .on_conflict_do_update(index_elements=["organization_id", "user_id", "event_type"],
                                                set_={"in_app": item.in_app, "email": item.email, "updated_at": func.now()}))
    audit.record(db, action="notification.preferences.update", user=user, org_id=user.organization_id,
                 resource_type="notification_preferences", resource_id=user.id,
                 detail=", ".join(f"{i.event_type}: in_app={i.in_app} email={i.email}" for i in body.items), request=request)
    await db.commit()
    return await _preferences(db, user)


@router.post("/notifications/{notification_id}/read", response_model=NotificationRead)
async def mark_read(notification_id: uuid.UUID, user: CurrentUser, db: DbSession):
    n = (await db.execute(_mine(user).where(Notification.id == notification_id))).scalar_one_or_none()
    if n is None:                                  # not yours / other tenant / unknown: indistinguishable on purpose
        raise NotFoundError("Notification not found")
    if n.read_at is None:                          # idempotent: a second call keeps the original read time
        n.read_at, n.status = _now(), NotificationStatus.READ
        await db.commit()
        await db.refresh(n)
    return _read(n)


# ---- e-mail delivery administration (Phase 6C) -----------------------------------------------------------------
@router.get("/notifications/delivery")
async def delivery_status(db: DbSession, org_id: OrgId, _: User = perm("notifications.manage")):
    """Outbox health for the organization. Never exposes SMTP settings, only whether e-mail is configured."""
    counts = {st.value: 0 for st in (NotificationStatus.PENDING, NotificationStatus.SENT, NotificationStatus.FAILED)}
    for st, n in (await db.execute(select(Notification.status, func.count()).where(
            Notification.organization_id == org_id, Notification.channel == NotificationChannel.EMAIL
    ).group_by(Notification.status))).all():
        if st.value in counts:
            counts[st.value] = n
    failed = (await db.execute(select(Notification).where(
        Notification.organization_id == org_id, Notification.channel == NotificationChannel.EMAIL,
        Notification.status == NotificationStatus.FAILED).order_by(Notification.created_at.desc()).limit(10))).scalars().all()
    return {"smtp_configured": mailer.load_config() is not None, "email": counts,
            "recent_failures": [{"id": n.id, "subject": n.subject, "attempts": n.attempts, "error": n.error,
                                 "created_at": n.created_at} for n in failed]}


@router.post("/notifications/test-email", status_code=202)
async def test_email(request: Request, db: DbSession, org_id: OrgId, user: User = perm("notifications.manage")):
    """Queue ONE test e-mail to the caller's own address (never to anyone else); the dispatcher sends it shortly."""
    if mailer.load_config() is None:
        raise ConflictError("E-mail is not configured on this server")
    from ....notifications.service import create_email
    now = _now()
    await create_email(db, org_id=org_id, user_ids=[user.id], dedupe_key=f"test-email:{uuid.uuid4()}",
                       subject="TexaVision AI test e-mail", body="This is a test e-mail from TexaVision AI notifications.",
                       resource_type="test_email", resource_id=None, due_at=now)
    audit.record(db, action="notification.test_email", user=user, org_id=org_id, resource_type="notifications",
                 resource_id=user.id, request=request)
    await db.commit()
    return {"queued": True}
