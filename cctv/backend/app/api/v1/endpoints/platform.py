"""Super Admin API (Phase 8): dashboard stats, plans, subscriptions, usage, suspend/reactivate, platform audit trail.
Every route needs `platform.manage` (Super Admin only). Nothing is hard-deleted: plans are deactivated, subscriptions are
kept as history, organizations are suspended. Payment collection is NOT implemented: no billing provider is integrated
(the payment gateway is pending approval); expiry dates and statuses are set manually by the Super Admin."""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Query, Request
from fastapi.responses import PlainTextResponse
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from ....core import audit, quota
from ....core.deps import DbSession, perm
from ....core.exceptions import ConflictError, NotFoundError, ServiceUnavailableError, ValidationError
from ....core.tenant import save
from ....models.auth import AuditLog, User
from ....models.cameras import CameraProtocol, CameraRegistry
from ....models.notifications import Notification, NotificationChannel, NotificationStatus
from ....models.occupancy import Seat
from ....models.organization import Organization
from ....models.platform import Payment, PlanTier, Subscription, SubscriptionPlan, SubscriptionStatus
from ....notifications import mailer
from ....schemas.auth import AuditLogRead
from ....schemas.common import Page
from ....schemas.organizations import OrganizationRead
from ....schemas.platform import (PaymentCreate, PaymentRead, PlanCreate, PlanRead, PlanUpdate, SubscriptionAssign, SubscriptionRead, SubscriptionRenew, SubscriptionUpdate,
                                  SuspendBody)

router = APIRouter(prefix="/platform", tags=["platform"])


def _now() -> datetime:
    return datetime.now(timezone.utc)


async def _org(db, org_id: uuid.UUID) -> Organization:
    org = await db.get(Organization, org_id)
    if org is None:
        raise NotFoundError("Organization not found")
    return org


def _sub_read(sub: Subscription, plan_name: str) -> SubscriptionRead:
    return SubscriptionRead(id=sub.id, plan_id=sub.plan_id, plan_name=plan_name, status=quota.effective_status(sub).value,
                            stored_status=sub.status.value, started_at=sub.started_at, expires_at=sub.expires_at,
                            trial_ends_at=sub.trial_ends_at, cancelled_at=sub.cancelled_at, notes=sub.notes)


async def _plan_read(db, plan: SubscriptionPlan) -> PlanRead:
    n = (await db.execute(select(func.count()).select_from(Subscription).where(
        Subscription.plan_id == plan.id, Subscription.status.in_(quota.GOOD)))).scalar_one()
    out = PlanRead.model_validate(plan)
    out.subscribers = n
    return out


# ---- dashboard ----------------------------------------------------------------------------------
@router.get("/stats")
async def stats(db: DbSession, _: User = perm("platform.manage")):
    async def count(stmt):
        return (await db.execute(stmt)).scalar_one()
    orgs = await count(select(func.count()).select_from(Organization))
    active = await count(select(func.count()).select_from(Organization).where(Organization.is_active.is_(True)))
    by_status: dict[str, int] = {s.value: 0 for s in SubscriptionStatus}
    latest: dict[uuid.UUID, Subscription] = {}
    for sub in (await db.execute(select(Subscription).order_by(Subscription.created_at))).scalars():
        latest[sub.organization_id] = sub            # last row per organization = its current subscription
    for sub in latest.values():
        by_status[quota.effective_status(sub).value] += 1
    mail = {s.value: 0 for s in (NotificationStatus.PENDING, NotificationStatus.SENT, NotificationStatus.FAILED)}
    for st, n in (await db.execute(select(Notification.status, func.count()).where(
            Notification.channel == NotificationChannel.EMAIL).group_by(Notification.status))).all():
        if st.value in mail:
            mail[st.value] = n
    recent = (await db.execute(select(Organization).order_by(Organization.created_at.desc()).limit(5))).scalars().all()
    return {
        "organizations": {"total": orgs, "active": active, "suspended": orgs - active},
        "users": await count(select(func.count()).select_from(User).where(User.organization_id.is_not(None))),
        "cameras": await count(select(func.count()).select_from(CameraRegistry)),
        "seats": await count(select(func.count()).select_from(Seat)),
        "organizations_without_subscription": orgs - len(latest),
        "subscriptions": by_status,
        "plans": await count(select(func.count()).select_from(SubscriptionPlan).where(SubscriptionPlan.is_active.is_(True))),
        "email": {"configured": mailer.load_config() is not None, **mail},
        "payment_gateway": "pending",                # no billing provider is integrated; awaiting approval
        "recent_organizations": [{"id": o.id, "name": o.name, "created_at": o.created_at, "is_active": o.is_active} for o in recent],
    }


