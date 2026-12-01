from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from ..services.detector import DETECTOR

router = APIRouter(prefix="/api")


def _mgr(request: Request):
    return request.app.state.manager


@router.get("/health")
async def health(request: Request):
    m = _mgr(request)
    mtx_ok = await m.mtx.healthy()
    states = {cid: rt.state.value for cid, rt in m.cams.items()}
    return {"status": "ok" if mtx_ok else "degraded", "mediamtx": "up" if mtx_ok else "down",
            "cameras": states, "live": sum(s == "LIVE" for s in states.values()), "total": len(states)}


@router.get("/cameras")
async def cameras(request: Request):
    return [rt.public() for rt in _mgr(request).cams.values()]


@router.get("/cameras/{cam_id}")
async def camera(cam_id: str, request: Request):
    rt = _mgr(request).cams.get(cam_id)
    if not rt:
        raise HTTPException(404, "Unknown camera")
    return rt.public()


@router.get("/cameras/{cam_id}/detections")
async def detections(cam_id: str, request: Request):
    """Latest AI detections (normalized boxes) for a camera; empty unless the camera is LIVE."""
    rt = _mgr(request).cams.get(cam_id)
    if not rt:
        raise HTTPException(404, "Unknown camera")
    if rt.state.value != "LIVE":
        return {"status": DETECTOR.status, "enabled": DETECTOR.is_enabled(cam_id), "fresh": False, "boxes": [], "counts": {}}
    return DETECTOR.latest(cam_id)


@router.post("/cameras/{cam_id}/detection")
async def set_detection(cam_id: str, request: Request, enabled: bool):
    """Switch AI detection ON/OFF for one camera (query param ?enabled=true|false)."""
    if cam_id not in _mgr(request).cams:
        raise HTTPException(404, "Unknown camera")
    DETECTOR.set_enabled(cam_id, enabled)
    return {"id": cam_id, "enabled": DETECTOR.is_enabled(cam_id)}


@router.post("/cameras/{cam_id}/reconnect")
async def reconnect(cam_id: str, request: Request):
    if not _mgr(request).reconnect(cam_id):
        raise HTTPException(404, "Unknown camera")
    return {"ok": True}


@router.get("/cameras/{cam_id}/stream")
async def stream(cam_id: str, request: Request):
    """WHEP URL is only returned while the camera is genuinely LIVE."""
    m = _mgr(request)
    rt = m.cams.get(cam_id)
    if not rt:
        raise HTTPException(404, "Unknown camera")
    live = rt.state.value == "LIVE"
    host = request.url.hostname
    return {"id": cam_id, "state": rt.state.value, "available": live,
            "whep_url": f"http://{host}:{m.settings.webrtc_port}/{cam_id}/whep" if live else None}

