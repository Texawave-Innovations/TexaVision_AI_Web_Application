"""Notification API schemas (Phase 6B). Only user-facing fields are exposed: never the recipient list, delivery errors,
retry counters, dedupe keys, template/rule ids or any SMTP setting."""
from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from ..notifications.service import EVENT_TYPES


class NotificationRead(BaseModel):
    id: uuid.UUID
    subject: str | None
    body: str
    created_at: datetime
    read_at: datetime | None
    is_read: bool
    resource_type: str | None = None      # e.g. "occupancy_event": lets the UI link to the underlying record
    resource_id: str | None = None


class UnreadCount(BaseModel):
    unread: int


class ReadAllResult(BaseModel):
    updated: int


class PreferenceItem(BaseModel):
    event_type: str
    in_app: bool
    email: bool

    @field_validator("event_type")
    @classmethod
    def _known(cls, v: str) -> str:
        if v not in EVENT_TYPES:
            raise ValueError(f"Unknown event type. Allowed: {', '.join(EVENT_TYPES)}")
        return v


class PreferenceRead(PreferenceItem):
    description: str
    is_default: bool                      # True when the user has not stored a choice for this event type


class PreferencesUpdate(BaseModel):
    items: list[PreferenceItem] = Field(min_length=1, max_length=len(EVENT_TYPES))

    @field_validator("items")
    @classmethod
    def _unique(cls, v: list[PreferenceItem]) -> list[PreferenceItem]:
        if len({i.event_type for i in v}) != len(v):
            raise ValueError("Each event type may appear only once")
        return v