# ---- organizations ------------------------------------------------------------------------------
@router.get("/organizations/{org_id}")
async def org_detail(org_id: uuid.UUID, db: DbSession, _: User = perm("platform.manage")):
    org = await _org(db, org_id)
    sub = await quota.current_subscription(db, org_id)
    plan = await db.get(SubscriptionPlan, sub.plan_id) if sub else None
    used = await quota.usage(db, org_id)
    return {
        "organization": OrganizationRead.model_validate(org),
        "subscription": _sub_read(sub, plan.name if plan else "?") if sub else None,
        "usage": {"cameras": {"used": used["cameras"], "limit": org.max_cameras},
                  "users": {"used": used["users"], "limit": org.max_users},
                  "branches": {"used": used["branches"], "limit": plan.max_branches if plan and sub and
                               quota.effective_status(sub) in quota.GOOD else None}},
    }


@router.post("/organizations/{org_id}/suspend", response_model=OrganizationRead)
async def suspend(org_id: uuid.UUID, body: SuspendBody, request: Request, db: DbSession,
                  actor: User = perm("platform.manage")):
    org = await _org(db, org_id)
    org.is_active = False
    audit.record(db, action="platform.organization_suspend", user=actor, org_id=org_id, resource_type="organization",
                 resource_id=org_id, detail=body.reason, request=request)
    await save(db, org)
    out = OrganizationRead.model_validate(org)
    await db.commit()
    return out


@router.post("/organizations/{org_id}/reactivate", response_model=OrganizationRead)
async def reactivate(org_id: uuid.UUID, request: Request, db: DbSession, actor: User = perm("platform.manage")):
    org = await _org(db, org_id)
    org.is_active = True
    audit.record(db, action="platform.organization_reactivate", user=actor, org_id=org_id, resource_type="organization",
                 resource_id=org_id, request=request)
    await save(db, org)
    out = OrganizationRead.model_validate(org)
    await db.commit()
    return out


# ---- plans --------------------------------------------------------------------------------------
@router.get("/plans", response_model=list[PlanRead])
async def list_plans(db: DbSession, _: User = perm("platform.manage")):
    plans = (await db.execute(select(SubscriptionPlan).order_by(SubscriptionPlan.price_monthly, SubscriptionPlan.name))).scalars().all()
    return [await _plan_read(db, p) for p in plans]


@router.post("/plans", response_model=PlanRead, status_code=201)
async def create_plan(body: PlanCreate, request: Request, db: DbSession, actor: User = perm("platform.manage")):
    if (await db.execute(select(SubscriptionPlan.id).where(func.lower(SubscriptionPlan.name) == body.name.lower()))).first():
        raise ConflictError("A plan with this name already exists")
    data = body.model_dump()
    data["tier"], data["features"] = PlanTier(data["tier"]), json.dumps(data["features"])
    plan = SubscriptionPlan(**data)
    db.add(plan)
    await db.flush()
    await db.refresh(plan)
    audit.record(db, action="platform.plan_create", user=actor, resource_type="subscription_plan", resource_id=plan.id,
                 detail=plan.name, request=request)
    out = await _plan_read(db, plan)
    await db.commit()
    return out


