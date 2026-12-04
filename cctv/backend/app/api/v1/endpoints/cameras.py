"""SaaS camera management: registration, connection testing, discovery, health, live stream and AI toggle.
Every query is tenant-scoped; every mutation is permission-checked and audited. Passwords are write-only."""
import uuid

from fastapi import APIRouter, Query, Request, Response
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from ....camera_integration import onvif, profiles
from ....config import Settings
from ....camera_integration.runtime import path_name
from ....camera_integration.service import ConnParams, resolve_and_probe
from ....camera_integration.source import TargetRejected, resolve_host
from ....core import audit, media, quota, vault
from ....core.deps import DbSession, OrgId, perm
from ....core.exceptions import ConflictError, NotFoundError, ServiceUnavailableError, ValidationError
from ....models.auth import User
from ....models.cameras import CameraCredential, CameraProtocol, CameraRegistry, CameraStatus
from ....models.organization import Branch, Organization
from ....schemas.cameras import CameraCreate, CameraRead, CameraUpdate, ConnectionTest, DiscoverRequest
from ....schemas.common import Page
from ....services.detector import DETECTOR

router = APIRouter(prefix="/cameras", tags=["cameras"])


def _rt(request: Request):
    return getattr(request.app.state, "saas_runtime", None)


def _read(cam: CameraRegistry, rt) -> CameraRead:
    cred = cam.credential
    data = {c.name: getattr(cam, c.name) for c in CameraRegistry.__table__.columns}
    data.update(protocol=cam.protocol.value, status=cam.status.value, username=cred.username if cred else None,
                has_credentials=bool(cred and cred.password_encrypted),
                runtime=rt.info(cam.id) if rt else None)
    return CameraRead.model_validate(data)


async def _get(db, org_id: uuid.UUID, camera_id: uuid.UUID) -> CameraRegistry:
    cam = (await db.execute(select(CameraRegistry).options(selectinload(CameraRegistry.credential))
                            .where(CameraRegistry.organization_id == org_id, CameraRegistry.id == camera_id)
                            .execution_options(populate_existing=True))).scalar_one_or_none()
    if cam is None:
        raise NotFoundError("Camera not found")
    return cam


async def _check_host(host: str) -> str:
    try:
        return await resolve_host(host)
    except TargetRejected as e:
        raise ValidationError(str(e)) from e


async def _check_branch(db, org_id, branch_id):
    if branch_id is not None:
        ok = (await db.execute(select(Branch.id).where(Branch.id == branch_id, Branch.organization_id == org_id))).first()
        if not ok:
            raise ValidationError("Branch does not belong to this organization")


def _params(body, stored_password: str | None = None, stored_user: str | None = None) -> ConnParams:
    return ConnParams(host=body.host, protocol=body.protocol, rtsp_port=body.rtsp_port, rtsp_tls=body.rtsp_tls,
                      rtsp_path=body.rtsp_path, stream_url_path=body.stream_url_path, manufacturer=body.manufacturer,
                      device_type=body.device_type, channel=body.channel, onvif_port=body.onvif_port,
                      onvif_profile_token=body.onvif_profile_token,
                      user=getattr(body, "username", None) or stored_user,
                      password=getattr(body, "password", None) or stored_password)


# ---------------------------------------------------------------- static routes first
@router.get("/brands")
async def brand_catalog(_: User = perm("cameras.read")):
    """Stream-path templates. `verified` is true only for brands tested on real hardware (currently none)."""
    return {"profiles": profiles.catalog(), "protocols": ["rtsp", "onvif"],
            "notes": "Templates are untested starting points. RTSP/RTSPS and ONVIF follow open standards."}


@router.post("/test")
async def test_connection(body: ConnectionTest, request: Request, db: DbSession, org_id: OrgId,
                          actor: User = perm("cameras.manage")):
    """Test connectivity/credentials for a camera that is not registered yet. Nothing is stored."""
    res = await resolve_and_probe(_params(body))
    audit.record(db, action="camera.test", user=actor, org_id=org_id, resource_type="camera",
                 detail=f"{res.result.code}", request=request)
    return {"result": res.result.public(), "onvif": res.onvif,
            "resolved_url": res.target.safe_url() if res.target else None}


@router.post("/discover")
async def discover(body: DiscoverRequest, request: Request, db: DbSession, org_id: OrgId,
                   actor: User = perm("cameras.manage")):
    """ONVIF WS-Discovery (multicast) on the server's LAN segment. Marks devices already registered in this org."""
    found = await onvif.discover(timeout=body.timeout_seconds)
    known = {h for h in (await db.execute(select(CameraRegistry.host, CameraRegistry.last_known_ip)
                                          .where(CameraRegistry.organization_id == org_id))).all() for h in h}
    for d in found:
        d["already_registered"] = d["ip"] in known
    audit.record(db, action="camera.discover", user=actor, org_id=org_id, resource_type="camera",
                 detail=f"found={len(found)}", request=request)
    return {"devices": found, "note": "Multicast discovery only sees devices on the server's own network segment."}


