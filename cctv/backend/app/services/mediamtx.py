"""Thin client for the MediaMTX control API (local only)."""
from __future__ import annotations

import logging

import httpx

log = logging.getLogger("mediamtx")


class MediaMTX:
    def __init__(self, api_url: str):
        self._c = httpx.AsyncClient(base_url=api_url.rstrip("/"), timeout=5)

    async def close(self) -> None:
        await self._c.aclose()

    async def healthy(self) -> bool:
        try:
            return (await self._c.get("/v3/paths/list")).status_code == 200
        except httpx.HTTPError:
            return False

    async def path_info(self, name: str) -> dict | None:
        try:
            r = await self._c.get(f"/v3/paths/get/{name}")
            return r.json() if r.status_code == 200 else None
        except (httpx.HTTPError, ValueError):
            return None

    async def path_ready(self, name: str) -> bool:
        info = await self.path_info(name)
        return bool(info and info.get("ready"))

    async def set_source(self, name: str, source: str) -> None:
        """Point a path at an upstream source (e.g. an RTSP URL). The URL may contain
        credentials, so it is only ever sent to the local MediaMTX API and never logged."""
        body = {"source": source, "sourceOnDemand": False}
        r = await self._c.post(f"/v3/config/paths/replace/{name}", json=body)
        if r.status_code == 404:
            r = await self._c.post(f"/v3/config/paths/add/{name}", json=body)
        r.raise_for_status()

    async def clear_source(self, name: str) -> None:
        try:
            await self._c.post(f"/v3/config/paths/replace/{name}", json={"source": "publisher"})
        except httpx.HTTPError:
            pass
