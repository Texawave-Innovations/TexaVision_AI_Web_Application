"""Subscription status and plan-limit enforcement (Phase 8). Additive: an organization with no subscription behaves exactly
as before (limits come from organizations.max_cameras / max_users). Assigning a plan copies its camera/user limits onto the
organization, so the existing enforcement in the camera and user endpoints keeps working unchanged; branch limits and the
"subscription is not in good standing" gate are enforced here."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.auth import User
from ..models.cameras import CameraRegistry
from ..models.organization import Branch
from ..models.platform import Subscription, SubscriptionPlan, SubscriptionStatus
from .exceptions import ConflictError, ForbiddenError

GOOD = (SubscriptionStatus.ACTIVE, SubscriptionStatus.TRIAL)


def _aware(dt: datetime | None) -> datetime | None:
    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def effective_status(sub: Subscription, now: datetime | None = None) -> SubscriptionStatus:
    """Stored status, except an ACTIVE/TRIAL subscription past its end date is reported (and treated) as EXPIRED."""
    now = now or datetime.now(timezone.utc)
    if sub.status == SubscriptionStatus.TRIAL and _aware(sub.trial_ends_at) and _aware(sub.trial_ends_at) < now:
        return SubscriptionStatus.EXPIRED
    if sub.status in GOOD and _aware(sub.expires_at) and _aware(sub.expires_at) < now:
        return SubscriptionStatus.EXPIRED
    return sub.status


async def current_subscription(db: AsyncSession, org_id: uuid.UUID) -> Subscription | None:
    return (await db.execute(select(Subscription).where(Subscription.organization_id == org_id)
                             .order_by(Subscription.created_at.desc(), Subscription.started_at.desc()).limit(1))).scalar_one_or_none()


async def usage(db: AsyncSession, org_id: uuid.UUID) -> dict[str, int]:
    async def n(stmt):
        return (await db.execute(stmt)).scalar_one()
    return {
        "cameras": await n(select(func.count()).select_from(CameraRegistry).where(CameraRegistry.organization_id == org_id)),
        "users": await n(select(func.count()).select_from(User).where(User.organization_id == org_id, User.is_active.is_(True))),
        "branches": await n(select(func.count()).select_from(Branch).where(Branch.organization_id == org_id)),
    }


async def enforce(db: AsyncSession, org_id: uuid.UUID, resource: str) -> None:
    """Call before creating a camera / user / branch. Raises 403 when the subscription is expired/cancelled/suspended and,
    for branches, 409 when the plan's branch limit is reached."""
    sub = await current_subscription(db, org_id)
    if sub is None:
        return
    st = effective_status(sub)
    if st not in GOOD:
        raise ForbiddenError(f"Subscription is {st.value}. Contact your administrator to renew it.")
    if resource == "branches":
        plan = await db.get(SubscriptionPlan, sub.plan_id)
        if plan is not None:
            have = (await usage(db, org_id))["branches"]
            if have >= plan.max_branches:
                raise ConflictError(f"Branch limit reached for the {plan.name} plan ({plan.max_branches})")
