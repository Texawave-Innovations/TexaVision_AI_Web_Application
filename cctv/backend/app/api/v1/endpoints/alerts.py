"""Alert rules and notification templates (Phase 6D). Org-scoped; permission `notifications.manage`; every change audited.
Rules and templates are deactivated (is_active=false), never hard-deleted, so history keeps pointing at them."""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Request
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from ....core import audit
from ....core.deps import DbSession, OrgId, perm
from ....core.exceptions import ConflictError, NotFoundError, ValidationError
from ....core.tenant import get_scoped, scoped
from ....models.auth import User
from ....models.cameras import CameraRegistry
from ....models.notifications import AlertRule, NotificationChannel, NotificationTemplate
from ....models.occupancy import Seat, Workstation
from ....models.organization import Team
from ....notifications.service import ALLOWED_PLACEHOLDERS, EVENT_TYPES
from ....schemas.alerts import (AlertRuleCreate, AlertRuleRead, AlertRuleUpdate, TemplateCatalog, TemplateCreate,
                                TemplateRead, TemplateUpdate)

router = APIRouter(tags=["alerts"])


async def _check_scope(db, org_id, data: dict):
    for field, model, label in (("camera_id", CameraRegistry, "Camera"), ("workstation_id", Workstation, "Workstation"),
                                ("seat_id", Seat, "Seat"), ("team_id", Team, "Team")):
        if data.get(field) is not None:
            try:
                await get_scoped(db, model, org_id, data[field])
            except NotFoundError:
                raise ValidationError(f"{label} does not belong to this organization")


# ---- alert rules ----------------------------------------------------------------------------------
@router.get("/alert-rules", response_model=list[AlertRuleRead])
async def list_rules(db: DbSession, org_id: OrgId, _: User = perm("notifications.manage")):
    return (await db.execute(scoped(AlertRule, org_id).order_by(AlertRule.name))).scalars().all()


@router.post("/alert-rules", response_model=AlertRuleRead, status_code=201)
async def create_rule(body: AlertRuleCreate, request: Request, db: DbSession, org_id: OrgId,
                      actor: User = perm("notifications.manage")):
    data = body.model_dump()
    await _check_scope(db, org_id, data)
    rule = AlertRule(organization_id=org_id, **data)
    db.add(rule)
    try:
        await db.flush()
    except IntegrityError:
        raise ConflictError("An alert rule with this name already exists")
    await db.refresh(rule)
    audit.record(db, action="alert_rule.create", user=actor, org_id=org_id, resource_type="alert_rule", resource_id=rule.id,
                 detail=f"{rule.event_type}: {rule.name}", request=request)
    out = AlertRuleRead.model_validate(rule)
    await db.commit()
    return out


@router.get("/alert-rules/{rule_id}", response_model=AlertRuleRead)
async def get_rule(rule_id: uuid.UUID, db: DbSession, org_id: OrgId, _: User = perm("notifications.manage")):
    return await get_scoped(db, AlertRule, org_id, rule_id)


@router.patch("/alert-rules/{rule_id}", response_model=AlertRuleRead)
async def update_rule(rule_id: uuid.UUID, body: AlertRuleUpdate, request: Request, db: DbSession, org_id: OrgId,
                      actor: User = perm("notifications.manage")):
    rule = await get_scoped(db, AlertRule, org_id, rule_id)
    data = body.model_dump(exclude_unset=True)
    for k, v in data.items():
        setattr(rule, k, v)
    if rule.event_type == "seat_vacant_long" and rule.threshold_seconds is None:
        raise ValidationError("threshold_seconds is required for seat_vacant_long")
    try:
        await db.flush()
    except IntegrityError:
        raise ConflictError("An alert rule with this name already exists")
    await db.refresh(rule)
    audit.record(db, action="alert_rule.update", user=actor, org_id=org_id, resource_type="alert_rule", resource_id=rule.id,
                 detail=",".join(sorted(data)), request=request)
    out = AlertRuleRead.model_validate(rule)
    await db.commit()
    return out


# ---- notification templates -----------------------------------------------------------------------
@router.get("/notification-templates/catalog", response_model=list[TemplateCatalog])
async def template_catalog(_: User = perm("notifications.manage")):
    """Event types and the {{placeholders}} a template may use, so the UI never has to guess."""
    return [TemplateCatalog(event_type=e, description=d, placeholders=sorted(ALLOWED_PLACEHOLDERS.get(e, ())))
            for e, d in EVENT_TYPES.items()]


@router.get("/notification-templates", response_model=list[TemplateRead])
async def list_templates(db: DbSession, org_id: OrgId, _: User = perm("notifications.manage")):
    return (await db.execute(scoped(NotificationTemplate, org_id).order_by(NotificationTemplate.event_type,
                                                                           NotificationTemplate.name))).scalars().all()


@router.post("/notification-templates", response_model=TemplateRead, status_code=201)
async def create_template(body: TemplateCreate, request: Request, db: DbSession, org_id: OrgId,
                          actor: User = perm("notifications.manage")):
    data = body.model_dump()
    data["channel"] = NotificationChannel(data["channel"])
    tpl = NotificationTemplate(organization_id=org_id, **data)
    db.add(tpl)
    try:
        await db.flush()
    except IntegrityError:
        raise ConflictError("An active template already exists for this event type and channel; deactivate it first")
    await db.refresh(tpl)
    audit.record(db, action="notification_template.create", user=actor, org_id=org_id, resource_type="notification_template",
                 resource_id=tpl.id, detail=f"{tpl.event_type}/{tpl.channel.value}", request=request)
    out = TemplateRead.model_validate(tpl)
    await db.commit()
    return out


@router.patch("/notification-templates/{tpl_id}", response_model=TemplateRead)
async def update_template(tpl_id: uuid.UUID, body: TemplateUpdate, request: Request, db: DbSession, org_id: OrgId,
                          actor: User = perm("notifications.manage")):
    tpl = await get_scoped(db, NotificationTemplate, org_id, tpl_id)
    data = body.model_dump(exclude_unset=True)
    for k, v in data.items():
        setattr(tpl, k, v)
    # Re-validate placeholders against the final text.
    from ....schemas.alerts import TemplateBase
    try:
        TemplateBase(name=tpl.name, event_type=tpl.event_type, channel=tpl.channel.value, subject=tpl.subject,
                     body=tpl.body, is_active=tpl.is_active)
    except ValueError as e:
        raise ValidationError(str(e))
    try:
        await db.flush()
    except IntegrityError:
        raise ConflictError("An active template already exists for this event type and channel; deactivate it first")
    await db.refresh(tpl)
    audit.record(db, action="notification_template.update", user=actor, org_id=org_id, resource_type="notification_template",
                 resource_id=tpl.id, detail=",".join(sorted(data)), request=request)
    out = TemplateRead.model_validate(tpl)
    await db.commit()
    return out
