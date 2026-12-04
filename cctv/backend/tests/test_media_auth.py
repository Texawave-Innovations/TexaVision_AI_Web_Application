"""Secure video: MediaMTX authorization callback, playback tokens, and the guarded legacy /api/cameras* API.
FAKE camera manager/detector: these prove the authorization logic (unauthorized, expired, cross-tenant, suspended); the real
MediaMTX enforcement is exercised separately against the running MediaMTX process."""
import uuid
from types import SimpleNamespace

import pytest
from sqlalchemy import update

from app.adapters import State
from app.camera_integration.runtime import SaasCameraRuntime
from app.core import media
from app.main import app
from app.models import Organization, User
from app.services.detector import DETECTOR

from .test_alerts import login
from .test_phase3_api import PW, env, register  # noqa: F401
from .test_platform_admin import root_headers

AUTH = "/api/v1/media/auth"


class FakeRT:
    def __init__(self, cid):
        self.cfg = SimpleNamespace(id=cid, name=f"Camera {cid}", model="M", mac="AA", firmware="1", last_known_ip="192.168.1.6")
        self.state, self.ip, self.message, self.last_state_change = State.LIVE, "192.168.1.6", "Streaming", "t0"

    def public(self):
        return {"id": self.cfg.id, "name": self.cfg.name, "state": self.state.value}


class FakeManager:
    def __init__(self):
        self.cams = {"cam1": FakeRT("cam1"), "cam2": FakeRT("cam2")}
        self.settings = SimpleNamespace(webrtc_port=8889)

        async def healthy():
            return True
        self.mtx = SimpleNamespace(healthy=healthy)
        self.reconnected = []

    def reconnect(self, cid):
        self.reconnected.append(cid)
        return cid in self.cams


@pytest.fixture
def stack():
    mgr = FakeManager()
    rt = SaasCameraRuntime(None, None)
    rt.manager = mgr
    app.state.manager, app.state.saas_runtime = mgr, rt
    yield mgr
    for a in ("manager", "saas_runtime"):
        if hasattr(app.state, a):
            delattr(app.state, a)
    DETECTOR.set_enabled("cam1", False)


def wr(token="", path="cam1", action="read", protocol="webrtc", ip="192.168.1.50", **kw):
    return {"user": "", "password": "", "token": token, "ip": ip, "action": action, "path": path, "protocol": protocol,
            "id": "x", "query": "", **kw}


async def link(c, maker, org, legacy="cam1"):
    root = await root_headers(c, maker) if not hasattr(link, "root") else link.root
    return (await c.post(f"/api/v1/platform/organizations/{org}/legacy-cameras/{legacy}", headers=root)).status_code


async def test_media_callback_decisions(env, stack):
    c, maker = env
    ha, d = await register(c, "Acme", "a@acme.io")
    uid, org = (await c.get("/api/v1/auth/me", headers=ha)).json()["user"]["id"], d["organization_id"]
    good = media.issue_token(uid, org, "cam1")
    allow = [wr(good),                                                           # valid token for exactly this path
             wr(path="cam1", action="publish", protocol="rtsp", ip="127.0.0.1"),  # backend's own ffmpeg publisher
             wr(path="cam1", action="read", protocol="rtsp", ip="::1")]            # detector reading locally
    deny = [wr(),                                                                # no token
            wr("garbage"),
            wr(good, path="cam2"),                                               # token for another path
            wr(media.issue_token(uid, org, "cam1", ttl=-5)),                     # expired
            wr(good, action="publish"),                                          # WHIP publish with a viewer token
            wr(good, protocol="hls"), wr(good, protocol="srt"), wr(good, action="playback"),
            wr(path="cam1", action="publish", protocol="rtsp", ip="192.168.1.50"),   # RTSP publish from the LAN
            wr(path="cam1", action="read", protocol="webrtc", ip="127.0.0.1"),       # webrtc from localhost still needs a token
            wr(ha["Authorization"].split()[1])]                                  # a normal API access token is not a media token
    for b in allow:
        assert (await c.post(AUTH, json=b)).status_code == 200, b
    for b in deny:
        assert (await c.post(AUTH, json=b)).status_code == 401, b
    assert (await c.post(AUTH, content=b"{broken")).status_code == 401
    assert (await c.post(AUTH, json=[1, 2])).status_code == 401
    # token may also arrive as the password or in the query string (other clients)
    assert (await c.post(AUTH, json=wr(password=good))).status_code == 200
    assert (await c.post(AUTH, json=wr(query=f"token={good}"))).status_code == 200


