"""Alert-rule and notification-template schemas (Phase 6D)."""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ..notifications.service import ALLOWED_PLACEHOLDERS, EVENT_TYPES, _PLACEHOLDER
from ..occupancy.notifier import parse_roles

Channel = Literal["in_app", "email"]


class AlertRuleBase(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    event_type: Literal["seat_vacant", "seat_vacant_long", "camera_offline"]
    camera_id: uuid.UUID | None = None
    workstation_id: uuid.UUID | None = None
    seat_id: uuid.UUID | None = None
    team_id: uuid.UUID | None = None
    threshold_seconds: int | None = Field(default=None, ge=1, le=604800)
    recipient_roles: str = "company_admin,manager"
    channels: str = "in_app"
    cooldown_seconds: int = Field(default=900, ge=0, le=604800)
    is_active: bool = True

    @field_validator("name")
    @classmethod
    def _strip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("Name must not be blank")
        return v

    @field_validator("recipient_roles")
    @classmethod
    def _roles(cls, v: str) -> str:
        roles = parse_roles(v)
        if not roles:
            raise ValueError("At least one valid recipient role is required (company_admin, manager, team_lead, employee, viewer)")
        return ",".join(r.value for r in roles)

    @field_validator("channels")
    @classmethod
    def _channels(cls, v: str) -> str:
        parts = list(dict.fromkeys(p.strip() for p in v.split(",") if p.strip()))
        if not parts or any(p not in ("in_app", "email") for p in parts):
            raise ValueError("channels must be a comma-separated subset of: in_app, email")
        return ",".join(parts)

    @model_validator(mode="after")
    def _rules(self):
        scopes = [x for x in (self.camera_id, self.workstation_id, self.seat_id, self.team_id) if x is not None]
        if len(scopes) > 1:
            raise ValueError("A rule may be scoped to at most one of camera, workstation, seat or team")
        if self.event_type == "seat_vacant_long" and self.threshold_seconds is None:
            raise ValueError("threshold_seconds is required for seat_vacant_long")
        if self.event_type == "camera_offline" and (self.workstation_id or self.seat_id or self.team_id):
            raise ValueError("camera_offline rules can only be scoped to a camera (or the whole organization)")
        return self


class AlertRuleCreate(AlertRuleBase):
    pass


class AlertRuleUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    threshold_seconds: int | None = Field(default=None, ge=1, le=604800)
    recipient_roles: str | None = None
    channels: str | None = None
    cooldown_seconds: int | None = Field(default=None, ge=0, le=604800)
    is_active: bool | None = None

    _roles = field_validator("recipient_roles")(AlertRuleBase._roles.__func__)
    _chan = field_validator("channels")(AlertRuleBase._channels.__func__)


class AlertRuleRead(AlertRuleBase):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    created_at: datetime


class TemplateBase(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    event_type: Literal["seat_vacant", "seat_vacant_long", "camera_offline"]
    channel: Literal["in_app", "email"]
    subject: str | None = Field(default=None, max_length=512)
    body: str = Field(min_length=1, max_length=4000)
    is_active: bool = True

    @model_validator(mode="after")
    def _placeholders(self):
        allowed = ALLOWED_PLACEHOLDERS.get(self.event_type, frozenset())
        for text in (self.subject or "", self.body):
            bad = sorted({m for m in _PLACEHOLDER.findall(text) if m not in allowed})
            if bad:
                raise ValueError(f"Unknown placeholder(s) {bad}. Allowed for {self.event_type}: {sorted(allowed)}")
        return self


class TemplateCreate(TemplateBase):
    pass


class TemplateUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    subject: str | None = Field(default=None, max_length=512)
    body: str | None = Field(default=None, min_length=1, max_length=4000)
    is_active: bool | None = None


class TemplateRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    name: str
    event_type: str
    channel: str
    subject: str | None
    body: str
    is_active: bool
    created_at: datetime

    @field_validator("channel", mode="before")
    @classmethod
    def _chan(cls, v):
        return getattr(v, "value", v)


class TemplateCatalog(BaseModel):
    event_type: str
    description: str
    placeholders: list[str]
