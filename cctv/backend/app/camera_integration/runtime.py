"""Supervisor for SaaS (database) cameras. Runs next to, and completely independent of, the original CameraManager
(which keeps serving cameras.yaml). One asyncio task per camera: resolve -> probe -> publish into MediaMTX ->
health-check -> reconnect with backoff. DB failures never affect the original system.

MediaMTX paths are named `t-<uuid hex>` (unguessable, cannot collide with cam1/cam2).
"""
from __future__ import annotations

import asyncio
import logging
import random
import threading
import time
import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from ..core import vault
from ..models.cameras import CameraCredential, CameraProtocol, CameraRegistry, CameraStatus
from ..services.detector import DETECTOR
from ..services.mediamtx import MediaMTX
from .service import ConnParams, resolve_and_probe
from .source import redact

log = logging.getLogger("saas-cams")
BACKOFF_BASE, BACKOFF_MAX, HEALTH_INTERVAL = 2.0, 60.0, 3.0


class MediaMTXEx(MediaMTX):
    """Adds what the SaaS runtime needs without touching the original client."""

    async def set_pull_source(self, name: str, url: str, fingerprint: str | None = None) -> None:
        body: dict = {"source": url, "sourceOnDemand": False, "rtspTransport": "tcp"}
        if fingerprint:
            body["sourceFingerprint"] = fingerprint
        r = await self._c.post(f"/v3/config/paths/replace/{name}", json=body)
        if r.status_code == 404:
            r = await self._c.post(f"/v3/config/paths/add/{name}", json=body)
        r.raise_for_status()

    async def delete_path(self, name: str) -> None:
        try:
            await self._c.delete(f"/v3/config/paths/delete/{name}")
        except Exception:  # noqa: BLE001 - best effort
            pass


def path_name(camera_id: uuid.UUID) -> str:
    return f"t-{camera_id.hex}"


def _now() -> datetime:
    return datetime.now(timezone.utc)


class FrameGrabber:
    """Reads the camera's MediaMTX re-stream and feeds JPEG frames (~4/s) to the EXISTING YOLO detector."""

    def __init__(self, key: str, rtsp_url: str):
        self.key, self.url = key, rtsp_url
        self._stop = threading.Event()
        self._t = threading.Thread(target=self._run, daemon=True, name=f"grab-{key[:8]}")

    def start(self) -> None:
        self._t.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        try:
            import cv2
        except Exception:  # noqa: BLE001
            log.warning("OpenCV not available; AI frame grabbing disabled")
            return
        while not self._stop.is_set():
            cap = cv2.VideoCapture(self.url)
            last = 0.0
            try:
                while not self._stop.is_set():
                    ok, frame = cap.read()
                    if not ok:
                        break
                    if time.monotonic() - last < 0.25:
                        continue
                    last = time.monotonic()
                    ok2, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 80])
                    if ok2:
                        DETECTOR.submit(self.key, buf.tobytes())
            finally:
                cap.release()
            self._stop.wait(2.0)


