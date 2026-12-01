"""Per-camera supervisors. Each camera runs in its own task with its own state and backoff,
so one camera failing never affects the other."""
from __future__ import annotations

import asyncio
import logging
import random
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone

from .adapters import AdapterError, CameraAdapter, State, build_adapter
from .camera_discovery import resolve_mac
from .config import CameraConfig, Settings
from .services.mediamtx import MediaMTX

log = logging.getLogger("manager")
BACKOFF_BASE, BACKOFF_MAX = 2.0, 60.0


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class CameraRuntime:
    cfg: CameraConfig
    adapter: CameraAdapter
    state: State = State.CONNECTING
    message: str = "Starting"
    ip: str | None = None
    last_connected: str | None = None
    last_state_change: str = field(default_factory=_now)
    attempts: int = 0
    next_retry_seconds: float | None = None
    wake: asyncio.Event = field(default_factory=asyncio.Event)
    task: asyncio.Task | None = None

    def set(self, state: State, message: str) -> None:
        if state != self.state:
            self.last_state_change = _now()
            log.info("%s -> %s: %s", self.cfg.id, state.value, message)
        self.state, self.message = state, message

    def public(self) -> dict:
        """Safe to send to the browser: no credentials, no internal config."""
        c = self.cfg
        return {
            "id": c.id, "name": c.name, "model": c.model, "device_id": c.device_id, "firmware": c.firmware,
            "mac": c.mac, "protocol": c.protocol, "state": self.state.value, "message": self.message,
            "ip": self.ip, "last_connected": self.last_connected, "last_state_change": self.last_state_change,
            "attempts": self.attempts, "next_retry_seconds": self.next_retry_seconds,
        }


class CameraManager:
    def __init__(self, cameras: list[CameraConfig], settings: Settings, mtx: MediaMTX):
        self.settings, self.mtx = settings, mtx
        self.cams: dict[str, CameraRuntime] = {c.id: CameraRuntime(c, build_adapter(c, mtx)) for c in cameras}

    def start(self) -> None:
        for rt in self.cams.values():
            rt.task = asyncio.create_task(self._supervise(rt), name=f"cam-{rt.cfg.id}")

    async def stop(self) -> None:
        for rt in self.cams.values():
            if rt.task:
                rt.task.cancel()
        await asyncio.gather(*[rt.task for rt in self.cams.values() if rt.task], return_exceptions=True)
        for rt in self.cams.values():
            await rt.adapter.stop()

    def reconnect(self, cam_id: str) -> bool:
        rt = self.cams.get(cam_id)
        if not rt:
            return False
        rt.attempts = 0
        rt.wake.set()
        return True

    async def _sleep(self, rt: CameraRuntime, seconds: float) -> None:
        rt.next_retry_seconds = round(seconds, 1)
        try:
            await asyncio.wait_for(rt.wake.wait(), seconds)
        except asyncio.TimeoutError:
            pass
        rt.wake.clear()
        rt.next_retry_seconds = None

    async def _supervise(self, rt: CameraRuntime) -> None:
        cfg = rt.cfg
        while True:
            try:
                rt.set(State.CONNECTING, "Locating camera on the LAN by MAC address")
                rt.ip = await resolve_mac(cfg.mac, cfg.last_known_ip, self.settings.scan_subnet)
                if rt.ip is None:
                    raise AdapterError(State.OFFLINE, "Camera MAC not found on the LAN (powered off, other network, or Wi-Fi isolation).")
                rt.set(State.CONNECTING, f"Connecting via {cfg.protocol.upper()}")
                await rt.adapter.start(rt.ip)
                rt.set(State.LIVE, "Streaming")
                rt.last_connected, rt.attempts = _now(), 0
                while await rt.adapter.is_alive():
                    await self._sleep(rt, 3)
                    if rt.wake.is_set():
                        break
                raise AdapterError(State.OFFLINE, "Stream lost")
            except asyncio.CancelledError:
                raise
            except AdapterError as e:
                rt.set(e.state, e.message)
            except Exception as e:  # keep the supervisor alive no matter what
                log.exception("%s unexpected failure", cfg.id)
                rt.set(State.ERROR, f"Unexpected error: {type(e).__name__}")
            rt.attempts += 1
            delay = min(BACKOFF_MAX, BACKOFF_BASE * 2 ** min(rt.attempts - 1, 6)) * random.uniform(0.8, 1.2)
            await self._sleep(rt, delay)
