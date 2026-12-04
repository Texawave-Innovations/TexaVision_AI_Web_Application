"""Notification core: event catalog, safe template rendering, preference resolution and de-duplicated creation.

Design notes
- De-duplication is a DATABASE guarantee: rows are written with INSERT ... ON CONFLICT DO NOTHING against the partial
  unique index uq_notifications_dedupe (organization, user, channel, dedupe_key). A repeated or racing producer inserts
  nothing and never aborts the caller's transaction (no exception, no savepoint).
- Templates use {{placeholder}} tokens substituted in ONE pass from an allow-list of plain strings: no attribute access, no
  formatting, no evaluation, and substituted values are never re-scanned (a seat label containing "{{x}}" stays literal).
- Defaults: in-app ON, e-mail OFF (opt-in). A missing preference row means the defaults.
"""
from __future__ import annotations

import re
import uuid
from collections.abc import Iterable, Mapping
from datetime import datetime

from sqlalchemy import select, text
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.notifications import (ALERT_EVENT_TYPES, Notification, NotificationChannel, NotificationPreference,
                                    NotificationStatus, NotificationTemplate)

EVENT_SEAT_VACANT = "seat_vacant"

# The notification event types a user can set preferences for (same vocabulary as alert rules).
EVENT_TYPES: dict[str, str] = {
    "seat_vacant": "A monitored seat was confirmed vacant",
    "seat_vacant_long": "A seat has stayed vacant longer than an alert rule's threshold",
    "camera_offline": "A camera went offline",
}
assert tuple(EVENT_TYPES) == ALERT_EVENT_TYPES

DEFAULT_IN_APP, DEFAULT_EMAIL = True, False

# Placeholders each event type may use in a template.
ALLOWED_PLACEHOLDERS: dict[str, frozenset[str]] = {
    "seat_vacant": frozenset({"seat_label", "workstation_name", "confirmed_at", "confirm_seconds"}),
    "seat_vacant_long": frozenset({"seat_label", "workstation_name", "confirmed_at", "vacant_minutes"}),
    "camera_offline": frozenset({"camera_name", "since", "reason"}),
}
# Built-in text used when an organization has no active template (identical to the pre-6B wording).
DEFAULT_TEMPLATES: dict[str, tuple[str, str]] = {
    "seat_vacant": ("Seat vacant: {{seat_label}}",
                    "{{seat_label}} ({{workstation_name}}) has been vacant since {{confirmed_at}} UTC "
                    "(confirmed after {{confirm_seconds}} s)."),
    "seat_vacant_long": ("Long vacancy: {{seat_label}}",
                         "{{seat_label}} ({{workstation_name}}) has been vacant for {{vacant_minutes}} minutes "
                         "(since {{confirmed_at}} UTC)."),
    "camera_offline": ("Camera offline: {{camera_name}}",
                       "Camera {{camera_name}} has been offline since {{since}} UTC. {{reason}}"),
}

SUBJECT_MAX, BODY_MAX = 512, 4000
_PLACEHOLDER = re.compile(r"\{\{\s*([a-z_][a-z0-9_]*)\s*\}\}")
_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")          # control characters except \t and \n
_NEWLINES = re.compile(r"[\r\n]+")


def render(template: str, values: Mapping[str, str], allowed: Iterable[str]) -> str:
    """Substitute {{name}} tokens for allowed names only; unknown or disallowed tokens are left as written. Never raises."""
    allowed_set = frozenset(allowed)

    def sub(m: re.Match) -> str:
        key = m.group(1)
        return str(values[key]) if key in allowed_set and key in values else m.group(0)

    return _PLACEHOLDER.sub(sub, template or "")


def _clean(s: str, limit: int, single_line: bool = False) -> str:
    s = _CTRL.sub("", s)
    if single_line:
        s = _NEWLINES.sub(" ", s)
    return s.strip()[:limit]


def render_notification(event_type: str, template: NotificationTemplate | None, values: Mapping[str, str]) -> tuple[str, str]:
    """(subject, body) from the organization's active template, else the built-in default. Output is plain text."""
    allowed = ALLOWED_PLACEHOLDERS.get(event_type, frozenset())
    d_subject, d_body = DEFAULT_TEMPLATES.get(event_type, ("Notification", "{{seat_label}}"))
    subject_tpl = (template.subject if template and template.subject else d_subject)
    body_tpl = template.body if template else d_body
    return (_clean(render(subject_tpl, values, allowed), SUBJECT_MAX, single_line=True),
            _clean(render(body_tpl, values, allowed), BODY_MAX))


async def active_template(db: AsyncSession, org_id: uuid.UUID, event_type: str,
                          channel: NotificationChannel = NotificationChannel.IN_APP) -> NotificationTemplate | None:
    """The organization's ONE active template for this event type and channel (uniqueness is enforced by the database)."""
    return (await db.execute(select(NotificationTemplate).where(
        NotificationTemplate.organization_id == org_id, NotificationTemplate.event_type == event_type,
        NotificationTemplate.channel == channel, NotificationTemplate.is_active.is_(True)))).scalar_one_or_none()


