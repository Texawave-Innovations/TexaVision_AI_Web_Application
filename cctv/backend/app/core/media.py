"""Secure video playback. MediaMTX is configured with `authMethod: http` and calls POST /api/v1/media/auth for every
publish/read request, so authorization is enforced AT MediaMTX (not only in the frontend):

  * Browsers (WebRTC/WHEP, protocol 'webrtc') must present a short-lived signed token (type 'media') that names exactly one
    MediaMTX path. The token is only issued by an endpoint that already checked organization + camera permissions.
  * Internal processes (the backend's own ffmpeg publishers and the detector reading the stream) use RTSP from loopback; MediaMTX
    only listens for RTSP on 127.0.0.1, and loopback RTSP is the only unauthenticated path.
  * Everything else (WHIP publish, HLS, SRT, playback, unknown actions) is denied. If this backend is down, MediaMTX denies (fails closed).
Camera credentials never reach the browser: MediaMTX pulls/receives the stream from the backend's adapters."""
from __future__ import annotations

import ipaddress
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs

import jwt
from fastapi import Request

from .security import _settings


def _now() -> datetime:
    return datetime.now(timezone.utc)


def issue_token(user_id, org_id, path: str, ttl: int | None = None) -> str:
    ttl = ttl or _settings.media_token_seconds
    payload = {"sub": str(user_id), "org": str(org_id) if org_id else None, "type": "media", "path": path,
               "iat": _now(), "exp": _now() + timedelta(seconds=ttl), "jti": uuid.uuid4().hex}
    return jwt.encode(payload, _settings.secret_key, algorithm=_settings.algorithm)


def playback(request: Request, user, path: str, webrtc_port: int) -> dict:
    """The fields a client needs to start playback of one path."""
    return {"whep_url": f"http://{request.url.hostname}:{webrtc_port}/{path}/whep",
            "token": issue_token(user.id, user.organization_id, path), "expires_in": _settings.media_token_seconds}


def _internal(ip: str) -> bool:
    """True when `ip` is inside MEDIA_INTERNAL_CIDRS (default: loopback only)."""
    try:
        addr = ipaddress.ip_address(ip.strip("[]"))
        if getattr(addr, "ipv4_mapped", None):
            addr = addr.ipv4_mapped
        return any(addr in ipaddress.ip_network(c.strip(), strict=False) for c in _settings.media_internal_cidrs.split(",") if c.strip())
    except ValueError:
        return False


def extract_token(body: dict) -> str:
    """MediaMTX forwards `Authorization: Bearer x` as `token`; accept the same value as password or ?token= for other clients."""
    t = body.get("token") or body.get("password") or ""
    if not t:
        q = parse_qs(body.get("query") or "")
        t = (q.get("token") or [""])[0]
    return t


def verify_token(token: str, path: str) -> dict | None:
    """The token's claims when it is a valid, unexpired media token for exactly this path; otherwise None."""
    try:
        c = jwt.decode(token, _settings.secret_key, algorithms=[_settings.algorithm])
    except jwt.InvalidTokenError:
        return None
    if c.get("type") != "media" or c.get("path") != path:
        return None
    return c


def internal_allowed(body: dict) -> bool:
    """Internal (loopback by default) RTSP/RTMP publish or read by the backend's own processes."""
    return (body.get("action") in ("publish", "read") and str(body.get("protocol", "")).lower() in ("rtsp", "rtsps", "rtmp")
            and _internal(str(body.get("ip", ""))))
