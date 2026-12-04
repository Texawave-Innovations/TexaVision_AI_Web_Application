"""Alert rules at run time (Phase 6D): rule matching, rule-aware fan-out and the periodic evaluator.

- seat_vacant        : immediate, triggered by the occupancy engine (see occupancy.notifier).
- seat_vacant_long   : evaluator finds OPEN vacancy events older than the rule's threshold; one alert per (rule, event).
- camera_offline     : evaluator finds active platform cameras not online for >= the threshold (default 60 s); one alert
                       per (rule, camera, outage). Legacy cameras.yaml cameras (cam1/cam2) are not database cameras.
Cooldown suppresses a repeat alert for the same rule+resource within `cooldown_seconds`. All creation is idempotent
(dedupe keys), so a restart or overlapping pass can never duplicate a notification.
"""
from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..models.auth import User
from ..models.cameras import CameraRegistry, CameraStatus
from ..models.notifications import AlertRule, Notification
from ..models.occupancy import EventType, OccupancyEvent, Seat, Workstation
from .service import deliver

log = logging.getLogger("notifications.alerts")
DEFAULT_OFFLINE_SECONDS = 60


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(dt: datetime | None) -> datetime | None:
    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=timezone.utc)      # SQLite returns naive datetimes


async def seat_scope(db: AsyncSession, seat_id: uuid.UUID) -> dict:
    row = (await db.execute(select(Workstation.id, Workstation.camera_id, Workstation.team_id)
                            .join(Seat, Seat.workstation_id == Workstation.id).where(Seat.id == seat_id))).first()
    return {"seat_id": seat_id, "workstation_id": row[0] if row else None, "camera_id": row[1] if row else None,
            "team_id": row[2] if row else None}


def rule_matches(rule: AlertRule, scope: dict) -> bool:
    for f in ("seat_id", "workstation_id", "camera_id", "team_id"):
        want = getattr(rule, f)
        if want is not None and want != scope.get(f):
            return False
    return True


async def active_rules(db: AsyncSession, org_id, event_type: str) -> list[AlertRule]:
    return list((await db.execute(select(AlertRule).where(
        AlertRule.organization_id == org_id, AlertRule.event_type == event_type,
        AlertRule.is_active.is_(True)).order_by(AlertRule.created_at))).scalars())


async def rule_users(db: AsyncSession, org_id, rule: AlertRule) -> list[uuid.UUID]:
    from ..occupancy.notifier import parse_roles                          # local import: notifier imports this module
    roles = parse_roles(rule.recipient_roles)
    if not roles:
        return []
    return list((await db.execute(select(User.id).where(User.organization_id == org_id, User.is_active.is_(True),
                                                        User.role.in_(roles)))).scalars())


async def recently_alerted(db: AsyncSession, org_id, rule: AlertRule, resource_type: str, resource_id: str, now: datetime) -> bool:
    if not rule.cooldown_seconds:
        return False
    since = now - timedelta(seconds=rule.cooldown_seconds)
    return (await db.execute(select(Notification.id).where(
        Notification.organization_id == org_id, Notification.rule_id == rule.id, Notification.resource_type == resource_type,
        Notification.resource_id == resource_id, Notification.created_at >= since).limit(1))).first() is not None


def channels_of(rule: AlertRule) -> list[str]:
    return [c for c in (rule.channels or "in_app").split(",") if c]


async def evaluate(factory: async_sessionmaker[AsyncSession], now: datetime | None = None) -> dict[str, int]:
    """One evaluator pass. Returns {long_vacancy, camera_offline} = notifications created."""
    now = now or _now()
    out = {"long_vacancy": 0, "camera_offline": 0}
    async with factory() as db:
        rules = list((await db.execute(select(AlertRule).where(
            AlertRule.is_active.is_(True), AlertRule.event_type.in_(("seat_vacant_long", "camera_offline"))))).scalars())
        for rule in rules:
            try:
                if rule.event_type == "seat_vacant_long":
                    out["long_vacancy"] += await _long_vacancy(db, rule, now)
                else:
                    out["camera_offline"] += await _camera_offline(db, rule, now)
                await db.commit()
            except Exception:                                              # one bad rule must not stop the others
                await db.rollback()
                log.exception("alert rule %s failed", rule.id)
    return out