class SaasCameraRuntime:
    def __init__(self, mtx: MediaMTXEx, session_factory, rtsp_port: int = 8554):
        self.mtx, self.sf, self.rtsp_port = mtx, session_factory, rtsp_port
        self.tasks: dict[uuid.UUID, asyncio.Task] = {}
        self.wake: dict[uuid.UUID, asyncio.Event] = {}
        self.state: dict[uuid.UUID, dict] = {}
        self.grabbers: dict[uuid.UUID, FrameGrabber] = {}
        self._boot: asyncio.Task | None = None
        # Bridge to the ORIGINAL cameras.yaml pipeline (KP2P/RTSP): platform camera id -> legacy id ('cam1'). The original
        # CameraManager keeps owning the connection and video; here we only mirror its state and enable/disable its detection.
        self.manager = None
        self.legacy: dict[uuid.UUID, str] = {}
        self._bridge: asyncio.Task | None = None
        self._persisted: dict[uuid.UUID, tuple[str, float]] = {}

    # ------------------------------------------------------------ lifecycle
    def start(self) -> None:
        self._boot = asyncio.create_task(self._bootstrap(), name="saas-cam-bootstrap")
        self._bridge = asyncio.create_task(self._bridge_loop(), name="saas-cam-bridge")

    # ------------------------------------------------------------ bridge to cameras.yaml cameras
    def apply_bridge(self, camera_id: uuid.UUID, legacy_id: str, detection: bool = False) -> None:
        self.remove_task(camera_id)
        self.legacy[camera_id] = legacy_id
        if detection:
            self.set_detection(camera_id, True)

    def _legacy_info(self, legacy_id: str) -> dict:
        rt = self.manager.cams.get(legacy_id) if self.manager is not None else None
        if rt is None:
            return {"state": "OFFLINE", "message": "Legacy camera is not configured", "bridge": legacy_id}
        return {"state": rt.state.value, "message": rt.message, "since": rt.last_state_change, "bridge": legacy_id}

    async def _bridge_loop(self) -> None:
        """Mirror the legacy camera's state into camera_registry (so alerts/analytics/UI see the real status)."""
        while True:
            try:
                await asyncio.sleep(5)
                for cid, legacy_id in list(self.legacy.items()):
                    info = self._legacy_info(legacy_id)
                    last = self._persisted.get(cid)
                    if last is None or last[0] != info["state"] or time.monotonic() - last[1] > 30:
                        self._persisted[cid] = (info["state"], time.monotonic())
                        await self._record(cid, info["state"], info["message"], info["state"] == "LIVE")
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001 - never let the mirror loop die
                log.warning("bridge sync failed (%s)", type(e).__name__)

    async def _bootstrap(self) -> None:
        for attempt in range(1, 6):
            try:
                async with self.sf() as db:
                    ids = (await db.execute(select(CameraRegistry.id).where(
                        CameraRegistry.is_active.is_(True),
                        CameraRegistry.protocol.in_([CameraProtocol.RTSP, CameraProtocol.ONVIF])))).scalars().all()
                for i in ids:
                    self.apply(i)
                bridges = (await db.execute(select(CameraRegistry.id, CameraRegistry.legacy_camera_id,
                                                   CameraRegistry.ai_detection_enabled).where(
                    CameraRegistry.is_active.is_(True), CameraRegistry.legacy_camera_id.is_not(None)))).all()
                for cid, legacy_id, ai in bridges:
                    self.apply_bridge(cid, legacy_id, bool(ai))
                log.info("SaaS camera runtime started %d camera(s), %d legacy bridge(s)", len(ids), len(bridges))
                return
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001 - DB down must not affect the original CCTV app
                log.warning("SaaS camera bootstrap attempt %d failed (%s)", attempt, type(e).__name__)
                await asyncio.sleep(min(30, 3 * attempt))

    async def stop(self) -> None:
        if self._boot:
            self._boot.cancel()
        if self._bridge:
            self._bridge.cancel()
            await asyncio.gather(self._bridge, return_exceptions=True)
        for t in self.tasks.values():
            t.cancel()
        await asyncio.gather(*self.tasks.values(), *([self._boot] if self._boot else []), return_exceptions=True)
        for g in self.grabbers.values():
            g.stop()
        self.tasks.clear()

    def apply(self, camera_id: uuid.UUID) -> None:
        """(Re)start supervision of one camera, e.g. after create/update/reconnect."""
        if camera_id in self.legacy:      # bridged cameras are supervised by the original manager, never by this runtime
            return
        self.remove_task(camera_id)
        self.wake[camera_id] = asyncio.Event()
        self.state[camera_id] = {"state": "CONNECTING", "message": "Starting", "since": _now().isoformat()}
        self.tasks[camera_id] = asyncio.create_task(self._supervise(camera_id), name=f"saas-cam-{camera_id.hex[:8]}")

    def remove_task(self, camera_id: uuid.UUID) -> None:
        t = self.tasks.pop(camera_id, None)
        if t:
            t.cancel()

    async def remove(self, camera_id: uuid.UUID) -> None:
        if camera_id in self.legacy:      # unlink only: the legacy camera, its video path and its detector stay untouched
            self.legacy.pop(camera_id, None)
            self._persisted.pop(camera_id, None)
            return
        self.remove_task(camera_id)
        self.set_detection(camera_id, False)
        self.state.pop(camera_id, None)
        self.wake.pop(camera_id, None)
        await self.mtx.delete_path(path_name(camera_id))

    def reconnect(self, camera_id: uuid.UUID) -> bool:
        if camera_id in self.legacy:
            return bool(self.manager and self.manager.reconnect(self.legacy[camera_id]))
        if camera_id not in self.tasks:
            return False
        self.wake[camera_id].set()
        return True

    def set_detection(self, camera_id: uuid.UUID, on: bool) -> None:
        if camera_id in self.legacy:      # the original KP2P adapter already feeds frames to the detector under its own id
            DETECTOR.set_enabled(self.legacy[camera_id], on)
            return
        key = str(camera_id)
        DETECTOR.set_enabled(key, on)
        g = self.grabbers.pop(camera_id, None)
        if g:
            g.stop()
        if on:
            g = FrameGrabber(key, f"rtsp://127.0.0.1:{self.rtsp_port}/{path_name(camera_id)}")
            self.grabbers[camera_id] = g
            g.start()

    def info(self, camera_id: uuid.UUID) -> dict:
        if camera_id in self.legacy:
            return self._legacy_info(self.legacy[camera_id])
        return dict(self.state.get(camera_id, {"state": "OFFLINE", "message": "Not supervised"}))

    # ------------------------------------------------------------ supervision
    async def _load(self, camera_id: uuid.UUID) -> tuple[ConnParams, bool] | None:
        async with self.sf() as db:
            cam = (await db.execute(select(CameraRegistry).options(selectinload(CameraRegistry.credential))
                                    .where(CameraRegistry.id == camera_id))).scalar_one_or_none()
            if cam is None or not cam.is_active:
                return None
            cred: CameraCredential | None = cam.credential
            pw = vault.decrypt_secret(cred.password_encrypted) if cred and cred.password_encrypted else None
            p = ConnParams(host=cam.host or cam.last_known_ip or "", protocol=cam.protocol.value, rtsp_port=cam.rtsp_port,
                           rtsp_tls=cam.rtsp_tls, rtsp_path=cam.rtsp_path, stream_url_path=cam.stream_url_path,
                           manufacturer=cam.manufacturer, device_type=cam.device_type, channel=cam.channel,
                           onvif_port=cam.onvif_port, onvif_profile_token=cam.onvif_profile_token,
                           user=cred.username if cred else None, password=pw)
            return p, cam.ai_detection_enabled

    async def _record(self, camera_id: uuid.UUID, state: str, message: str, ok: bool, p: ConnParams | None = None) -> None:
        msg = redact(message, p.password if p else None, p.user if p else None)[:500]
        prev = self.state.get(camera_id, {})
        self.state[camera_id] = {"state": state, "message": msg,
                                 "since": prev["since"] if prev.get("state") == state else _now().isoformat()}
        try:
            async with self.sf() as db:
                cam = await db.get(CameraRegistry, camera_id)
                if cam is None:
                    return
                cam.last_checked_at = _now()
                cam.status = {"LIVE": CameraStatus.ONLINE, "CONNECTING": CameraStatus.CONNECTING,
                              "OFFLINE": CameraStatus.OFFLINE}.get(state, CameraStatus.ERROR)
                if ok:
                    cam.last_seen_at, cam.consecutive_failures, cam.last_error = _now(), 0, None
                else:
                    cam.consecutive_failures += 1
                    cam.last_error = msg
                await db.commit()
        except Exception as e:  # noqa: BLE001
            log.warning("could not persist camera health (%s)", type(e).__name__)

    async def _sleep(self, camera_id: uuid.UUID, seconds: float) -> None:
        ev = self.wake.get(camera_id)
        if ev is None:
            await asyncio.sleep(seconds)
            return
        try:
            await asyncio.wait_for(ev.wait(), seconds)
        except asyncio.TimeoutError:
            pass
        ev.clear()

    async def _supervise(self, camera_id: uuid.UUID) -> None:
        name, attempts = path_name(camera_id), 0
        while True:
            p = None
            try:
                loaded = await self._load(camera_id)
                if loaded is None:
                    await self.mtx.delete_path(name)
                    self.state.pop(camera_id, None)
                    return
                p, ai = loaded
                await self._record(camera_id, "CONNECTING", "Resolving and testing the stream", False, p)
                res = await resolve_and_probe(p)
                if not res.result.ok or res.target is None:
                    await self._record(camera_id, "OFFLINE" if res.result.code in ("UNREACHABLE", "TIMEOUT") else "ERROR",
                                       f"{res.result.code}: {res.result.message}", False, p)
                    raise _Retry
                url = res.target.url(p.user, p.password)
                await self.mtx.set_pull_source(name, url, res.result.tls_fingerprint if res.target.tls else None)
                del url
                for _ in range(20):
                    if await self.mtx.path_ready(name):
                        break
                    await asyncio.sleep(1)
                else:
                    await self.mtx.delete_path(name)
                    await self._record(camera_id, "ERROR", "Connected but no video arrived (check stream path/codec).", False, p)
                    raise _Retry
                await self._record(camera_id, "LIVE", "Streaming", True, p)
                attempts = 0
                if ai:
                    self.set_detection(camera_id, True)
                while await self.mtx.path_ready(name):
                    await self._sleep(camera_id, HEALTH_INTERVAL)
                    if self.wake[camera_id].is_set():
                        break
                    await self._record(camera_id, "LIVE", "Streaming", True, p)
                await self._record(camera_id, "OFFLINE", "Stream lost", False, p)
            except asyncio.CancelledError:
                raise
            except _Retry:
                pass
            except vault.VaultError:
                await self._record(camera_id, "ERROR", "Stored credential cannot be decrypted (encryption key changed).", False, p)
            except Exception as e:  # noqa: BLE001 - keep the supervisor alive
                log.exception("camera %s supervisor error", camera_id.hex[:8])
                await self._record(camera_id, "ERROR", f"Unexpected error: {type(e).__name__}", False, p)
            attempts += 1
            await self._sleep(camera_id, min(BACKOFF_MAX, BACKOFF_BASE * 2 ** min(attempts - 1, 6)) * random.uniform(0.8, 1.2))


class _Retry(Exception):
    pass
