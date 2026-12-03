"""In-app vacancy notifications. Recipients are configured per organization (OccupancyPolicy.notify_roles).

Phase 6 will add richer routing/e-mail on top of the same hook; this module only creates in-app Notification rows,
idempotently (one per user per event), inside the caller's transaction.
"""
from __future__ import annotations

import logging
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.auth import Role, User
from ..models.notifications import Notification, NotificationChannel, NotificationStatus

log = logging.getLogger("occupancy.notify")
RESOURCE_TYPE = "occupancy_event"


def parse_roles(csv: str) -> list[Role]:
    out: list[Role] = []
    for part in (csv or "").split(","):
        try:
            r = Role(part.strip())
        except ValueError:
            continue
        if r is not Role.SUPER_ADMIN and r not in out:  # platform staff are never tenant notification targets
            out.append(r)
    return out


async def notify_vacancy(db: AsyncSession, *, org_id, event_id, seat_label: str, workstation_name: str,
                         confirmed_at: datetime, confirm_seconds: float, roles_csv: str) -> int:
    """Create in-app notifications for active users of `org_id` whose role is configured. Returns how many were new."""
    roles = parse_roles(roles_csv)
    if not roles:
        return 0
    users = (await db.execute(select(User.id).where(User.organization_id == org_id, User.is_active.is_(True),
                                                    User.role.in_(roles)))).scalars().all()
    if not users:
        return 0
    already = set((await db.execute(select(Notification.user_id).where(
        Notification.organization_id == org_id, Notification.resource_type == RESOURCE_TYPE,
        Notification.resource_id == str(event_id)))).scalars().all())
    subject = f"Seat vacant: {seat_label}"
    body = (f"{seat_label} ({workstation_name}) has been vacant since {confirmed_at:%Y-%m-%d %H:%M:%S} UTC "
            f"(confirmed after {confirm_seconds:g} s).")
    n = 0
    for uid in users:
        if uid in already:
            continue
        db.add(Notification(organization_id=org_id, user_id=uid, channel=NotificationChannel.IN_APP, subject=subject,
                            body=body, status=NotificationStatus.SENT, sent_at=confirmed_at,
                            resource_type=RESOURCE_TYPE, resource_id=str(event_id)))
        n += 1
    return n
