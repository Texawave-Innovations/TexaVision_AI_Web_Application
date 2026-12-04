"""Subscription expiry notices: one in-app notice per organization admin when a subscription is about to expire (7 days) and
when it has expired. Idempotent through dedupe keys (one row per subscription+stage+admin), so passes can overlap safely."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..core import quota
from ..models.auth import Role, User
from ..models.platform import Subscription, SubscriptionPlan
from .service import create_in_app

log = logging.getLogger("notifications.subscription")
WARN_DAYS = 7


def _end(sub: Subscription):
    return quota._aware(sub.trial_ends_at if sub.trial_ends_at else sub.expires_at)


async def sweep(factory: async_sessionmaker[AsyncSession], now: datetime | None = None) -> int:
    now = now or datetime.now(timezone.utc)
    created = 0
    async with factory() as db:
        subs = (await db.execute(select(Subscription).where(Subscription.status.in_(quota.GOOD)))).scalars().all()
        for sub in subs:
            end = _end(sub)
            if end is None:
                continue
            stage = "expired" if end < now else ("expiring" if end - now <= timedelta(days=WARN_DAYS) else None)
            if stage is None:
                continue
            plan = await db.get(SubscriptionPlan, sub.plan_id)
            pname = plan.name if plan else ""
            admins = (await db.execute(select(User.id).where(User.organization_id == sub.organization_id, User.is_active.is_(True),
                                                             User.role == Role.COMPANY_ADMIN))).scalars().all()
            if stage == "expired":
                subject = "Subscription expired"
                body = (f"Your {pname} subscription ended on {end:%Y-%m-%d}. Adding cameras, users and branches is blocked "
                        "until it is renewed; existing data is kept. Contact your administrator to renew.")
            else:
                subject = "Subscription expires soon"
                body = f"Your {pname} subscription ends on {end:%Y-%m-%d}. Contact your administrator to renew it."
            created += await create_in_app(db, org_id=sub.organization_id, user_ids=admins,
                                           dedupe_key=f"subscription:{sub.id}:{stage}", subject=subject, body=body,
                                           resource_type="subscription", resource_id=str(sub.id), sent_at=now)
        await db.commit()
    return created