@router.patch("/plans/{plan_id}", response_model=PlanRead)
async def update_plan(plan_id: uuid.UUID, body: PlanUpdate, request: Request, db: DbSession,
                      actor: User = perm("platform.manage")):
    plan = await db.get(SubscriptionPlan, plan_id)
    if plan is None:
        raise NotFoundError("Plan not found")
    data = body.model_dump(exclude_unset=True)
    if "name" in data and (await db.execute(select(SubscriptionPlan.id).where(
            func.lower(SubscriptionPlan.name) == data["name"].strip().lower(), SubscriptionPlan.id != plan_id))).first():
        raise ConflictError("A plan with this name already exists")
    if "tier" in data:
        data["tier"] = PlanTier(data["tier"])
    if "features" in data:
        data["features"] = json.dumps([f.strip() for f in data["features"] if f.strip()])
    for k, v in data.items():
        setattr(plan, k, v)
    await db.flush()
    await db.refresh(plan)
    if {"max_cameras", "max_users"} & set(data):                   # keep subscribers' effective limits in step with the plan
        for sub in (await db.execute(select(Subscription).where(Subscription.plan_id == plan.id,
                                                                Subscription.status.in_(quota.GOOD)))).scalars():
            if (await quota.current_subscription(db, sub.organization_id)).id == sub.id:
                o = await db.get(Organization, sub.organization_id)
                o.max_cameras, o.max_users = plan.max_cameras, plan.max_users
    audit.record(db, action="platform.plan_update", user=actor, resource_type="subscription_plan", resource_id=plan.id,
                 detail=",".join(sorted(data)), request=request)
    out = await _plan_read(db, plan)
    await db.commit()
    return out


# ---- subscriptions ------------------------------------------------------------------------------
@router.get("/organizations/{org_id}/subscriptions", response_model=list[SubscriptionRead])
async def subscription_history(org_id: uuid.UUID, db: DbSession, _: User = perm("platform.manage")):
    await _org(db, org_id)
    rows = (await db.execute(select(Subscription, SubscriptionPlan.name).join(SubscriptionPlan, SubscriptionPlan.id == Subscription.plan_id)
                             .where(Subscription.organization_id == org_id).order_by(Subscription.created_at.desc(), Subscription.started_at.desc()))).all()
    return [_sub_read(s, n) for s, n in rows]


@router.post("/organizations/{org_id}/subscription", response_model=SubscriptionRead, status_code=201)
async def assign_subscription(org_id: uuid.UUID, body: SubscriptionAssign, request: Request, db: DbSession,
                              actor: User = perm("platform.manage")):
    """Assign a plan. Earlier current subscriptions are kept as history (marked cancelled). The plan's camera/user limits are
    copied onto the organization so every existing limit check applies. Refuses a plan the organization already exceeds."""
    org = await _org(db, org_id)
    plan = await db.get(SubscriptionPlan, body.plan_id)
    if plan is None or not plan.is_active:
        raise ValidationError("Plan not found or inactive")
    used = await quota.usage(db, org_id)
    over = [f"{k} ({used[k]} in use, plan allows {lim})" for k, lim in
            (("cameras", plan.max_cameras), ("users", plan.max_users), ("branches", plan.max_branches)) if used[k] > lim]
    if over:
        raise ConflictError("The organization already exceeds this plan: " + "; ".join(over))
    now = _now()
    for old in (await db.execute(select(Subscription).where(Subscription.organization_id == org_id,
                                                            Subscription.status.in_((SubscriptionStatus.ACTIVE, SubscriptionStatus.TRIAL))))).scalars():
        old.status, old.cancelled_at = SubscriptionStatus.CANCELLED, now
    trial = body.status == "trial"
    sub = Subscription(organization_id=org_id, plan_id=plan.id, status=SubscriptionStatus(body.status), started_at=now,
                       trial_ends_at=now + timedelta(days=plan.trial_days) if trial else None,
                       expires_at=None if trial or not body.duration_days else now + timedelta(days=body.duration_days),
                       notes=body.notes)
    db.add(sub)
    org.max_cameras, org.max_users = plan.max_cameras, plan.max_users
    await db.flush()
    await db.refresh(sub)
    audit.record(db, action="platform.subscription_assign", user=actor, org_id=org_id, resource_type="subscription",
                 resource_id=sub.id, detail=f"plan={plan.name} status={body.status}", request=request)
    out = _sub_read(sub, plan.name)
    await db.commit()
    return out


