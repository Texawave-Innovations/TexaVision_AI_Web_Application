"""Analytics data access + aggregation (Phase 6E). Every query is restricted to one organization; the maths is in compute.py."""
from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models.cameras import CameraRegistry
from ..models.occupancy import EventType, OccupancyEvent, OccupancyRecord, Seat, Workstation
from .compute import Bucket, aware, clip, seat_intervals, utilization, vacancy_stats


@dataclass
class SeatInfo:
    id: uuid.UUID
    label: str
    workstation_id: uuid.UUID
    workstation: str
    camera_id: uuid.UUID | None
    team_id: uuid.UUID | None


@dataclass
class Data:
    start: datetime
    end: datetime                     # effective end: min(requested end, now)
    now: datetime
    seats: dict[uuid.UUID, SeatInfo] = field(default_factory=dict)
    intervals: dict[uuid.UUID, list] = field(default_factory=dict)
    events: dict[uuid.UUID, list] = field(default_factory=dict)
    cameras: dict[uuid.UUID, CameraRegistry] = field(default_factory=dict)


async def load(db: AsyncSession, org_id: uuid.UUID, start: datetime, end: datetime, *, now: datetime | None = None,
               workstation_id=None, camera_id=None, team_id=None) -> Data:
    now = now or datetime.now(timezone.utc)
    d = Data(start=start, end=min(end, now), now=now)
    q = (select(Seat.id, Seat.label, Workstation.id, Workstation.name, Workstation.camera_id, Workstation.team_id)
         .join(Workstation, Workstation.id == Seat.workstation_id)
         .where(Seat.organization_id == org_id, Seat.is_active.is_(True)))
    if workstation_id:
        q = q.where(Workstation.id == workstation_id)
    if camera_id:
        q = q.where(Workstation.camera_id == camera_id)
    if team_id:
        q = q.where(Workstation.team_id == team_id)
    for sid, label, wid, wname, cid, tid in (await db.execute(q)).all():
        d.seats[sid] = SeatInfo(sid, label, wid, wname, cid, tid)
    d.cameras = {c.id: c for c in (await db.execute(select(CameraRegistry).where(CameraRegistry.organization_id == org_id))).scalars()}
    if not d.seats or d.end <= start:
        return d
    ids = set(d.seats)
    # State in force at the window start: each seat's latest record before it.
    last = (select(OccupancyRecord.seat_id.label("sid"), func.max(OccupancyRecord.detected_at).label("t"))
            .where(OccupancyRecord.organization_id == org_id, OccupancyRecord.detected_at < start)
            .group_by(OccupancyRecord.seat_id).subquery())
    initial = {sid: st.value for sid, st in (await db.execute(
        select(OccupancyRecord.seat_id, OccupancyRecord.status).join(
            last, (OccupancyRecord.seat_id == last.c.sid) & (OccupancyRecord.detected_at == last.c.t))
        .where(OccupancyRecord.organization_id == org_id))).all() if sid in ids}
    recs: dict[uuid.UUID, list] = defaultdict(list)
    for sid, st, t in (await db.execute(select(OccupancyRecord.seat_id, OccupancyRecord.status, OccupancyRecord.detected_at).where(
            OccupancyRecord.organization_id == org_id, OccupancyRecord.detected_at >= start,
            OccupancyRecord.detected_at < d.end))).all():
        if sid in ids:
            recs[sid].append((t, st.value))
    for sid in ids:
        d.intervals[sid] = seat_intervals(initial.get(sid), recs.get(sid, []), start, d.end)
    for sid, c, e, dur in (await db.execute(select(OccupancyEvent.seat_id, OccupancyEvent.confirmed_at, OccupancyEvent.ended_at,
                                                   OccupancyEvent.duration_seconds).where(
            OccupancyEvent.organization_id == org_id, OccupancyEvent.event_type == EventType.SEAT_EMPTY_START,
            OccupancyEvent.confirmed_at.is_not(None), OccupancyEvent.confirmed_at < d.end))).all():
        if sid in ids:
            d.events.setdefault(sid, []).append((c, e, dur))
    return d


def _tot(d: Data, seat_ids, a: datetime, b: datetime) -> dict[str, float]:
    tot = {"occupied": 0.0, "empty": 0.0, "unknown": 0.0}
    for sid in seat_ids:
        for k, v in clip(d.intervals.get(sid, ()), a, b).items():
            tot[k] += v
    return tot


def _row(d: Data, seat_ids, a: datetime, b: datetime) -> dict:
    ids = list(seat_ids)
    tot = _tot(d, ids, a, b)
    ev = [e for sid in ids for e in d.events.get(sid, ())]
    v = vacancy_stats(ev, a, b, d.now)
    return {"utilization_pct": utilization(tot), "occupied_seconds": round(tot["occupied"]),
            "empty_seconds": round(tot["empty"]), "unknown_seconds": round(tot["unknown"]), **v}


def summary(d: Data) -> dict:
    cams = list(d.cameras.values())
    return {"seats_monitored": len(d.seats), "cameras_total": len(cams),
            "cameras_online": sum(1 for c in cams if c.status.value == "online"),
            **_row(d, d.seats, d.start, d.end)}


def timeseries(d: Data, bks: list[Bucket], tz) -> list[dict]:
    out = []
    for b in bks:
        row = _row(d, d.seats, b.start, min(b.end, d.end)) if b.start < d.end else _row(d, [], b.start, b.start)
        out.append({"bucket": b.label, "start": b.start.astimezone(tz).isoformat(), **row})
    return out


def per_seat(d: Data) -> list[dict]:
    rows = [{"seat": s.label, "workstation": s.workstation, "seat_id": s.id, **_row(d, [s.id], d.start, d.end)}
            for s in d.seats.values()]
    return sorted(rows, key=lambda r: (r["workstation"], r["seat"]))


def per_workstation(d: Data) -> list[dict]:
    groups: dict[uuid.UUID, list[SeatInfo]] = defaultdict(list)
    for s in d.seats.values():
        groups[s.workstation_id].append(s)
    rows = [{"workstation": g[0].workstation, "workstation_id": wid, "seats": len(g),
             **_row(d, [s.id for s in g], d.start, d.end)} for wid, g in groups.items()]
    return sorted(rows, key=lambda r: r["workstation"])


def per_camera(d: Data) -> list[dict]:
    groups: dict[uuid.UUID | None, list[SeatInfo]] = defaultdict(list)
    for s in d.seats.values():
        groups[s.camera_id].append(s)
    rows = []
    for cid, g in groups.items():
        cam = d.cameras.get(cid) if cid else None
        rows.append({"camera": cam.name if cam else "(no camera)", "camera_id": cid,
                     "status": cam.status.value if cam else None, "seats": len(g),
                     **_row(d, [s.id for s in g], d.start, d.end)})
    return sorted(rows, key=lambda r: r["camera"])


def vacancy_events(d: Data) -> list[dict]:
    rows = []
    for sid, evs in d.events.items():
        s = d.seats[sid]
        for c, e, dur in evs:
            ce = aware(e) if e else None
            if (ce or d.now) <= d.start:
                continue
            seconds = dur if dur is not None else round(((ce or d.now) - aware(c)).total_seconds())
            rows.append({"seat": s.label, "workstation": s.workstation, "confirmed_at": aware(c).isoformat(),
                         "ended_at": ce.isoformat() if ce else "", "duration_seconds": seconds, "open": ce is None})
    return sorted(rows, key=lambda r: r["confirmed_at"], reverse=True)
