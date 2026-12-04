"""MediaMTX authentication callback (see core/media.py). Called by MediaMTX itself, never by browsers.
Answers 200 (allow) or 401 (deny) and nothing else; it reveals nothing about cameras."""
from __future__ import annotations

import logging
import uuid

from fastapi import APIRouter, Request, Response
from sqlalchemy import select

from ....core import media
from ....core.deps import DbSession
from ....models.auth import User
from ....models.organization import Organization

router = APIRouter(prefix="/media", tags=["media"])
log = logging.getLogger("media.auth")


@router.post("/auth", include_in_schema=True)
async def media_auth(request: Request, db: DbSession):
    """MediaMTX `authMethod: http` hook. Body: {user, password, token, ip, action, path, protocol, id, query}."""
    try:
        body = await request.json()
        if not isinstance(body, dict):
            return Response(status_code=401)
    except Exception:
        return Response(status_code=401)
    if media.internal_allowed(body):
        return Response(status_code=200)
    if body.get("action") != "read" or str(body.get("protocol", "")).lower() != "webrtc":
        log.info("media auth denied: action=%s protocol=%s", body.get("action"), body.get("protocol"))
        return Response(status_code=401)
    claims = media.verify_token(media.extract_token(body), str(body.get("path") or ""))
    if claims is None:
        return Response(status_code=401)
    try:                                       # the viewer must still be an active user of an active organization
        user = (await db.execute(select(User).where(User.id == uuid.UUID(claims["sub"]), User.is_active.is_(True)))).scalar_one_or_none()
        if user is None:
            return Response(status_code=401)
        if user.organization_id is not None:
            org = await db.get(Organization, user.organization_id)
            if org is None or not org.is_active or str(user.organization_id) != claims.get("org"):
                return Response(status_code=401)
    except (ValueError, KeyError):
        return Response(status_code=401)
    return Response(status_code=200)