async def preferences_for(db: AsyncSession, org_id: uuid.UUID, user_ids: Iterable[uuid.UUID],
                          event_type: str) -> dict[uuid.UUID, tuple[bool, bool]]:
    """{user_id: (in_app, email)}; users without a stored preference get the defaults (in-app ON, e-mail OFF)."""
    ids = list(user_ids)
    out = {u: (DEFAULT_IN_APP, DEFAULT_EMAIL) for u in ids}
    if ids:
        for uid, in_app, email in (await db.execute(
                select(NotificationPreference.user_id, NotificationPreference.in_app, NotificationPreference.email).where(
                    NotificationPreference.organization_id == org_id, NotificationPreference.user_id.in_(ids),
                    NotificationPreference.event_type == event_type))).all():
            out[uid] = (in_app, email)
    return out


def dialect_insert(db: AsyncSession):
    """The INSERT construct (with ON CONFLICT support) for the session's database dialect."""
    return (postgresql if db.get_bind().dialect.name == "postgresql" else sqlite).insert


async def _create(db: AsyncSession, channel: NotificationChannel, *, org_id, user_ids, dedupe_key, subject, body,
                  resource_type, resource_id, sent_at, template_id, rule_id) -> int:
    pending = channel is NotificationChannel.EMAIL
    created = 0
    for uid in dict.fromkeys(user_ids):                                  # de-duplicate the recipient list itself
        stmt = dialect_insert(db)(Notification).values(
            organization_id=org_id, user_id=uid, template_id=template_id, rule_id=rule_id,
            channel=channel, subject=subject, body=body,
            status=NotificationStatus.PENDING if pending else NotificationStatus.SENT,
            sent_at=None if pending else sent_at, next_attempt_at=sent_at if pending else None,
            resource_type=resource_type, resource_id=resource_id, dedupe_key=dedupe_key,
        ).on_conflict_do_nothing(index_elements=["organization_id", "user_id", "channel", "dedupe_key"],
                                 index_where=text("dedupe_key IS NOT NULL"))
        res = await db.execute(stmt)
        created += 1 if res.rowcount == 1 else 0
    return created


async def create_in_app(db: AsyncSession, *, org_id: uuid.UUID, user_ids: Iterable[uuid.UUID], dedupe_key: str,
                        subject: str, body: str, resource_type: str | None, resource_id: str | None,
                        sent_at: datetime, template_id: uuid.UUID | None = None, rule_id: uuid.UUID | None = None) -> int:
    """Create one in-app notification per user, at most once per (organization, user, channel, dedupe_key).
    Returns how many rows were actually created. Runs inside the caller's transaction; a conflict is skipped silently."""
    return await _create(db, NotificationChannel.IN_APP, org_id=org_id, user_ids=user_ids, dedupe_key=dedupe_key,
                         subject=subject, body=body, resource_type=resource_type, resource_id=resource_id,
                         sent_at=sent_at, template_id=template_id, rule_id=rule_id)


async def create_email(db: AsyncSession, *, org_id: uuid.UUID, user_ids: Iterable[uuid.UUID], dedupe_key: str,
                       subject: str, body: str, resource_type: str | None, resource_id: str | None,
                       due_at: datetime, template_id: uuid.UUID | None = None, rule_id: uuid.UUID | None = None) -> int:
    """Queue one PENDING e-mail per user (outbox); the dispatcher sends it. Same de-duplication as in-app rows."""
    return await _create(db, NotificationChannel.EMAIL, org_id=org_id, user_ids=user_ids, dedupe_key=dedupe_key,
                         subject=subject, body=body, resource_type=resource_type, resource_id=resource_id,
                         sent_at=due_at, template_id=template_id, rule_id=rule_id)


async def deliver(db: AsyncSession, *, org_id: uuid.UUID, event_type: str, user_ids: Iterable[uuid.UUID], dedupe_key: str,
                  values: Mapping[str, str], resource_type: str | None, resource_id: str | None, at: datetime,
                  rule_id: uuid.UUID | None = None, channels: Iterable[str] = ("in_app", "email"),
                  skip_users: Iterable[uuid.UUID] = ()) -> int:
    """Fan one event out to users honouring (a) the rule's channels, (b) each user's preference (in-app default ON,
    e-mail opt-in), (c) the organization's active templates, (d) whether SMTP is configured. Returns rows created."""
    from .mailer import load_config                                     # local: avoid import cycle at module load
    chans, skip = set(channels), set(skip_users)
    users = [u for u in dict.fromkeys(user_ids)]
    prefs = await preferences_for(db, org_id, users, event_type)
    created = 0
    in_users = [u for u in users if "in_app" in chans and prefs[u][0] and u not in skip]
    if in_users:
        tpl = await active_template(db, org_id, event_type, NotificationChannel.IN_APP)
        subject, body = render_notification(event_type, tpl, values)
        created += await create_in_app(db, org_id=org_id, user_ids=in_users, dedupe_key=dedupe_key, subject=subject, body=body,
                                       resource_type=resource_type, resource_id=resource_id, sent_at=at,
                                       template_id=tpl.id if tpl else None, rule_id=rule_id)
    mail_users = [u for u in users if "email" in chans and prefs[u][1]]
    if mail_users and load_config() is not None:
        tpl = await active_template(db, org_id, event_type, NotificationChannel.EMAIL)
        subject, body = render_notification(event_type, tpl, values)
        created += await create_email(db, org_id=org_id, user_ids=mail_users, dedupe_key=dedupe_key, subject=subject,
                                      body=body, resource_type=resource_type, resource_id=resource_id, due_at=at,
                                      template_id=tpl.id if tpl else None, rule_id=rule_id)
    return created