# ---------------------------------------------------------------- CRUD
@router.get("", response_model=Page[CameraRead])
async def list_cameras(request: Request, db: DbSession, org_id: OrgId, _: User = perm("cameras.read"),
                       status: CameraStatus | None = None, q: str | None = Query(None, max_length=100),
                       limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)):
    stmt = select(CameraRegistry).where(CameraRegistry.organization_id == org_id)
    if status:
        stmt = stmt.where(CameraRegistry.status == status)
    if q:
        stmt = stmt.where(or_(CameraRegistry.name.ilike(f"%{q}%"), CameraRegistry.host.ilike(f"%{q}%")))
    total = (await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (await db.execute(stmt.options(selectinload(CameraRegistry.credential)).order_by(CameraRegistry.name)
                             .limit(limit).offset(offset))).scalars().all()
    rt = _rt(request)
    return Page[CameraRead](items=[_read(c, rt) for c in rows], total=total)


@router.post("", response_model=CameraRead, status_code=201)
async def create_camera(body: CameraCreate, request: Request, db: DbSession, org_id: OrgId,
                        actor: User = perm("cameras.manage")):
    ip = await _check_host(body.host)
    await _check_branch(db, org_id, body.branch_id)
    org = await db.get(Organization, org_id)
    if org is None:
        raise NotFoundError("Organization not found")
    await quota.enforce(db, org_id, "cameras")
    count = (await db.execute(select(func.count()).select_from(CameraRegistry)
                              .where(CameraRegistry.organization_id == org_id))).scalar_one()
    if count >= org.max_cameras:
        raise ConflictError(f"Camera limit reached for this plan ({org.max_cameras})")
    cam = CameraRegistry(organization_id=org_id, branch_id=body.branch_id, name=body.name, host=body.host,
                         last_known_ip=ip, protocol=CameraProtocol(body.protocol), manufacturer=body.manufacturer,
                         model=body.model, device_type=body.device_type, channel=body.channel,
                         rtsp_port=body.rtsp_port, rtsp_tls=body.rtsp_tls, rtsp_path=body.rtsp_path,
                         stream_url_path=body.stream_url_path, onvif_port=body.onvif_port,
                         onvif_profile_token=body.onvif_profile_token, mac_address=body.mac_address,
                         location_description=body.location_description,
                         ai_detection_enabled=body.ai_detection_enabled, status=CameraStatus.CONNECTING)
    db.add(cam)
    try:
        await db.flush()
    except IntegrityError as e:
        raise ConflictError("Camera could not be created") from e
    if body.username or body.password:
        db.add(CameraCredential(camera_id=cam.id, username=body.username,
                                password_encrypted=vault.encrypt_secret(body.password) if body.password else None))
    audit.record(db, action="camera.create", user=actor, org_id=org_id, resource_type="camera", resource_id=cam.id,
                 detail=f"protocol={body.protocol}", request=request)
    await db.commit()   # the runtime reads the row from its own session, so it must be committed first
    if (rt := _rt(request)):
        rt.apply(cam.id)
    return _read(await _get(db, org_id, cam.id), rt)


@router.get("/{camera_id}", response_model=CameraRead)
async def get_camera(camera_id: uuid.UUID, request: Request, db: DbSession, org_id: OrgId, _: User = perm("cameras.read")):
    return _read(await _get(db, org_id, camera_id), _rt(request))


@router.patch("/{camera_id}", response_model=CameraRead)
async def update_camera(camera_id: uuid.UUID, body: CameraUpdate, request: Request, db: DbSession, org_id: OrgId,
                        actor: User = perm("cameras.manage")):
    cam = await _get(db, org_id, camera_id)
    data = body.model_dump(exclude_unset=True)
    username, password = data.pop("username", None), data.pop("password", None)
    if "branch_id" in data:
        await _check_branch(db, org_id, data["branch_id"])
    if "host" in data:
        data["last_known_ip"] = await _check_host(data["host"])
    for k, v in data.items():
        setattr(cam, k, v)
    if username is not None or password is not None:
        cred = cam.credential or CameraCredential(camera_id=cam.id)
        if username is not None:
            cred.username = username
        if password is not None:
            cred.password_encrypted = vault.encrypt_secret(password)
        db.add(cred)
    audit.record(db, action="camera.update", user=actor, org_id=org_id, resource_type="camera", resource_id=cam.id,
                 detail=",".join(sorted(list(data) + (["credentials"] if (username is not None or password is not None) else []))),
                 request=request)
    await db.commit()
    rt = _rt(request)
    if rt:
        if cam.is_active and cam.legacy_camera_id:
            rt.apply_bridge(cam.id, cam.legacy_camera_id, cam.ai_detection_enabled)
        elif cam.is_active:
            rt.apply(cam.id)
        else:
            await rt.remove(cam.id)
    return _read(await _get(db, org_id, cam.id), rt)


@router.delete("/{camera_id}", status_code=204)
async def delete_camera(camera_id: uuid.UUID, request: Request, db: DbSession, org_id: OrgId,
                        actor: User = perm("cameras.manage")):
    """Removes the camera and its encrypted credential. Past occupancy history is kept (camera link set to NULL)."""
    cam = await _get(db, org_id, camera_id)
    audit.record(db, action="camera.delete", user=actor, org_id=org_id, resource_type="camera", resource_id=cam.id,
                 request=request)
    await db.delete(cam)
    await db.commit()
    if (rt := _rt(request)):
        await rt.remove(camera_id)
    return Response(status_code=204)


# ---------------------------------------------------------------- operations on a registered camera
@router.post("/{camera_id}/test")
async def test_registered(camera_id: uuid.UUID, request: Request, db: DbSession, org_id: OrgId,
                          actor: User = perm("cameras.manage")):
    cam = await _get(db, org_id, camera_id)
    cred = cam.credential
    pw = vault.decrypt_secret(cred.password_encrypted) if cred and cred.password_encrypted else None
    p = ConnParams(host=cam.host or cam.last_known_ip or "", protocol=cam.protocol.value, rtsp_port=cam.rtsp_port,
                   rtsp_tls=cam.rtsp_tls, rtsp_path=cam.rtsp_path, stream_url_path=cam.stream_url_path,
                   manufacturer=cam.manufacturer, device_type=cam.device_type, channel=cam.channel,
                   onvif_port=cam.onvif_port, onvif_profile_token=cam.onvif_profile_token,
                   user=cred.username if cred else None, password=pw)
    res = await resolve_and_probe(p)
    audit.record(db, action="camera.test", user=actor, org_id=org_id, resource_type="camera", resource_id=cam.id,
                 detail=res.result.code, request=request)
    return {"result": res.result.public(), "onvif": res.onvif}


@router.post("/{camera_id}/reconnect")
async def reconnect(camera_id: uuid.UUID, request: Request, db: DbSession, org_id: OrgId,
                    actor: User = perm("cameras.manage")):
    cam = await _get(db, org_id, camera_id)
    rt = _rt(request)
    if rt is None:
        raise ServiceUnavailableError("Camera runtime is not running")
    if not rt.reconnect(cam.id):
        rt.apply(cam.id)
    audit.record(db, action="camera.reconnect", user=actor, org_id=org_id, resource_type="camera", resource_id=cam.id,
                 request=request)
    return {"ok": True}


@router.get("/{camera_id}/health")
async def camera_health(camera_id: uuid.UUID, request: Request, db: DbSession, org_id: OrgId, _: User = perm("cameras.read")):
    cam = await _get(db, org_id, camera_id)
    rt = _rt(request)
    return {"id": cam.id, "status": cam.status.value, "last_checked_at": cam.last_checked_at,
            "last_seen_at": cam.last_seen_at, "consecutive_failures": cam.consecutive_failures,
            "last_error": cam.last_error, "runtime": rt.info(cam.id) if rt else None}


@router.get("/{camera_id}/stream")
async def stream(camera_id: uuid.UUID, request: Request, db: DbSession, org_id: OrgId, user: User = perm("cameras.read")):
    """WHEP URL + short-lived playback token, only while the camera is genuinely LIVE. MediaMTX itself enforces the token
    (see core/media.py)."""
    cam = await _get(db, org_id, camera_id)
    rt = _rt(request)
    info = rt.info(cam.id) if rt else {"state": "OFFLINE"}
    live = info.get("state") == "LIVE"
    port = Settings().webrtc_port
    path = cam.legacy_camera_id or path_name(cam.id)      # a bridged camera is watched through the original MediaMTX path
    out = {"id": cam.id, "state": info.get("state"), "available": live, "whep_url": None, "token": None}
    if live:                                   # MediaMTX only serves this path to a holder of this short-lived token
        out.update(media.playback(request, user, path, port))
    return out


@router.get("/{camera_id}/detections")
async def detections(camera_id: uuid.UUID, request: Request, db: DbSession, org_id: OrgId, _: User = perm("cameras.read")):
    cam = await _get(db, org_id, camera_id)
    rt = _rt(request)
    key = cam.legacy_camera_id or str(cam.id)
    if not rt or rt.info(cam.id).get("state") != "LIVE":
        return {"status": DETECTOR.status, "enabled": DETECTOR.is_enabled(key), "fresh": False, "boxes": [], "counts": {}}
    return DETECTOR.latest(key)


@router.post("/{camera_id}/detection")
async def set_detection(camera_id: uuid.UUID, enabled: bool, request: Request, db: DbSession, org_id: OrgId,
                        actor: User = perm("cameras.manage")):
    cam = await _get(db, org_id, camera_id)
    rt = _rt(request)
    if rt is None:
        raise ServiceUnavailableError("Camera runtime is not running")
    cam.ai_detection_enabled = enabled
    audit.record(db, action="camera.detection", user=actor, org_id=org_id, resource_type="camera", resource_id=cam.id,
                 detail=str(enabled), request=request)
    await db.commit()
    rt.set_detection(cam.id, enabled)
    return {"id": cam.id, "enabled": DETECTOR.is_enabled(cam.legacy_camera_id or str(cam.id))}