@router.patch("/organizations/{org_id}/subscription", response_model=SubscriptionRead)
async def update_subscription(org_id: uuid.UUID, body: SubscriptionUpdate, request: Request, db: DbSession,
                              actor: User = perm("platform.manage")):
    await _org(db, org_id)
    sub = await quota.current_subscription(db, org_id)
    if sub is None:
        raise NotFoundError("This organization has no subscription")
    data = body.model_dump(exclude_unset=True)
    if "status" in data:
        sub.status = SubscriptionStatus(data["status"])
        sub.cancelled_at = _now() if sub.status == SubscriptionStatus.CANCELLED else None
    if "expires_at" in data:
        sub.expires_at = data["expires_at"]
    if "notes" in data:
        sub.notes = data["notes"]
    await db.flush()
    await db.refresh(sub)
    plan = await db.get(SubscriptionPlan, sub.plan_id)
    audit.record(db, action="platform.subscription_update", user=actor, org_id=org_id, resource_type="subscription",
                 resource_id=sub.id, detail=",".join(sorted(data)), request=request)
    out = _sub_read(sub, plan.name if plan else "?")
    await db.commit()
    return out


@router.post("/organizations/{org_id}/subscription/renew", response_model=SubscriptionRead)
async def renew_subscription(org_id: uuid.UUID, body: SubscriptionRenew, request: Request, db: DbSession,
                             actor: User = perm("platform.manage")):
    """Renew (or convert a trial into) the current subscription: status becomes ACTIVE and the end date moves forward from the
    later of now and the current end date. A cancelled/suspended subscription is not renewed - assign a plan instead."""
    await _org(db, org_id)
    sub = await quota.current_subscription(db, org_id)
    if sub is None:
        raise NotFoundError("This organization has no subscription")
    if sub.status in (SubscriptionStatus.CANCELLED, SubscriptionStatus.SUSPENDED):
        raise ConflictError(f"A {sub.status.value} subscription cannot be renewed; assign a plan instead")
    now = _now()
    base = max(now, quota._aware(sub.expires_at) or now)
    sub.status, sub.trial_ends_at, sub.cancelled_at = SubscriptionStatus.ACTIVE, None, None
    sub.expires_at = base + timedelta(days=body.duration_days)
    plan = await db.get(SubscriptionPlan, sub.plan_id)
    if plan is not None:
        o = await db.get(Organization, org_id)
        o.max_cameras, o.max_users = plan.max_cameras, plan.max_users
    await db.flush()
    await db.refresh(sub)
    audit.record(db, action="platform.subscription_renew", user=actor, org_id=org_id, resource_type="subscription",
                 resource_id=sub.id, detail=f"days={body.duration_days}", request=request)
    out = _sub_read(sub, plan.name if plan else "?")
    await db.commit()
    return out


# ---- payments ledger (offline payments recorded by the operator; no payment gateway) ----------------
def _pay_read(p: Payment) -> PaymentRead:
    return PaymentRead(id=p.id, subscription_id=p.subscription_id, amount=float(p.amount), currency=p.currency, method=p.method,
                       reference=p.reference, paid_at=p.paid_at, notes=p.notes, recorded_at=p.created_at)


@router.get("/organizations/{org_id}/payments", response_model=list[PaymentRead])
async def list_payments(org_id: uuid.UUID, db: DbSession, _: User = perm("platform.manage")):
    await _org(db, org_id)
    rows = (await db.execute(select(Payment).join(Subscription, Subscription.id == Payment.subscription_id)
                             .where(Subscription.organization_id == org_id).order_by(Payment.created_at.desc()))).scalars().all()
    return [_pay_read(p) for p in rows]


