"""Organization settings (own org), platform-level organization admin, and branches/departments/teams."""
# NOTE: no `from __future__ import annotations` here - the structure router factory builds annotations at runtime.
import uuid

from fastapi import APIRouter, Query, Request
from sqlalchemy import func, select

from ....core import audit, quota
from ....core.deps import DbSession, OrgId, perm
from ....core.exceptions import NotFoundError, ValidationError
from ....core.tenant import get_scoped, save, scoped
from ....models.auth import User
from ....models.organization import Branch, Department, Organization, Team
from ....schemas.common import Page
from ....schemas.organizations import (BranchCreate, BranchRead, BranchUpdate, DepartmentCreate, DepartmentRead,
                                       DepartmentUpdate, OrganizationRead, OrganizationUpdate,
                                       PlatformOrganizationUpdate, TeamCreate, TeamRead, TeamUpdate)

router = APIRouter(tags=["organizations"])


@router.get("/organizations/current", response_model=OrganizationRead)
async def current_org(db: DbSession, org_id: OrgId, _: User = perm("org.read")):
    return await db.get(Organization, org_id)


@router.get("/organizations/current/subscription")
async def current_subscription(db: DbSession, org_id: OrgId, _: User = perm("org.read")):
    """The organization's own plan, status, limits and live usage (read-only; changes are made by the platform operator)."""
    from datetime import datetime, timezone

    from ....models.platform import SubscriptionPlan
    sub = await quota.current_subscription(db, org_id)
    org = await db.get(Organization, org_id)
    used = await quota.usage(db, org_id)
    plan = await db.get(SubscriptionPlan, sub.plan_id) if sub else None
    end = (sub.trial_ends_at or sub.expires_at) if sub else None
    days = None if end is None else (quota._aware(end) - datetime.now(timezone.utc)).days
    return {"has_subscription": sub is not None, "plan": plan.name if plan else None,
            "status": quota.effective_status(sub).value if sub else None, "ends_at": end, "days_remaining": days,
            "limits": {"cameras": plan.max_cameras if plan else org.max_cameras, "users": plan.max_users if plan else org.max_users,
                       "branches": plan.max_branches if plan else None},
            "usage": used}


@router.get("/organizations/current/payments")
async def current_payments(db: DbSession, org_id: OrgId, _: User = perm("org.manage")):
    """The organization's own payment history (read-only; payments are recorded by the platform operator)."""
    from ....models.platform import Payment, Subscription
    rows = (await db.execute(select(Payment).join(Subscription, Subscription.id == Payment.subscription_id)
                             .where(Subscription.organization_id == org_id).order_by(Payment.created_at.desc()))).scalars().all()
    return [{"id": p.id, "amount": float(p.amount), "currency": p.currency, "method": p.method, "reference": p.reference,
             "paid_at": p.paid_at} for p in rows]


@router.patch("/organizations/current", response_model=OrganizationRead)
async def update_current_org(body: OrganizationUpdate, request: Request, db: DbSession, org_id: OrgId,
                             actor: User = perm("org.manage")):
    org = await db.get(Organization, org_id)
    changed = body.model_dump(exclude_unset=True)
    for k, v in changed.items():
        setattr(org, k, v)
    if changed:
        audit.record(db, action="organization.update", user=actor, org_id=org_id, resource_type="organization",
                     resource_id=org_id, detail=",".join(sorted(changed)), request=request)
    await save(db, org)
    return org


# ---- platform (Super Admin) ------------------------------------------------------------------
@router.get("/platform/organizations", response_model=Page[OrganizationRead])
async def platform_list(db: DbSession, _: User = perm("platform.manage"),
                        limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)):
    rows = (await db.execute(select(Organization).order_by(Organization.created_at).limit(limit).offset(offset))).scalars().all()
    total = (await db.execute(select(func.count()).select_from(Organization))).scalar_one()
    return Page[OrganizationRead](items=[OrganizationRead.model_validate(r) for r in rows], total=total)


@router.patch("/platform/organizations/{org_id}", response_model=OrganizationRead)
async def platform_update(org_id: uuid.UUID, body: PlatformOrganizationUpdate, request: Request, db: DbSession,
                          actor: User = perm("platform.manage")):
    org = await db.get(Organization, org_id)
    if org is None:
        raise NotFoundError("Organization not found")
    changed = body.model_dump(exclude_unset=True)
    for k, v in changed.items():
        setattr(org, k, v)
    audit.record(db, action="platform.organization_update", user=actor, org_id=org_id, resource_type="organization",
                 resource_id=org_id, detail=",".join(sorted(changed)), request=request)
    await save(db, org)
    return org


# ---- branches / departments / teams ----------------------------------------------------------
async def _in_org(db, model, org_id, obj_id, label):
    if obj_id is None:
        return
    try:
        await get_scoped(db, model, org_id, obj_id)
    except NotFoundError:
        raise ValidationError(f"{label} does not belong to this organization")


def _structure_routes(path: str, model, Create, Update, Read, fk_checks: dict):
    """CRUD (no hard delete: set is_active=false) for one org-scoped structure resource."""
    r = APIRouter(prefix=f"/{path}", tags=["structure"])
    name = model.__name__.lower()

    async def _check_fks(db, org_id, data: dict):
        for field, (fk_model, label) in fk_checks.items():
            await _in_org(db, fk_model, org_id, data.get(field), label)

    @r.get("", response_model=list[Read])
    async def list_(db: DbSession, org_id: OrgId, _: User = perm("structure.read")):
        return (await db.execute(scoped(model, org_id).order_by(model.name))).scalars().all()

    @r.post("", response_model=Read, status_code=201)
    async def create(body: Create, request: Request, db: DbSession, org_id: OrgId,
                     actor: User = perm("structure.manage")):
        data = body.model_dump()
        await _check_fks(db, org_id, data)
        if model is Branch:
            await quota.enforce(db, org_id, "branches")
        obj = model(organization_id=org_id, **data)
        db.add(obj)
        await db.flush()
        audit.record(db, action=f"{name}.create", user=actor, org_id=org_id, resource_type=name, resource_id=obj.id, request=request)
        return obj

    @r.get("/{obj_id}", response_model=Read)
    async def get_one(obj_id: uuid.UUID, db: DbSession, org_id: OrgId, _: User = perm("structure.read")):
        return await get_scoped(db, model, org_id, obj_id)

    @r.patch("/{obj_id}", response_model=Read)
    async def update(obj_id: uuid.UUID, body: Update, request: Request, db: DbSession, org_id: OrgId,
                     actor: User = perm("structure.manage")):
        obj = await get_scoped(db, model, org_id, obj_id)
        data = body.model_dump(exclude_unset=True)
        await _check_fks(db, org_id, data)
        for k, v in data.items():
            setattr(obj, k, v)
        audit.record(db, action=f"{name}.update", user=actor, org_id=org_id, resource_type=name, resource_id=obj.id,
                     detail=",".join(sorted(data)), request=request)
        await save(db, obj)
        return obj

    return r


router.include_router(_structure_routes("branches", Branch, BranchCreate, BranchUpdate, BranchRead, {}))
router.include_router(_structure_routes("departments", Department, DepartmentCreate, DepartmentUpdate, DepartmentRead,
                                        {"branch_id": (Branch, "Branch")}))
router.include_router(_structure_routes("teams", Team, TeamCreate, TeamUpdate, TeamRead,
                                        {"department_id": (Department, "Department")}))
