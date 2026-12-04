"""Original (cameras.yaml) camera API used by the Local dashboard.

Every /api/cameras* route now requires a signed-in user (Bearer access token):
  * Super Admin: all cameras.
  * Everyone else: only a cameras.yaml camera that a Super Admin has linked to THEIR organization, with `cameras.read`
    (`cameras.manage` for detection toggle / reconnect). Anything else answers 404 - the existence of other tenants' cameras
    is not revealed.
Video itself is protected separately at MediaMTX (see core/media.py and /api/v1/media/auth): the stream endpoint returns a
short-lived playback token. /api/health stays public (liveness only: counts and per-camera state, no addresses)."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from sqlalchemy import select

from ..core import media
from ..core.deps import CurrentUser, DbSession
from ..core.permissions import effective_permissions
from ..models.auth import Role
from ..models.cameras import CameraRegistry
from ..services.detector import DETECTOR

router = APIRouter(prefix="/api")


def _mgr(request: Request):
    return request.app.state.manager


async def _linked(db, user, cam_id: str | None = None) -> set[str]:
    """Legacy camera ids this (non-Super-Admin) user's organization owns."""
    if user.organization_id is None:
        return set()
    q = select(CameraRegistry.legacy_camera_id).where(CameraRegistry.organization_id == user.organization_id,
                                                      CameraRegistry.legacy_camera_id.is_not(None),
                                                      CameraRegistry.is_active.is_(True))
    if cam_id:
        q = q.where(CameraRegistry.legacy_camera_id == cam_id)
    return set((await db.execute(q)).scalars())


async def _authorize(db, user, cam_id: str, manage: bool = False) -> None:
    """404 unless this user may use this legacy camera."""
    if user.role == Role.SUPER_ADMIN:
        return
    need = "cameras.manage" if manage else "cameras.read"
    if need not in await effective_permissions(db, user.role, user.organization_id) or cam_id not in await _linked(db, user, cam_id):
        raise HTTPException(404, "Unknown camera")


@router.get("/health")
async def health(request: Request):
    m = _mgr(request)
    mtx_ok = await m.mtx.healthy()
    states = {cid: rt.state.value for cid, rt in m.cams.items()}
    return {"status": "ok" if mtx_ok else "degraded", "mediamtx": "up" if mtx_ok else "down",
            "cameras": states, "live": sum(s == "LIVE" for s in states.values()), "total": len(states)}


@router.get("/cameras")
async def cameras(request: Request, user: CurrentUser, db: DbSession):
    m = _mgr(request)
    if user.role == Role.SUPER_ADMIN:
        return [rt.public() for rt in m.cams.values()]
    if "cameras.read" not in await effective_permissions(db, user.role, user.organization_id):
        return []
    mine = await _linked(db, user)
    return [rt.public() for cid, rt in m.cams.items() if cid in mine]


@router.get("/cameras/{cam_id}")
async def camera(cam_id: str, request: Request, user: CurrentUser, db: DbSession):
    await _authorize(db, user, cam_id)
    rt = _mgr(request).cams.get(cam_id)
    if not rt:
        raise HTTPException(404, "Unknown camera")
    return rt.public()


@router.get("/cameras/{cam_id}/detections")
async def detections(cam_id: str, request: Request, user: CurrentUser, db: DbSession):
    """Latest AI detections (normalized boxes) for a camera; empty unless the camera is LIVE."""
    await _authorize(db, user, cam_id)
    rt = _mgr(request).cams.get(cam_id)
    if not rt:
        raise HTTPException(404, "Unknown camera")
    if rt.state.value != "LIVE":
        return {"status": DETECTOR.status, "enabled": DETECTOR.is_enabled(cam_id), "fresh": False, "boxes": [], "counts": {}}
    return DETECTOR.latest(cam_id)


@router.post("/cameras/{cam_id}/detection")
async def set_detection(cam_id: str, request: Request, enabled: bool, user: CurrentUser, db: DbSession):
    """Switch AI detection ON/OFF for one camera (query param ?enabled=true|false)."""
    await _authorize(db, user, cam_id, manage=True)
    if cam_id not in _mgr(request).cams:
        raise HTTPException(404, "Unknown camera")
    DETECTOR.set_enabled(cam_id, enabled)
    return {"id": cam_id, "enabled": DETECTOR.is_enabled(cam_id)}


@router.post("/cameras/{cam_id}/reconnect")
async def reconnect(cam_id: str, request: Request, user: CurrentUser, db: DbSession):
    await _authorize(db, user, cam_id, manage=True)
    if not _mgr(request).reconnect(cam_id):
        raise HTTPException(404, "Unknown camera")
    return {"ok": True}


@router.get("/cameras/{cam_id}/stream")
async def stream(cam_id: str, request: Request, user: CurrentUser, db: DbSession):
    """WHEP URL + a short-lived playback token, only while the camera is genuinely LIVE."""
    await _authorize(db, user, cam_id)
    m = _mgr(request)
    rt = m.cams.get(cam_id)
    if not rt:
        raise HTTPException(404, "Unknown camera")
    live = rt.state.value == "LIVE"
    out = {"id": cam_id, "state": rt.state.value, "available": live, "whep_url": None, "token": None}
    if live:
        out.update(media.playback(request, user, cam_id, m.settings.webrtc_port))
    return out