@router.post("/organizations/{org_id}/payments", response_model=PaymentRead, status_code=201)
async def record_payment(org_id: uuid.UUID, body: PaymentCreate, request: Request, db: DbSession,
                         actor: User = perm("platform.manage")):
    """Record a payment received OUTSIDE the platform (bank transfer, cash, cheque, UPI). Nothing here talks to a payment
    provider and nothing is ever marked paid automatically; the Super Admin who records it is audited. The same
    (method, reference) cannot be recorded twice for a subscription. `extend_days` renews the subscription in the same step."""
    await _org(db, org_id)
    sub = await quota.current_subscription(db, org_id)
    if sub is None:
        raise ConflictError("Assign a plan before recording a payment")
    if (await db.execute(select(Payment.id).where(Payment.subscription_id == sub.id, Payment.method == body.method,
                                                  func.lower(Payment.reference) == body.reference.strip().lower()))).first():
        raise ConflictError("A payment with this method and reference is already recorded")
    pay = Payment(subscription_id=sub.id, amount=body.amount, currency=body.currency.upper(), method=body.method,
                  reference=body.reference.strip(), paid_at=body.paid_at or _now(), notes=body.notes)
    db.add(pay)
    if body.extend_days:
        if sub.status in (SubscriptionStatus.CANCELLED, SubscriptionStatus.SUSPENDED):
            raise ConflictError(f"A {sub.status.value} subscription cannot be renewed; assign a plan instead")
        base = max(_now(), quota._aware(sub.expires_at) or _now())
        sub.status, sub.trial_ends_at, sub.cancelled_at = SubscriptionStatus.ACTIVE, None, None
        sub.expires_at = base + timedelta(days=body.extend_days)
    await db.flush()
    await db.refresh(pay)
    audit.record(db, action="platform.payment_recorded", user=actor, org_id=org_id, resource_type="payment", resource_id=pay.id,
                 detail=f"{body.method} {body.currency.upper()} {body.amount} ref={body.reference.strip()[:60]}"
                        + (f" renewed+{body.extend_days}d" if body.extend_days else ""), request=request)
    out = _pay_read(pay)
    await db.commit()
    return out


# ---- operations metrics (Prometheus text format) ------------------------------------------------------
@router.get("/metrics", response_class=PlainTextResponse)
async def metrics(request: Request, db: DbSession, _: User = perm("platform.manage")):
    """Request counters/latency (this process) and a few gauges. Super Admin only."""
    from ....core.observability import METRICS
    g: dict[str, float] = {}
    m = getattr(request.app.state, "manager", None)
    if m is not None:
        g["cameras_total"] = len(m.cams)
        g["cameras_live"] = sum(rt.state.value == "LIVE" for rt in m.cams.values())
    g["organizations_total"] = (await db.execute(select(func.count()).select_from(Organization))).scalar_one()
    for st in (NotificationStatus.PENDING, NotificationStatus.FAILED):
        g[f"email_{st.value}"] = (await db.execute(select(func.count()).select_from(Notification).where(
            Notification.channel == NotificationChannel.EMAIL, Notification.status == st))).scalar_one()
    g["alert_evaluator_running"] = 1 if getattr(request.app.state, "alert_evaluator", None) else 0
    g["occupancy_engine_running"] = 1 if getattr(request.app.state, "occupancy_engine", None) else 0
    return PlainTextResponse(METRICS.render(g), media_type="text/plain; version=0.0.4")