async def test_token_dies_with_user_or_organization(env, stack):
    c, maker = env
    ha, d = await register(c, "Acme", "a@acme.io")
    uid, org = (await c.get("/api/v1/auth/me", headers=ha)).json()["user"]["id"], d["organization_id"]
    tok = media.issue_token(uid, org, "cam1")
    assert (await c.post(AUTH, json=wr(tok))).status_code == 200
    async with maker() as s:
        await s.execute(update(Organization).where(Organization.id == uuid.UUID(org)).values(is_active=False))
        await s.commit()
    assert (await c.post(AUTH, json=wr(tok))).status_code == 401                 # suspended organization
    async with maker() as s:
        await s.execute(update(Organization).where(Organization.id == uuid.UUID(org)).values(is_active=True))
        await s.execute(update(User).where(User.id == uuid.UUID(uid)).values(is_active=False))
        await s.commit()
    assert (await c.post(AUTH, json=wr(tok))).status_code == 401                 # deactivated user
    assert (await c.post(AUTH, json=wr(media.issue_token(uid, uuid.uuid4(), "cam1")))).status_code == 401   # forged org claim


async def test_legacy_api_requires_login_and_respects_tenancy(env, stack):
    c, maker = env
    ha, da = await register(c, "Acme", "a@acme.io")
    hb, db_ = await register(c, "Beta", "b@beta.io")
    root = await root_headers(c, maker)
    for m, p in (("GET", "/api/cameras"), ("GET", "/api/cameras/cam1"), ("GET", "/api/cameras/cam1/stream"), ("GET", "/api/cameras/cam1/detections"),
                 ("POST", "/api/cameras/cam1/detection?enabled=true"), ("POST", "/api/cameras/cam1/reconnect")):
        assert (await c.request(m, p)).status_code == 401, p                      # no token
        assert (await c.request(m, p, headers={"Authorization": "Bearer nope"})).status_code == 401, p
    pub = await c.get("/api/health")
    assert pub.status_code == 200 and set(pub.json()) == {"status", "mediamtx"}   # liveness stays public but leaks no camera ids/states/counts
    # nothing is linked yet: tenants see nothing and cannot touch cam1
    assert (await c.get("/api/cameras", headers=ha)).json() == []
    assert (await c.get("/api/cameras/cam1", headers=ha)).status_code == 404
    assert len((await c.get("/api/cameras", headers=root)).json()) == 2          # Super Admin sees every legacy camera
    assert (await c.post(f"/api/v1/platform/organizations/{da['organization_id']}/legacy-cameras/cam1", headers=root)).status_code == 201
    assert [x["id"] for x in (await c.get("/api/cameras", headers=ha)).json()] == ["cam1"]
    assert (await c.get("/api/cameras", headers=hb)).json() == []                # other tenant: nothing
    for h in (hb,):
        assert (await c.get("/api/cameras/cam1", headers=h)).status_code == 404
        assert (await c.get("/api/cameras/cam1/stream", headers=h)).status_code == 404
        assert (await c.post("/api/cameras/cam1/detection?enabled=true", headers=h)).status_code == 404
        assert (await c.post("/api/cameras/cam1/reconnect", headers=h)).status_code == 404
    assert (await c.get("/api/cameras/cam2", headers=ha)).status_code == 404     # cam2 is not Acme's
    s = (await c.get("/api/cameras/cam1/stream", headers=ha)).json()
    assert s["available"] is True and s["whep_url"].endswith("/cam1/whep")
    assert media.verify_token(s["token"], "cam1") is not None and media.verify_token(s["token"], "cam2") is None
    assert (await c.post("/api/cameras/cam1/reconnect", headers=ha)).status_code == 200 and stack.reconnected == ["cam1"]
    # a viewer (no cameras.manage) may watch but not control
    r = await c.post("/api/v1/users", headers=ha, json={"email": "v@acme.io", "password": PW, "full_name": "V", "role": "viewer"})
    assert r.status_code == 201
    hv = await login(c, "v@acme.io")
    assert (await c.get("/api/cameras/cam1/stream", headers=hv)).json()["available"] is True
    assert (await c.post("/api/cameras/cam1/detection?enabled=true", headers=hv)).status_code == 404
    assert (await c.post("/api/cameras/cam1/reconnect", headers=hv)).status_code == 404
    # camera offline: no URL and no token are handed out
    stack.cams["cam1"].state = State.OFFLINE
    off = (await c.get("/api/cameras/cam1/stream", headers=ha)).json()
    assert off["available"] is False and off["whep_url"] is None and off["token"] is None


async def test_platform_camera_stream_returns_scoped_token_and_blocks_other_tenants(env, stack):
    c, maker = env
    ha, da = await register(c, "Acme", "a@acme.io")
    hb, _ = await register(c, "Beta", "b@beta.io")
    root = await root_headers(c, maker)
    await c.post(f"/api/v1/platform/organizations/{da['organization_id']}/legacy-cameras/cam2", headers=root)
    cid = (await c.get("/api/v1/cameras", headers=ha)).json()["items"][0]["id"]
    s = (await c.get(f"/api/v1/cameras/{cid}/stream", headers=ha)).json()
    assert s["available"] and media.verify_token(s["token"], "cam2")
    assert (await c.get(f"/api/v1/cameras/{cid}/stream", headers=hb)).status_code == 404       # cross-tenant: no token issued
    assert (await c.get(f"/api/v1/cameras/{cid}/stream")).status_code == 401
