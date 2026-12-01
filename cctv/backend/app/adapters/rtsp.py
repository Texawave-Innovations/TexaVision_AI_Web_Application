"""RTSP adapter: MediaMTX pulls the camera's RTSP stream. Use after enabling RTSP in the camera app."""
from __future__ import annotations

import asyncio
import logging
from urllib.parse import quote

from ..camera_discovery import tcp_probe
from ..config import CameraConfig
from ..services.mediamtx import MediaMTX
from .base import AdapterError, CameraAdapter, State

log = logging.getLogger("adapter.rtsp")


class RtspAdapter(CameraAdapter):
    def __init__(self, cfg: CameraConfig, mtx: MediaMTX):
        self.cfg, self.mtx = cfg, mtx

    async def start(self, ip: str) -> None:
        if not await tcp_probe(ip, self.cfg.rtsp_port):
            raise AdapterError(State.ERROR, f"RTSP port {self.cfg.rtsp_port} is closed on the camera. "
                                            "Enable RTSP/ONVIF in the camera's app, or switch protocol.")
        creds = self.cfg.credentials()
        auth = f"{quote(creds[0], safe='')}:{quote(creds[1], safe='')}@" if creds else ""
        url = f"rtsp://{auth}{ip}:{self.cfg.rtsp_port}{self.cfg.rtsp_path}"
        try:
            await self.mtx.set_source(self.cfg.id, url)
        except Exception as e:  # never include `url` here
            raise AdapterError(State.ERROR, f"Could not configure MediaMTX ({type(e).__name__}). Is MediaMTX running?")
        for _ in range(20):
            if await self.mtx.path_ready(self.cfg.id):
                log.info("%s RTSP stream is ready", self.cfg.id)
                return
            await asyncio.sleep(1)
        await self.mtx.clear_source(self.cfg.id)
        raise AdapterError(State.ERROR, "RTSP connected but no video arrived (check credentials/stream path).")

    async def is_alive(self) -> bool:
        return await self.mtx.path_ready(self.cfg.id)

    async def stop(self) -> None:
        await self.mtx.clear_source(self.cfg.id)