# ---- audit trail across all organizations --------------------------------------------------------
@router.get("/audit-logs", response_model=Page[AuditLogRead])
async def platform_audit(db: DbSession, _: User = perm("platform.manage"), org_id: uuid.UUID | None = None,
                         action: str | None = Query(None, max_length=100), limit: int = Query(50, ge=1, le=200),
                         offset: int = Query(0, ge=0)):
    stmt = select(AuditLog)
    if org_id:
        stmt = stmt.where(AuditLog.organization_id == org_id)
    if action:
        stmt = stmt.where(AuditLog.action.like(f"{action}%"))
    total = (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (await db.execute(stmt.order_by(AuditLog.created_at.desc()).limit(limit).offset(offset))).scalars().all()
    return Page[AuditLogRead](items=[AuditLogRead.model_validate(r) for r in rows], total=total)


@router.get("/usage")
async def platform_usage(db: DbSession, _: User = perm("platform.manage"), limit: int = Query(50, ge=1, le=200),
                         offset: int = Query(0, ge=0), q: str | None = Query(None, max_length=100)):
    """Per-organization usage against limits for the Super Admin organization table (newest first; `q` filters by name)."""
    stmt = select(Organization)
    if q and q.strip():
        stmt = stmt.where(func.lower(Organization.name).contains(q.strip().lower(), autoescape=True))
    orgs = (await db.execute(stmt.order_by(Organization.created_at.desc()).limit(limit).offset(offset))).scalars().all()
    total = (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    items = []
    for o in orgs:
        u = await quota.usage(db, o.id)
        sub = await quota.current_subscription(db, o.id)
        plan = await db.get(SubscriptionPlan, sub.plan_id) if sub else None
        items.append({"id": o.id, "name": o.name, "slug": o.slug, "is_active": o.is_active, "created_at": o.created_at,
                      "cameras": u["cameras"], "max_cameras": o.max_cameras, "users": u["users"], "max_users": o.max_users,
                      "branches": u["branches"], "plan": plan.name if plan else None,
                      "subscription_status": quota.effective_status(sub).value if sub else None})
    return {"items": items, "total": total}


# ---- legacy (cameras.yaml) cameras: link them to an organization as platform cameras ----------------------
def _manager(request: Request):
    m = getattr(request.app.state, "manager", None)
    if m is None:
        raise ServiceUnavailableError("The camera manager is not running")
    return m


@router.get("/legacy-cameras")
async def legacy_cameras(request: Request, db: DbSession, _: User = perm("platform.manage")):
    """Cameras defined in cameras.yaml (cam1, cam2, ...) and which organization, if any, they are linked to. No credentials."""
    m = _manager(request)
    linked = {r.legacy_camera_id: (r.id, r.organization_id) for r in (await db.execute(
        select(CameraRegistry).where(CameraRegistry.legacy_camera_id.is_not(None)))).scalars()}
    orgs = {o.id: o.name for o in (await db.execute(select(Organization))).scalars()}
    out = []
    for cid, rt in m.cams.items():
        cam_id, org_id = linked.get(cid, (None, None))
        out.append({"legacy_id": cid, "name": rt.cfg.name, "model": rt.cfg.model, "mac": rt.cfg.mac, "state": rt.state.value,
                    "ip": rt.ip, "linked_camera_id": cam_id, "organization_id": org_id,
                    "organization_name": orgs.get(org_id)})
    return out


@router.post("/organizations/{org_id}/legacy-cameras/{legacy_id}", status_code=201)
async def link_legacy_camera(org_id: uuid.UUID, legacy_id: str, request: Request, db: DbSession,
                             actor: User = perm("platform.manage")):
    """Make a cameras.yaml camera visible to an organization as a platform camera so seats, occupancy, alerts and analytics
    work on it. The original KP2P/RTSP pipeline and cameras.yaml are NOT changed; no credential is copied or stored."""
    org = await _org(db, org_id)
    m = _manager(request)
    rt = m.cams.get(legacy_id)
    if rt is None:
        raise NotFoundError("No such camera in cameras.yaml")
    await quota.enforce(db, org_id, "cameras")
    cam = CameraRegistry(organization_id=org_id, name=rt.cfg.name, host=rt.ip or getattr(rt.cfg, "last_known_ip", None),
                         last_known_ip=rt.ip or getattr(rt.cfg, "last_known_ip", None), protocol=CameraProtocol.KP2P,
                         manufacturer=None, model=rt.cfg.model, mac_address=rt.cfg.mac, firmware=getattr(rt.cfg, "firmware", None),
                         external_id=legacy_id, legacy_camera_id=legacy_id, device_type="camera")
    db.add(cam)
    try:
        await db.flush()
    except IntegrityError:
        raise ConflictError("This camera is already linked to an organization")
    audit.record(db, action="platform.legacy_camera_link", user=actor, org_id=org_id, resource_type="camera",
                 resource_id=cam.id, detail=f"legacy={legacy_id}", request=request)
    await db.commit()
    runtime = getattr(request.app.state, "saas_runtime", None)
    if runtime is not None:
        runtime.apply_bridge(cam.id, legacy_id, False)
    return {"id": cam.id, "organization": org.name, "legacy_id": legacy_id, "state": rt.state.value}
