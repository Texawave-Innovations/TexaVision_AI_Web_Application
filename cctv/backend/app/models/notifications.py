"""Notification template, notification instance, per-user preference and alert-rule models."""
from __future__ import annotations

import enum
import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (Boolean, CheckConstraint, DateTime, Enum, ForeignKey, Index, Integer, String, Text,
                        UniqueConstraint, text)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..core.database import Base
from .base import TimestampMixin, UUIDMixin

if TYPE_CHECKING:
    from .auth import User


class NotificationChannel(str, enum.Enum):
    IN_APP = "in_app"
    EMAIL = "email"


class NotificationStatus(str, enum.Enum):
    PENDING = "pending"
    SENT = "sent"
    FAILED = "failed"
    READ = "read"


class NotificationTemplate(UUIDMixin, TimestampMixin, Base):
    """Reusable notification templates per organization."""
    __tablename__ = "notification_templates"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    event_type: Mapped[str] = mapped_column(String(100), nullable=False)
    channel: Mapped[NotificationChannel] = mapped_column(Enum(NotificationChannel), nullable=False)
    subject: Mapped[str | None] = mapped_column(String(512), nullable=True)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    __table_args__ = (
        # Phase 6: at most ONE active template per (organization, event type, channel); inactive ones are kept freely.
        Index("uq_notification_templates_active", "organization_id", "event_type", "channel", unique=True,
              postgresql_where=text("is_active"), sqlite_where=text("is_active")),
    )


class Notification(UUIDMixin, TimestampMixin, Base):
    """Individual notification instance sent to a user."""
    __tablename__ = "notifications"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    template_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("notification_templates.id", ondelete="SET NULL"), nullable=True
    )

    channel: Mapped[NotificationChannel] = mapped_column(Enum(NotificationChannel), nullable=False)
    subject: Mapped[str | None] = mapped_column(String(512), nullable=True)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[NotificationStatus] = mapped_column(
        Enum(NotificationStatus), default=NotificationStatus.PENDING, nullable=False, index=True
    )
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Linked resource (optional)
    resource_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    resource_id: Mapped[str | None] = mapped_column(String(255), nullable=True)

    # Phase 6. dedupe_key makes "exactly one notification per recipient/channel/trigger" a DATABASE guarantee (NULL = no
    # de-duplication, e.g. legacy rows). attempts/next_attempt_at drive e-mail delivery retries; rule_id records which
    # alert rule (if any) produced the notification.
    dedupe_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    rule_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("alert_rules.id", ondelete="SET NULL", name="fk_notifications_rule_id"), nullable=True
    )

    __table_args__ = (
        Index("uq_notifications_dedupe", "organization_id", "user_id", "channel", "dedupe_key", unique=True,
              postgresql_where=text("dedupe_key IS NOT NULL"), sqlite_where=text("dedupe_key IS NOT NULL")),
        Index("ix_notifications_user_created", "user_id", "created_at"),
        Index("ix_notifications_pending_due", "next_attempt_at",
              postgresql_where=text("status = 'PENDING'"), sqlite_where=text("status = 'PENDING'")),
        CheckConstraint("attempts >= 0", name="ck_notifications_attempts_nonneg"),
    )

    user: Mapped["User"] = relationship("User")


class NotificationPreference(UUIDMixin, TimestampMixin, Base):
    """A user's per-event-type delivery choice. Missing row = defaults (in-app ON, e-mail OFF: e-mail is opt-in)."""
    __tablename__ = "notification_preferences"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    event_type: Mapped[str] = mapped_column(String(100), nullable=False)
    in_app: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"), nullable=False)
    email: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"), nullable=False)

    __table_args__ = (
        UniqueConstraint("organization_id", "user_id", "event_type", name="uq_notification_preferences_user_event"),
    )


# Alert rule trigger types. Kept as a CHECK-constrained string (not a PostgreSQL enum) so adding one is a simple migration.
ALERT_EVENT_TYPES = ("seat_vacant", "seat_vacant_long", "camera_offline")


class AlertRule(UUIDMixin, TimestampMixin, Base):
    """Organization-scoped, configurable alert. With no rule at all, the Phase 5 behaviour
    (OccupancyPolicy.notify_roles, immediate in-app vacancy notification) applies unchanged.

    Scope: at most one of camera/workstation/seat/team; none = the whole organization. Scope foreign keys CASCADE (not
    SET NULL) on purpose: if the scoped camera/seat is deleted the rule must disappear, never silently widen to the
    whole organization."""
    __tablename__ = "alert_rules"

    organization_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    event_type: Mapped[str] = mapped_column(String(50), nullable=False)

    camera_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("camera_registry.id", ondelete="CASCADE"), nullable=True)
    workstation_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("workstations.id", ondelete="CASCADE"), nullable=True)
    seat_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("seats.id", ondelete="CASCADE"), nullable=True)
    team_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("teams.id", ondelete="CASCADE"), nullable=True)

    threshold_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)  # e.g. vacant for >= N s
    recipient_roles: Mapped[str] = mapped_column(
        String(255), default="company_admin,manager", server_default="company_admin,manager", nullable=False
    )
    channels: Mapped[str] = mapped_column(String(64), default="in_app", server_default="in_app", nullable=False)  # CSV: in_app,email
    cooldown_seconds: Mapped[int] = mapped_column(Integer, default=900, server_default="900", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("true"), nullable=False)

    __table_args__ = (
        UniqueConstraint("organization_id", "name", name="uq_alert_rules_org_name"),
        Index("ix_alert_rules_org_active_type", "organization_id", "is_active", "event_type"),
        CheckConstraint("event_type IN ('seat_vacant', 'seat_vacant_long', 'camera_offline')", name="ck_alert_rules_event_type"),
        CheckConstraint(
            "(CASE WHEN camera_id IS NULL THEN 0 ELSE 1 END + CASE WHEN workstation_id IS NULL THEN 0 ELSE 1 END + "
            "CASE WHEN seat_id IS NULL THEN 0 ELSE 1 END + CASE WHEN team_id IS NULL THEN 0 ELSE 1 END) <= 1",
            name="ck_alert_rules_single_scope"),
        CheckConstraint("threshold_seconds IS NULL OR (threshold_seconds >= 1 AND threshold_seconds <= 604800)",
                        name="ck_alert_rules_threshold_range"),
        CheckConstraint("event_type <> 'seat_vacant_long' OR threshold_seconds IS NOT NULL",
                        name="ck_alert_rules_long_needs_threshold"),
        CheckConstraint("cooldown_seconds >= 0 AND cooldown_seconds <= 604800", name="ck_alert_rules_cooldown_range"),
    )
