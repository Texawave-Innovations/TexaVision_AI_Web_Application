"""Seat occupancy: workstations, seats (camera regions), live state, vacancy history, policy.
Every query is tenant-scoped; every mutation is permission-checked and audited."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Query, Request
from fastapi.responses import FileResponse
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from ....core import audit
from ....core.deps import DbSession, OrgId, perm
from ....core.exceptions import ConflictError, NotFoundError, ServiceUnavailableError, ValidationError
from ....core.tenant import get_scoped, scoped
from ....models.auth import User
from ....models.cameras import CameraRegistry
from ....models.occupancy import EventType, OccupancyEvent, OccupancyPolicy, Seat, Workstation
from ....models.organization import Branch, Department, Employee, Team
from ....occupancy.notifier import parse_roles
from ....schemas.common import Page
from ....schemas.occupancy import (EventRead, PolicyBase, Roi, SeatCreate, SeatRead, SeatUpdate, WorkstationCreate,
                                   WorkstationRead, WorkstationUpdate)

router = APIRouter(tags=["occupancy"])


def _engine(request: Request):
    return getattr(request.app.state, "occupancy_engine", None)


def _reload(request: Request) -> None:
    e = _engine(request)
    if e is not None:
        e.request_reload()


async def _refs(db, org_id: uuid.UUID, data: dict) -> None:
    for field, model, label in (("camera_id", CameraRegistry, "Camera"), ("branch_id", Branch, "Branch"),
                                ("department_id", Department, "Department"), ("team_id", Team, "Team")):
        if data.get(field) is not None:
            try:
                await get_scoped(db, model, org_id, data[field])
            except NotFoundError:
                raise ValidationError(f"{label} does not belong to this organization")


def _roi_read(s: Seat) -> Roi | None:
    if s.roi_x1 is None:
        return None
    return Roi(x1=s.roi_x1, y1=s.roi_y1, x2=s.roi_x2, y2=s.roi_y2)


def _seat_read(s: Seat) -> SeatRead:
    return SeatRead(id=s.id, workstation_id=s.workstation_id, label=s.label, assigned_employee_id=s.assigned_employee_id,
                    current_status=s.current_status.value, status_since=s.status_since, is_active=s.is_active, roi=_roi_read(s))


async def _enable_detection(request: Request, db, org_id: uuid.UUID, camera_id: uuid.UUID | None) -> uuid.UUID | None:
    """Seats need AI detection on their camera. Returns the camera id to switch on after commit (or None)."""
    if camera_id is None:
        return None
    cam = await get_scoped(db, CameraRegistry, org_id, camera_id)
    if not cam.ai_detection_enabled:
        cam.ai_detection_enabled = True
    return cam.id


def _start_detection(request: Request, camera_id: uuid.UUID | None) -> None:
    rt = getattr(request.app.state, "saas_runtime", None)
    if rt is not None and camera_id is not None:
        rt.set_detection(camera_id, True)


# ------------------------------------------------------------------ workstations
@router.get("/workstations", response_model=Page[WorkstationRead])
async def list_workstations(db: DbSession, org_id: OrgId, _: User = perm("occupancy.read"),
                            camera_id: uuid.UUID | None = None, limit: int = Query(100, ge=1, le=500),
                            offset: int = Query(0, ge=0)):
    stmt = scoped(Workstation, org_id)
    if camera_id:
        stmt = stmt.where(Workstation.camera_id == camera_id)
    total = (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (await db.execute(stmt.order_by(Workstation.name).limit(limit).offset(offset))).scalars().all()
    counts = dict((await db.execute(select(Seat.workstation_id, func.count()).where(Seat.organization_id == org_id)
                                    .group_by(Seat.workstation_id))).all())
    items = [WorkstationRead.model_validate(r).model_copy(update={"seat_count": counts.get(r.id, 0)}) for r in rows]
    return Page[WorkstationRead](items=items, total=total)


@router.post("/workstations", response_model=WorkstationRead, status_code=201)
async def create_workstation(body: WorkstationCreate, request: Request, db: DbSession, org_id: OrgId,
                             actor: User = perm("occupancy.manage")):
    data = body.model_dump()
    await _refs(db, org_id, data)
    ws = Workstation(organization_id=org_id, **data)
    db.add(ws)
    await db.flush()
    audit.record(db, action="workstation.create", user=actor, org_id=org_id, resource_type="workstation",
                 resource_id=ws.id, request=request)
    await db.commit()
    _reload(request)
    return WorkstationRead.model_validate(ws)


@router.patch("/workstations/{workstation_id}", response_model=WorkstationRead)
async def update_workstation(workstation_id: uuid.UUID, body: WorkstationUpdate, request: Request, db: DbSession,
                             org_id: OrgId, actor: User = perm("occupancy.manage")):
    ws = await get_scoped(db, Workstation, org_id, workstation_id)
    data = body.model_dump(exclude_unset=True)
    await _refs(db, org_id, data)
    for k, v in data.items():
        if k in ("name", "is_active") and v is None:
            continue
        setattr(ws, k, v)
    audit.record(db, action="workstation.update", user=actor, org_id=org_id, resource_type="workstation",
                 resource_id=ws.id, detail=",".join(sorted(data)), request=request)
    cam = await _enable_detection(request, db, org_id, ws.camera_id) if "camera_id" in data else None
    await db.commit()
    _start_detection(request, cam)
    _reload(request)
    return WorkstationRead.model_validate(ws)


@router.delete("/workstations/{workstation_id}", status_code=204)
async def delete_workstation(workstation_id: uuid.UUID, request: Request, db: DbSession, org_id: OrgId,
                             actor: User = perm("occupancy.manage")):
    ws = await get_scoped(db, Workstation, org_id, workstation_id)
    audit.record(db, action="workstation.delete", user=actor, org_id=org_id, resource_type="workstation",
                 resource_id=ws.id, request=request)
    await db.delete(ws)       # seats and their history cascade in the database
    await db.commit()
    _reload(request)


# ------------------------------------------------------------------ seats
async def _employee_check(db, org_id, employee_id):
    if employee_id is not None:
        try:
            await get_scoped(db, Employee, org_id, employee_id)
        except NotFoundError:
            raise ValidationError("Employee does not belong to this organization")


@router.get("/seats", response_model=Page[SeatRead])
async def list_seats(db: DbSession, org_id: OrgId, _: User = perm("occupancy.read"),
                     workstation_id: uuid.UUID | None = None, camera_id: uuid.UUID | None = None,
                     limit: int = Query(200, ge=1, le=1000), offset: int = Query(0, ge=0)):
    stmt = scoped(Seat, org_id)
    if workstation_id:
        stmt = stmt.where(Seat.workstation_id == workstation_id)
    if camera_id:
        stmt = stmt.where(Seat.workstation_id.in_(select(Workstation.id).where(
            Workstation.organization_id == org_id, Workstation.camera_id == camera_id)))
    total = (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (await db.execute(stmt.order_by(Seat.label).limit(limit).offset(offset))).scalars().all()
    return Page[SeatRead](items=[_seat_read(r) for r in rows], total=total)


@router.post("/seats", response_model=SeatRead, status_code=201)
async def create_seat(body: SeatCreate, request: Request, db: DbSession, org_id: OrgId,
                      actor: User = perm("occupancy.manage")):
    ws = await get_scoped(db, Workstation, org_id, body.workstation_id)
    await _employee_check(db, org_id, body.assigned_employee_id)
    roi = body.roi
    seat = Seat(workstation_id=ws.id, organization_id=org_id, label=body.label, is_active=body.is_active,
                assigned_employee_id=body.assigned_employee_id,
                roi_x1=roi.x1 if roi else None, roi_y1=roi.y1 if roi else None,
                roi_x2=roi.x2 if roi else None, roi_y2=roi.y2 if roi else None)
    db.add(seat)
    try:
        await db.flush()
    except IntegrityError as e:
        raise ConflictError("Seat could not be created") from e
    cam = await _enable_detection(request, db, org_id, ws.camera_id) if roi else None
    audit.record(db, action="seat.create", user=actor, org_id=org_id, resource_type="seat", resource_id=seat.id, request=request)
    await db.commit()
    _start_detection(request, cam)
    _reload(request)
    return _seat_read(seat)


@router.patch("/seats/{seat_id}", response_model=SeatRead)
async def update_seat(seat_id: uuid.UUID, body: SeatUpdate, request: Request, db: DbSession, org_id: OrgId,
                      actor: User = perm("occupancy.manage")):
    seat = await get_scoped(db, Seat, org_id, seat_id)
    data = body.model_fields_set
    if "assigned_employee_id" in data:
        await _employee_check(db, org_id, body.assigned_employee_id)
        seat.assigned_employee_id = body.assigned_employee_id
    if body.label is not None:
        seat.label = body.label
    if body.is_active is not None:
        seat.is_active = body.is_active
    cam = None
    if "roi" in data:
        r = body.roi
        seat.roi_x1, seat.roi_y1, seat.roi_x2, seat.roi_y2 = (r.x1, r.y1, r.x2, r.y2) if r else (None,) * 4
        if r:
            ws = await get_scoped(db, Workstation, org_id, seat.workstation_id)
            cam = await _enable_detection(request, db, org_id, ws.camera_id)
    audit.record(db, action="seat.update", user=actor, org_id=org_id, resource_type="seat", resource_id=seat.id,
                 detail=",".join(sorted(data)), request=request)
    await db.commit()
    _start_detection(request, cam)
    _reload(request)
    return _seat_read(seat)


@router.delete("/seats/{seat_id}", status_code=204)
async def delete_seat(seat_id: uuid.UUID, request: Request, db: DbSession, org_id: OrgId,
                      actor: User = perm("occupancy.manage")):
    seat = await get_scoped(db, Seat, org_id, seat_id)
    audit.record(db, action="seat.delete", user=actor, org_id=org_id, resource_type="seat", resource_id=seat.id, request=request)
    await db.delete(seat)
    await db.commit()
    _reload(request)


# ------------------------------------------------------------------ live state, history, snapshot
@router.get("/occupancy/live")
async def live(request: Request, org_id: OrgId, _: User = perm("occupancy.read")):
    e = _engine(request)
    return {"engine_running": bool(e and e.started), "seats": e.live_state(org_id) if e else []}


def _event_read(ev: OccupancyEvent, label: str | None, ws_name: str | None) -> EventRead:
    return EventRead(id=ev.id, seat_id=ev.seat_id, seat_label=label, workstation_name=ws_name, camera_id=ev.camera_id,
                     event_type=ev.event_type.value, started_at=ev.started_at, confirmed_at=ev.confirmed_at,
                     ended_at=ev.ended_at, duration_seconds=ev.duration_seconds, is_open=ev.is_open,
                     end_reason=ev.end_reason, reopen_count=ev.reopen_count, has_snapshot=bool(ev.snapshot_path),
                     notified_at=ev.notified_at)


@router.get("/occupancy/events", response_model=Page[EventRead])
async def list_events(db: DbSession, org_id: OrgId, _: User = perm("occupancy.read"), seat_id: uuid.UUID | None = None,
                      camera_id: uuid.UUID | None = None, is_open: bool | None = None,
                      since: datetime | None = None, until: datetime | None = None,
                      limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)):
    stmt = scoped(OccupancyEvent, org_id)
    for col, val in ((OccupancyEvent.seat_id, seat_id), (OccupancyEvent.camera_id, camera_id),
                     (OccupancyEvent.is_open, is_open)):
        if val is not None:
            stmt = stmt.where(col == val)
    if since:
        stmt = stmt.where(OccupancyEvent.started_at >= since)
    if until:
        stmt = stmt.where(OccupancyEvent.started_at <= until)
    total = (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (await db.execute(stmt.order_by(OccupancyEvent.started_at.desc()).limit(limit).offset(offset))).scalars().all()
    names = {}
    if rows:
        for sid, label, wname in (await db.execute(
                select(Seat.id, Seat.label, Workstation.name).join(Workstation, Seat.workstation_id == Workstation.id)
                .where(Seat.organization_id == org_id, Seat.id.in_({r.seat_id for r in rows})))).all():
            names[sid] = (label, wname)
    return Page[EventRead](items=[_event_read(r, *names.get(r.seat_id, (None, None))) for r in rows], total=total)


@router.get("/occupancy/events/{event_id}", response_model=EventRead)
async def get_event(event_id: uuid.UUID, db: DbSession, org_id: OrgId, _: User = perm("occupancy.read")):
    ev = await get_scoped(db, OccupancyEvent, org_id, event_id)
    row = (await db.execute(select(Seat.label, Workstation.name).join(Workstation, Seat.workstation_id == Workstation.id)
                            .where(Seat.id == ev.seat_id, Seat.organization_id == org_id))).first()
    return _event_read(ev, *(row or (None, None)))


@router.get("/occupancy/events/{event_id}/snapshot")
async def event_snapshot(event_id: uuid.UUID, request: Request, db: DbSession, org_id: OrgId,
                         _: User = perm("occupancy.read")):
    ev = await get_scoped(db, OccupancyEvent, org_id, event_id)
    e = _engine(request)
    if not ev.snapshot_path or e is None:
        raise NotFoundError("No snapshot for this event")
    root = Path(e.snapshot_dir).resolve()
    path = (root / ev.snapshot_path).resolve()
    if root not in path.parents or not path.is_file():      # defense in depth: stay inside the snapshot directory
        raise NotFoundError("No snapshot for this event")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=300"})


# ------------------------------------------------------------------ policy
def _policy_dict(p: OccupancyPolicy | None) -> dict:
    base = PolicyBase().model_dump()
    if p is None:
        return base
    return {k: getattr(p, k) for k in base}


@router.get("/occupancy/policy", response_model=PolicyBase)
async def get_policy(db: DbSession, org_id: OrgId, _: User = perm("occupancy.read")):
    p = (await db.execute(select(OccupancyPolicy).where(OccupancyPolicy.organization_id == org_id))).scalar_one_or_none()
    return PolicyBase(**_policy_dict(p))


@router.put("/occupancy/policy", response_model=PolicyBase)
async def put_policy(body: PolicyBase, request: Request, db: DbSession, org_id: OrgId,
                     actor: User = perm("occupancy.manage")):
    if body.notify_roles and not parse_roles(body.notify_roles):
        raise ValidationError("notify_roles must contain at least one valid tenant role")
    p = (await db.execute(select(OccupancyPolicy).where(OccupancyPolicy.organization_id == org_id))).scalar_one_or_none()
    if p is None:
        p = OccupancyPolicy(organization_id=org_id)
        db.add(p)
    for k, v in body.model_dump().items():
        setattr(p, k, v)
    audit.record(db, action="occupancy.policy", user=actor, org_id=org_id, resource_type="occupancy_policy",
                 resource_id=org_id, request=request)
    await db.commit()
    _reload(request)
    return body