async def _long_vacancy(db: AsyncSession, rule: AlertRule, now: datetime) -> int:
    cutoff = now - timedelta(seconds=rule.threshold_seconds or 0)
    q = (select(OccupancyEvent, Seat.label, Workstation.name, Workstation.id, Workstation.camera_id, Workstation.team_id)
         .join(Seat, Seat.id == OccupancyEvent.seat_id).join(Workstation, Workstation.id == Seat.workstation_id)
         .where(OccupancyEvent.organization_id == rule.organization_id, OccupancyEvent.is_open.is_(True),
                OccupancyEvent.event_type == EventType.SEAT_EMPTY_START, OccupancyEvent.confirmed_at.is_not(None),
                OccupancyEvent.confirmed_at <= cutoff))
    rows = (await db.execute(q)).all()
    users = None
    created = 0
    for ev, label, ws_name, ws_id, cam_id, team_id in rows:
        scope = {"seat_id": ev.seat_id, "workstation_id": ws_id, "camera_id": cam_id, "team_id": team_id}
        if not rule_matches(rule, scope):
            continue
        if await recently_alerted(db, rule.organization_id, rule, "seat", str(ev.seat_id), now):
            continue
        if users is None:
            users = await rule_users(db, rule.organization_id, rule)
        confirmed = _aware(ev.confirmed_at)
        minutes = max(1, int((now - confirmed).total_seconds() // 60))
        created += await deliver(
            db, org_id=rule.organization_id, event_type="seat_vacant_long", user_ids=users,
            dedupe_key=f"rule:{rule.id}:event:{ev.id}", at=now, rule_id=rule.id, channels=channels_of(rule),
            resource_type="seat", resource_id=str(ev.seat_id),
            values={"seat_label": label, "workstation_name": ws_name, "vacant_minutes": str(minutes),
                    "confirmed_at": f"{confirmed:%Y-%m-%d %H:%M:%S}"})
    return created


async def _camera_offline(db: AsyncSession, rule: AlertRule, now: datetime) -> int:
    after = timedelta(seconds=rule.threshold_seconds or DEFAULT_OFFLINE_SECONDS)
    q = select(CameraRegistry).where(CameraRegistry.organization_id == rule.organization_id,
                                     CameraRegistry.is_active.is_(True),
                                     CameraRegistry.status.in_((CameraStatus.OFFLINE, CameraStatus.ERROR)))
    if rule.camera_id is not None:
        q = q.where(CameraRegistry.id == rule.camera_id)
    users = None
    created = 0
    for cam in (await db.execute(q)).scalars():
        since = _aware(cam.last_seen_at) or _aware(cam.updated_at) or now         # best known start of the outage
        if now - since < after:
            continue
        if await recently_alerted(db, rule.organization_id, rule, "camera", str(cam.id), now):
            continue
        if users is None:
            users = await rule_users(db, rule.organization_id, rule)
        created += await deliver(
            db, org_id=rule.organization_id, event_type="camera_offline", user_ids=users,
            dedupe_key=f"rule:{rule.id}:camera:{cam.id}:{since:%Y%m%d%H%M%S}", at=now, rule_id=rule.id,
            channels=channels_of(rule), resource_type="camera", resource_id=str(cam.id),
            values={"camera_name": cam.name, "since": f"{since:%Y-%m-%d %H:%M:%S}",
                    "reason": (cam.last_error or "")[:200]})
    return created


class AlertEvaluator:
    def __init__(self, factory: async_sessionmaker[AsyncSession], interval: float = 30.0):
        self.factory, self.interval = factory, interval
        self._task: asyncio.Task | None = None

    def start(self) -> None:
        self._task = asyncio.create_task(self._run(), name="alert-evaluator")

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    async def _run(self) -> None:
        while True:
            try:
                await evaluate(self.factory)
                from .subscription_notices import sweep
                await sweep(self.factory)
            except asyncio.CancelledError:
                raise
            except Exception:                                              # pragma: no cover
                log.exception("alert evaluation failed")
            await asyncio.sleep(self.interval)
