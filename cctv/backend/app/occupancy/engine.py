"""Occupancy engine: connects the EXISTING YOLO detector to per-seat state machines and writes events to PostgreSQL.

Data flow:  detector thread --listener--> inbox (latest result per camera, coalesced) --> asyncio processor
            --> SeatMachine per seat (independent) --> transitions only --> ordered writer queue --> DB.
Nothing here runs inference; nothing writes per frame. A DB outage never blocks the detector or the original app:
state stays in memory, failed writes are retried, and a reconcile pass repairs seats whose writes were lost.
"""
from __future__ import annotations

import asyncio
import logging
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from ..config import BACKEND_DIR
from ..models.cameras import CameraRegistry
from ..models.occupancy import (EventType, OccupancyEvent, OccupancyPolicy, OccupancyRecord, Seat, SeatStatus,
                                Workstation)
from ..services.detector import DETECTOR
from .matcher import MatchConfig, classify_seat
from .notifier import notify_vacancy
from .statemachine import Action, Policy, SeatMachine, St

log = logging.getLogger("occupancy")
DEFAULT_SNAPSHOT_DIR = BACKEND_DIR / "data" / "snapshots"
_STATUS = {"occupied": SeatStatus.OCCUPIED, "empty": SeatStatus.EMPTY, "unknown": SeatStatus.UNKNOWN}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _aware(dt: datetime) -> datetime:
    """SQLite returns naive datetimes; PostgreSQL timestamptz returns aware ones. Treat naive as UTC."""
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


@dataclass
class SeatCtx:
    seat_id: uuid.UUID
    org_id: uuid.UUID
    camera_id: uuid.UUID
    workstation_id: uuid.UUID
    label: str
    ws_name: str
    roi: tuple[float, float, float, float]
    machine: SeatMachine
    event_id: uuid.UUID | None = None
    dirty: bool = False
    conf_sum: float = 0.0
    conf_n: int = 0


@dataclass
class CamCtx:
    camera_id: uuid.UUID
    org_id: uuid.UUID
    key: str
    policy: Policy
    match: MatchConfig
    notify_roles: str
    seats: dict[uuid.UUID, SeatCtx] = field(default_factory=dict)
    last_jpeg: bytes | None = None
    detect_key: str | None = None        # detector key when it differs from `key` (bridged cameras.yaml cameras: 'cam1')


@dataclass
class Job:
    kind: str                 # status | open | reopen | close
    seat: SeatCtx
    action: Action
    at: datetime              # wall time of the transition
    started: datetime | None = None
    confirmed: datetime | None = None
    ended: datetime | None = None
    jpeg: bytes | None = None
    confirm_seconds: float = 5.0
    roles: str = ""
    attempts: int = 0


