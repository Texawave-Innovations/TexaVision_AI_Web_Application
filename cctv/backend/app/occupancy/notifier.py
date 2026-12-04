"""In-app vacancy notifications. Recipients are configured per organization (OccupancyPolicy.notify_roles).

Phase 6B: this hook now runs on the shared notification core (app.notifications.service). Behaviour with no alert rules and
no preferences is unchanged: active users whose role is in notify_roles each get ONE in-app notification per vacancy
event. New in 6B: a user's own preference (in-app OFF) is respected, the organization's active template (if any) is used
instead of the built-in wording, and de-duplication is enforced by the database (dedupe_key), not only by a prior SELECT.
No e-mail is sent from here (Phase 6C). Runs inside the caller's transaction.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.auth import Role, User
from ..models.notifications import Notification, NotificationChannel
from ..models.occupancy import OccupancyEvent
from ..notifications.alerts import active_rules, channels_of, rule_matches, rule_users, seat_scope
from ..notifications.service import EVENT_SEAT_VACANT, deliver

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


def dedupe_key_for(event_id) -> str:
    return f"{RESOURCE_TYPE}:{event_id}"


async def notify_vacancy(db: AsyncSession, *, org_id, event_id, seat_label: str, workstation_name: str,
                         confirmed_at: datetime, confirm_seconds: float, roles_csv: str, seat_id=None) -> int:
    """Create in-app notifications for active users of `org_id` whose role is configured. Returns how many were new."""
    values = {"seat_label": seat_label, "workstation_name": workstation_name,
              "confirmed_at": f"{confirmed_at:%Y-%m-%d %H:%M:%S}", "confirm_seconds": f"{confirm_seconds:g}"}
    if seat_id is not None:
        rules = await active_rules(db, org_id, EVENT_SEAT_VACANT)
        if rules:                                          # configured alert rules REPLACE the policy-role default
            scope = await seat_scope(db, seat_id)
            created = 0
            for rule in rules:
                if not rule_matches(rule, scope):
                    continue
                if rule.cooldown_seconds and (await db.execute(select(OccupancyEvent.id).where(
                        OccupancyEvent.seat_id == seat_id, OccupancyEvent.id != event_id,
                        OccupancyEvent.notified_at.is_not(None),
                        OccupancyEvent.notified_at >= confirmed_at - timedelta(seconds=rule.cooldown_seconds)).limit(1))).first():
                    continue                               # same seat alerted within the cooldown window
                created += await deliver(db, org_id=org_id, event_type=EVENT_SEAT_VACANT,
                                         user_ids=await rule_users(db, org_id, rule), values=values,
                                         dedupe_key=f"rule:{rule.id}:event:{event_id}", at=confirmed_at, rule_id=rule.id,
                                         channels=channels_of(rule), resource_type=RESOURCE_TYPE, resource_id=str(event_id))
            return created
    roles = parse_roles(roles_csv)
    if not roles:
        return 0
    users = (await db.execute(select(User.id).where(User.organization_id == org_id, User.is_active.is_(True),
                                                    User.role.in_(roles)))).scalars().all()
    if not users:
        return 0
    # Rows created before the dedupe key existed identify their event only through resource_type/resource_id.
    already = set((await db.execute(select(Notification.user_id).where(
        Notification.organization_id == org_id, Notification.channel == NotificationChannel.IN_APP,
        Notification.resource_type == RESOURCE_TYPE, Notification.resource_id == str(event_id)))).scalars().all())
    return await deliver(db, org_id=org_id, event_type=EVENT_SEAT_VACANT, user_ids=users,
                         dedupe_key=dedupe_key_for(event_id), at=confirmed_at, rule_id=None,
                         resource_type=RESOURCE_TYPE, resource_id=str(event_id), skip_users=already,
                         values=values)