class OccupancyEngine:
    def __init__(self, session_factory, runtime=None, detector=DETECTOR, *, mono: Callable[[], float] = time.monotonic,
                 now: Callable[[], datetime] = _utcnow, snapshot_dir: Path | None = None, tick_seconds: float = 1.0,
                 queue_size: int = 2000):
        self.sf, self.runtime, self.detector = session_factory, runtime, detector
        self.mono, self.now = mono, now
        self.snapshot_dir = Path(snapshot_dir) if snapshot_dir else DEFAULT_SNAPSHOT_DIR
        self.tick_seconds = tick_seconds
        self.max_attempts, self.retry_delay = 5, 0.5   # DB write retry policy (tests shorten it)
        self.cams: dict[str, CamCtx] = {}
        self.alias: dict[str, str] = {}      # legacy detector key -> platform camera key
        self._inbox: dict[str, tuple[list, float, bytes]] = {}
        self._wake = asyncio.Event()
        self._reload_req = asyncio.Event()
        self._jobs: asyncio.Queue[Job] = asyncio.Queue(maxsize=queue_size)
        self._tasks: list[asyncio.Task] = []
        self._loop: asyncio.AbstractEventLoop | None = None
        self.stats = {"results": 0, "jobs_ok": 0, "jobs_failed": 0, "jobs_dropped": 0, "duplicates_prevented": 0}
        self.started = False

    # ------------------------------------------------------------------ lifecycle
    async def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        try:
            await self.reload()
        except Exception:  # DB not reachable at boot: start anyway, the ticker keeps retrying the reload
            log.exception("occupancy: initial configuration load failed; will retry")
            self._reload_req.set()
        self.detector.add_listener(self._on_result)
        self._tasks = [asyncio.create_task(self._processor(), name="occ-proc"),
                       asyncio.create_task(self._writer(), name="occ-writer"),
                       asyncio.create_task(self._ticker(), name="occ-tick")]
        self.started = True
        log.info("Occupancy engine started: %d camera(s), %d seat(s)", len(self.cams),
                 sum(len(c.seats) for c in self.cams.values()))

    async def stop(self) -> None:
        self.detector.remove_listener(self._on_result)
        for t in self._tasks:
            t.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks = []
        self.started = False

    def request_reload(self) -> None:
        """Call after seat/workstation/policy changes (API). Safe from any coroutine on the loop."""
        self._reload_req.set()

    # ------------------------------------------------------------------ time helpers
    def _wall(self, t: float) -> datetime:
        return self.now() - timedelta(seconds=self.mono() - t)

    def _mono_of(self, wall: datetime) -> float:
        return self.mono() - (self.now() - wall).total_seconds()

    # ------------------------------------------------------------------ detector hand-off (detector thread -> loop)
    def _on_result(self, cam_id: str, boxes: list, ts: float, jpeg: bytes) -> None:
        cam_id = self.alias.get(cam_id, cam_id)      # legacy detector key ('cam1') -> platform camera key
        if cam_id not in self.cams or self._loop is None:
            return
        try:
            self._loop.call_soon_threadsafe(self._enqueue, cam_id, boxes, ts, jpeg)
        except RuntimeError:  # loop closed during shutdown
            pass

    def _enqueue(self, cam_id: str, boxes: list, ts: float, jpeg: bytes) -> None:
        self._inbox[cam_id] = (boxes, ts, jpeg)   # coalesce: only the newest result per camera matters
        self._wake.set()

    async def _processor(self) -> None:
        while True:
            await self._wake.wait()
            self._wake.clear()
            batch, self._inbox = self._inbox, {}
            for key, (boxes, ts, jpeg) in batch.items():
                try:
                    self.process(key, boxes, ts, jpeg)
                except Exception:
                    log.exception("occupancy processing failed for camera key %s", key[:8])

    # ------------------------------------------------------------------ core (synchronous, deterministic; unit-testable)
    def process(self, key: str, boxes: list, ts: float, jpeg: bytes | None = None) -> None:
        cam = self.cams.get(key)
        if cam is None:
            return
        self.stats["results"] += 1
        cam.last_jpeg = jpeg or cam.last_jpeg
        for seat in cam.seats.values():   # seats are processed independently; one failing seat cannot affect others
            try:
                obs, conf = classify_seat(boxes, seat.roi, cam.match)
                self._emit(cam, seat, seat.machine.observe(ts, obs, conf), ts)
            except Exception:
                log.exception("seat %s processing failed", str(seat.seat_id)[:8])

    def camera_reason(self, cam: CamCtx) -> str:
        """ok | detector_down | detection_off | camera_offline. Anything but 'ok' means frames are NOT being analysed."""
        if not str(getattr(self.detector, "status", "")).startswith("running"):
            return "detector_down"
        if not self.detector.is_enabled(cam.detect_key or cam.key):
            return "detection_off"
        if self.runtime is not None and self.runtime.info(cam.camera_id).get("state") != "LIVE":
            return "camera_offline"
        return "ok"

    def camera_ok(self, cam: CamCtx) -> bool:
        """False whenever we cannot trust that fresh frames are being analysed. Never means 'empty'."""
        return self.camera_reason(cam) == "ok"

    def tick(self, now: float | None = None) -> None:
        t = self.mono() if now is None else now
        for cam in self.cams.values():
            ok = self.camera_ok(cam)
            for seat in cam.seats.values():
                try:
                    acts = seat.machine.tick(t) if ok else seat.machine.camera_lost(t)
                    self._emit(cam, seat, acts, t)
                except Exception:
                    log.exception("seat %s tick failed", str(seat.seat_id)[:8])

    def live_state(self, org_id: uuid.UUID) -> list[dict]:
        out, now = [], self.mono()
        for cam in self.cams.values():
            if cam.org_id != org_id:
                continue
            reason = self.camera_reason(cam)
            for s in cam.seats.values():
                m = s.machine
                out.append({"seat_id": s.seat_id, "camera_id": cam.camera_id, "label": s.label, "workstation": s.ws_name,
                            "status": m.status, "state": m.state.value, "open_event_id": s.event_id,
                            "vacant_for_seconds": (round(now - m.confirmed_t, 1)
                                                   if m.has_open_event and m.confirmed_t is not None else None),
                            "camera_ok": reason == "ok", "camera_reason": reason,
                            # verification timer + staleness, so the UI never has to guess (additive fields)
                            "pending_for_seconds": round(now - m.t0, 1) if m.state is St.PENDING and m.t0 is not None else None,
                            "confirm_seconds": cam.policy.confirm_seconds,
                            "stale_seconds": cam.policy.stale_seconds,
                            "blind": m.blind,
                            "seconds_since_valid_observation": (round(now - m.last_valid_t, 1)
                                                                if m.last_valid_t is not None else None)})
        return out

    # ------------------------------------------------------------------ action -> write job
    def _emit(self, cam: CamCtx, seat: SeatCtx, actions: list[Action], t: float) -> None:
        for a in actions:
            job = Job(kind=a.kind, seat=seat, action=a, at=self._wall(a.t),
                      started=self._wall(a.started_t) if a.started_t is not None else None,
                      confirmed=self._wall(a.confirmed_t) if a.confirmed_t is not None else None,
                      ended=self._wall(a.ended_t) if a.ended_t is not None else None,
                      jpeg=cam.last_jpeg if a.kind in ("open",) else None,
                      confirm_seconds=cam.policy.confirm_seconds, roles=cam.notify_roles)
            self._put(job)

    def _put(self, job: Job) -> None:
        try:
            self._jobs.put_nowait(job)
        except asyncio.QueueFull:
            self.stats["jobs_dropped"] += 1
            job.seat.dirty = True      # reconcile will repair
            log.error("occupancy write queue full; seat %s marked for reconcile", str(job.seat.seat_id)[:8])

    # ------------------------------------------------------------------ writer (single task => per-seat ordering)
    async def _writer(self) -> None:
        while True:
            job = await self._jobs.get()
            await self._run_job(job)

    async def _run_job(self, job: Job) -> bool:
        delay = self.retry_delay
        for attempt in range(1, self.max_attempts + 1):
            try:
                async with self.sf() as s:
                    await self._write(s, job)
                    await s.commit()
                self.stats["jobs_ok"] += 1
                return True
            except Exception as e:  # noqa: BLE001 - DB down etc.: keep in-memory state, retry, then reconcile
                log.warning("occupancy write %s failed (attempt %d): %s", job.kind, attempt, type(e).__name__)
                await asyncio.sleep(delay)
                delay = min(delay * 2, 8)
        self.stats["jobs_failed"] += 1
        job.seat.dirty = True
        log.error("occupancy write %s abandoned; seat %s will be reconciled", job.kind, str(job.seat.seat_id)[:8])
        return False

    async def _write(self, s, job: Job) -> None:
        seat = await s.get(Seat, job.seat.seat_id)
        if seat is None or seat.organization_id != job.seat.org_id:   # deleted meanwhile / tenant guard
            return
        ctx = job.seat
        if job.kind == "status":
            st = _STATUS[job.action.status]
            if seat.current_status != st:
                seat.current_status = st
                seat.status_since = job.at
            seat.last_observed_at = job.at
            s.add(OccupancyRecord(seat_id=seat.id, organization_id=ctx.org_id, camera_id=ctx.camera_id, status=st,
                                  confidence=job.action.conf, detected_at=job.at))
        elif job.kind == "open":
            await self._write_open(s, job, seat)
        elif job.kind == "reopen":
            ev = (await s.execute(select(OccupancyEvent).where(
                OccupancyEvent.seat_id == seat.id, OccupancyEvent.event_type == EventType.SEAT_EMPTY_START,
                OccupancyEvent.is_open.is_(False)).order_by(OccupancyEvent.ended_at.desc()).limit(1))).scalar_one_or_none()
            if ev is None:
                await self._write_open(s, job, seat)
            else:
                ev.is_open, ev.ended_at, ev.duration_seconds, ev.end_reason = True, None, None, None
                ev.reopen_count += 1
                ctx.event_id = ev.id
        elif job.kind == "close":
            ev = None
            if ctx.event_id is not None:
                ev = await s.get(OccupancyEvent, ctx.event_id)
            if ev is None or not ev.is_open:
                ev = (await s.execute(select(OccupancyEvent).where(
                    OccupancyEvent.seat_id == seat.id, OccupancyEvent.is_open.is_(True),
                    OccupancyEvent.event_type == EventType.SEAT_EMPTY_START))).scalar_one_or_none()
            if ev is not None:
                ended = job.ended or job.at
                ev.is_open, ev.ended_at, ev.end_reason = False, ended, job.action.reason or "returned"
                base = _aware(ev.confirmed_at or ev.started_at)
                ev.duration_seconds = max(0, int(round((_aware(ended) - base).total_seconds())))
                if ctx.conf_n:
                    ev.confidence_avg = round(ctx.conf_sum / ctx.conf_n, 3)
            ctx.event_id = None
            ctx.conf_sum, ctx.conf_n = 0.0, 0

    async def _write_open(self, s, job: Job, seat: Seat) -> None:
        ctx = job.seat
        ev = OccupancyEvent(seat_id=seat.id, organization_id=ctx.org_id, camera_id=ctx.camera_id,
                            event_type=EventType.SEAT_EMPTY_START, started_at=job.started or job.at,
                            confirmed_at=job.confirmed or job.at, is_open=True, confidence_avg=job.action.conf)
        try:
            async with s.begin_nested():
                s.add(ev)
                await s.flush()
        except IntegrityError:
            # The database already has the open event for this seat: adopt it, never duplicate, never re-notify.
            existing = (await s.execute(select(OccupancyEvent).where(
                OccupancyEvent.seat_id == seat.id, OccupancyEvent.is_open.is_(True),
                OccupancyEvent.event_type == EventType.SEAT_EMPTY_START))).scalar_one_or_none()
            ctx.event_id = existing.id if existing else None
            self.stats["duplicates_prevented"] += 1
            return
        ctx.event_id = ev.id
        ctx.conf_sum, ctx.conf_n = (job.action.conf or 0.0), (1 if job.action.conf else 0)
        if job.jpeg:
            ev.snapshot_path = await self._save_snapshot(ctx, ev.id, job.jpeg)
        n = await notify_vacancy(s, org_id=ctx.org_id, event_id=ev.id, seat_label=ctx.label, workstation_name=ctx.ws_name,
                                 confirmed_at=ev.confirmed_at, confirm_seconds=job.confirm_seconds, roles_csv=job.roles, seat_id=ev.seat_id)
        if n:
            ev.notified_at = self.now()

    async def _save_snapshot(self, ctx: SeatCtx, event_id: uuid.UUID, jpeg: bytes) -> str | None:
        """Frame at confirmation with the seat ROI outlined. Path is built only from UUIDs (no user input)."""
        rel = f"{ctx.org_id}/{event_id}.jpg"

        def work() -> None:
            data = jpeg
            try:
                import cv2
                import numpy as np
                img = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
                if img is not None:
                    h, w = img.shape[:2]
                    x1, y1, x2, y2 = ctx.roi
                    cv2.rectangle(img, (int(x1 * w), int(y1 * h)), (int(x2 * w), int(y2 * h)), (0, 0, 255), 3)
                    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 85])
                    if ok:
                        data = buf.tobytes()
            except Exception:  # noqa: BLE001 - annotation is best-effort; the raw frame is still evidence
                pass
            path = self.snapshot_dir / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)

        try:
            await asyncio.to_thread(work)
            return rel
        except Exception:  # noqa: BLE001
            log.warning("snapshot not saved for event %s", str(event_id)[:8])
            return None

    # ------------------------------------------------------------------ configuration (DB -> memory)
    async def reload(self) -> None:
        async with self.sf() as s:
            rows = (await s.execute(
                select(Seat, Workstation, CameraRegistry)
                .join(Workstation, Seat.workstation_id == Workstation.id)
                .join(CameraRegistry, Workstation.camera_id == CameraRegistry.id)
                .where(Seat.is_active.is_(True), Workstation.is_active.is_(True), CameraRegistry.is_active.is_(True),
                       Seat.roi_x1.is_not(None),
                       Workstation.organization_id == Seat.organization_id,          # tenant integrity
                       CameraRegistry.organization_id == Seat.organization_id))).all()
            org_ids = {r[0].organization_id for r in rows}
            pols = {p.organization_id: p for p in (await s.execute(
                select(OccupancyPolicy).where(OccupancyPolicy.organization_id.in_(org_ids)))).scalars()} if org_ids else {}
            seat_ids = {r[0].id for r in rows}
            open_evs = (await s.execute(select(OccupancyEvent).where(
                OccupancyEvent.is_open.is_(True), OccupancyEvent.event_type == EventType.SEAT_EMPTY_START))).scalars().all()
        open_by_seat = {e.seat_id: e for e in open_evs}

        old = {sid: sc for c in self.cams.values() for sid, sc in c.seats.items()}
        cams: dict[str, CamCtx] = {}
        alias: dict[str, str] = {}
        for seat, ws, cam in rows:
            p = pols.get(seat.organization_id)
            policy = Policy(**({k: getattr(p, k) for k in ("confirm_seconds", "min_observations", "pending_grace_seconds",
                                                           "return_debounce_seconds", "merge_window_seconds",
                                                           "stale_seconds", "lost_close_seconds")} if p else {}))
            match = MatchConfig(**({"min_conf_empty": p.min_conf_empty, "min_conf_occupied": p.min_conf_occupied} if p else {}))
            key = str(cam.id)
            cc = cams.setdefault(key, CamCtx(camera_id=cam.id, org_id=cam.organization_id, key=key, policy=policy, match=match,
                                             notify_roles=p.notify_roles if p else "company_admin,manager",
                                             detect_key=cam.legacy_camera_id))
            if cam.legacy_camera_id:
                alias[cam.legacy_camera_id] = key
            roi = (seat.roi_x1, seat.roi_y1, seat.roi_x2, seat.roi_y2)
            prev = old.get(seat.id)
            if prev is not None:
                prev.roi, prev.label, prev.ws_name, prev.camera_id = roi, seat.label, ws.name, cam.id
                prev.machine.policy = policy
                cc.seats[seat.id] = prev
                continue
            m = SeatMachine(policy=policy)
            ev = open_by_seat.get(seat.id)
            sc = SeatCtx(seat_id=seat.id, org_id=seat.organization_id, camera_id=cam.id, workstation_id=ws.id,
                         label=seat.label, ws_name=ws.name, roi=roi, machine=m)
            if ev is not None:   # restart recovery: resume the open vacancy instead of opening a duplicate
                m.resume_open(self.mono(), self._mono_of(_aware(ev.started_at)), self._mono_of(_aware(ev.confirmed_at or ev.started_at)))
                sc.event_id = ev.id
            cc.seats[seat.id] = sc
        # seats that disappeared (deactivated / ROI removed / camera unlinked): close their open vacancy
        for sid, sc in old.items():
            if sid not in seat_ids and sc.event_id is not None:
                a = Action("close", self.mono(), started_t=sc.machine.started_t, confirmed_t=sc.machine.confirmed_t,
                           ended_t=self.mono(), reason="seat_removed")
                self._put(Job(kind="close", seat=sc, action=a, at=self.now(), ended=self.now()))
        for sid, ev in open_by_seat.items():   # open events of seats this engine no longer monitors (e.g. after restart)
            if sid not in seat_ids and sid not in old:
                async with self.sf() as s:
                    e = await s.get(OccupancyEvent, ev.id)
                    if e is not None and e.is_open:
                        e.is_open, e.ended_at, e.end_reason = False, self.now(), "seat_removed"
                        e.duration_seconds = max(0, int((_aware(e.ended_at) - _aware(e.confirmed_at or e.started_at)).total_seconds()))
                        await s.commit()
        for k, cc in cams.items():   # keep the most recent frame across reloads (snapshot source)
            if k in self.cams:
                cc.last_jpeg = self.cams[k].last_jpeg
        self.cams = cams
        self.alias = alias

    # ------------------------------------------------------------------ housekeeping loop
    async def reconcile(self) -> None:
        """Repair seats whose DB write was lost (DB outage / queue overflow): re-apply what the machine knows."""
        for cam in self.cams.values():
            for seat in cam.seats.values():
                if not seat.dirty:
                    continue
                seat.dirty = False
                m = seat.machine
                if m.has_open_event and seat.event_id is None and m.started_t is not None:
                    a = Action("open", self.mono(), started_t=m.started_t, confirmed_t=m.confirmed_t)
                    self._put(Job(kind="open", seat=seat, action=a, at=self._wall(m.confirmed_t or self.mono()),
                                  started=self._wall(m.started_t), confirmed=self._wall(m.confirmed_t or m.started_t),
                                  jpeg=cam.last_jpeg, confirm_seconds=cam.policy.confirm_seconds, roles=cam.notify_roles))
                elif not m.has_open_event and seat.event_id is not None:
                    a = Action("close", self.mono(), ended_t=self.mono(), reason="observation_lost")
                    self._put(Job(kind="close", seat=seat, action=a, at=self.now(), ended=self.now()))

    async def _ticker(self) -> None:
        n = 0
        while True:
            try:
                await asyncio.wait_for(self._reload_req.wait(), timeout=self.tick_seconds)
                self._reload_req.clear()
                await self.reload()
            except asyncio.TimeoutError:
                pass
            except Exception:
                log.exception("occupancy reload failed")
            try:
                self.tick()
                n += 1
                if n % 30 == 0:
                    await self.reconcile()
                if n % 60 == 0:
                    await self.reload()   # safety net: pick up changes made without an explicit request
            except Exception:
                log.exception("occupancy tick failed")
