"""Phase 4 camera API tests: SQLite-backed API logic + SIMULATED devices (not hardware, not PostgreSQL proof)."""
import uuid

import pytest
from sqlalchemy import select

from app.camera_integration import service
from app.core import vault
from app.main import app
from app.models import AuditLog, Organization
from app.models.cameras import CameraCredential, CameraRegistry

from .test_camera_integration import RtspSim, _onvif_transport
from .test_phase3_api import PW, env, make_user, register  # noqa: F401  (env is a fixture)


class StubRuntime:
    def __init__(self):
        self.calls = []

    def apply(self, cid): self.calls.append(("apply", cid))
    async def remove(self, cid): self.calls.append(("remove", cid))
    def reconnect(self, cid): self.calls.append(("reconnect", cid)); return True
    def set_detection(self, cid, on): self.calls.append(("detect", cid, on))
    def info(self, cid): return {"state": "LIVE", "message": "Streaming", "since": None}


@pytest.fixture(autouse=True)
def runtime(monkeypatch):
    monkeypatch.delenv("CAMERA_ALLOW_LOOPBACK", raising=False)
    rt = StubRuntime()
    app.state.saas_runtime = rt
    yield rt
    del app.state.saas_runtime


def body(port, **kw):
    b = {"name": "Front door", "host": "127.0.0.1", "protocol": "rtsp", "rtsp_port": port, "rtsp_path": "/live",
         "username": "admin", "password": "S3cretCamPw!"}
    b.update(kw)
    return b


async def test_ssrf_blocked_by_default_and_for_metadata_ip(env):
    c, _ = env
    h, _ = await register(c, "Acme", "a@acme.io")
    for host in ("127.0.0.1", "169.254.169.254", "0.0.0.0"):
        r = await c.post("/api/v1/cameras", headers=h, json=body(554, host=host))
        assert r.status_code == 422, (host, r.text)
        t = await c.post("/api/v1/cameras/test", headers=h, json={"host": host})
        assert t.json()["result"]["code"] == "REJECTED"


async def test_create_encrypts_password_never_returns_it_and_audits_safely(env, monkeypatch, runtime):
    c, maker = env
    monkeypatch.setenv("CAMERA_ALLOW_LOOPBACK", "1")
    h, d = await register(c, "Acme", "a@acme.io")
    r = await c.post("/api/v1/cameras", headers=h, json=body(8554))
    assert r.status_code == 201, r.text
    cam = r.json()
    assert cam["has_credentials"] and cam["username"] == "admin" and cam["runtime"]["state"] == "LIVE"
    assert "S3cretCamPw" not in r.text and "password" not in {k for k in cam if k != "has_credentials"}
    assert ("apply", uuid.UUID(cam["id"])) in runtime.calls
    async with maker() as s:
        cred = (await s.execute(select(CameraCredential))).scalar_one()
        assert cred.password_encrypted and "S3cretCamPw" not in cred.password_encrypted and cred.password_hash is None
        assert vault.decrypt_secret(cred.password_encrypted) == "S3cretCamPw!"
        logs = " ".join(f"{a.action} {a.detail}" for a in (await s.execute(select(AuditLog))).scalars())
        assert "S3cretCamPw" not in logs and "camera.create" in logs
    for url in ("/api/v1/cameras", f"/api/v1/cameras/{cam['id']}"):
        assert "S3cretCamPw" not in (await c.get(url, headers=h)).text


async def test_connection_test_endpoints_with_simulated_digest_camera(env, monkeypatch):
    c, _ = env
    monkeypatch.setenv("CAMERA_ALLOW_LOOPBACK", "1")
    h, _ = await register(c, "Acme", "a@acme.io")
    async with RtspSim("digest", "admin", "S3cretCamPw!") as sim:
        ok = (await c.post("/api/v1/cameras/test", headers=h, json={**body(sim.port)})).json()
        assert ok["result"]["ok"] and ok["result"]["video_codec"] == "H264" and "S3cretCamPw" not in str(ok)
        bad = (await c.post("/api/v1/cameras/test", headers=h, json=body(sim.port, password="nope"))).json()
        assert bad["result"]["code"] == "AUTH_FAILED"
        nf = (await c.post("/api/v1/cameras/test", headers=h, json=body(sim.port, rtsp_path="/wrong"))).json()
        assert nf["result"]["code"] == "NOT_FOUND"
        cam = (await c.post("/api/v1/cameras", headers=h, json=body(sim.port))).json()
        stored = (await c.post(f"/api/v1/cameras/{cam['id']}/test", headers=h)).json()
        assert stored["result"]["ok"]           # password decrypted from the vault and accepted by the camera


async def test_onvif_resolution_feeds_rtsp_probe(env, monkeypatch):
    monkeypatch.setenv("CAMERA_ALLOW_LOOPBACK", "1")
    async with RtspSim("digest", "admin", "pw") as sim:
        tr, _ = _onvif_transport(rtsp_uri=f"rtsp://10.9.9.9:{sim.port}/live")
        orig = service.onvif.OnvifClient
        monkeypatch.setattr(service.onvif, "OnvifClient", lambda *a, **k: orig(*a, transport=tr, **k))
        res = await service.resolve_and_probe(service.ConnParams(host="127.0.0.1", protocol="onvif", user="admin", password="pw"))
    assert res.result.ok and res.profile_token == "profile1"
    assert res.target.host == "127.0.0.1" and res.target.port == sim.port       # device-advertised 10.9.9.9 ignored
    assert res.onvif["model"] == "SIM-1" and "pw" not in str(res.onvif)


async def test_tenant_isolation_between_organizations(env, monkeypatch):
    c, _ = env
    monkeypatch.setenv("CAMERA_ALLOW_LOOPBACK", "1")
    ha, _ = await register(c, "Acme", "a@acme.io")
    hb, _ = await register(c, "Beta", "b@beta.io")
    cam = (await c.post("/api/v1/cameras", headers=ha, json=body(8554))).json()
    cid = cam["id"]
    assert (await c.get("/api/v1/cameras", headers=hb)).json()["total"] == 0
    for method, url, kw in (("get", f"/api/v1/cameras/{cid}", {}), ("patch", f"/api/v1/cameras/{cid}", {"json": {"name": "x"}}),
                            ("delete", f"/api/v1/cameras/{cid}", {}), ("post", f"/api/v1/cameras/{cid}/test", {}),
                            ("get", f"/api/v1/cameras/{cid}/stream", {}), ("get", f"/api/v1/cameras/{cid}/health", {}),
                            ("post", f"/api/v1/cameras/{cid}/detection?enabled=true", {}),
                            ("get", f"/api/v1/cameras/{cid}/detections", {})):
        r = await getattr(c, method)(url, headers=hb, **kw)
        assert r.status_code == 404, (method, url, r.status_code)
    assert (await c.get(f"/api/v1/cameras/{cid}", headers=ha)).status_code == 200


async def test_rbac_viewer_reads_but_cannot_manage(env, monkeypatch):
    c, _ = env
    monkeypatch.setenv("CAMERA_ALLOW_LOOPBACK", "1")
    ha, _ = await register(c, "Acme", "a@acme.io")
    viewer = await make_user(c, ha, "v@acme.io", "viewer")
    cam = (await c.post("/api/v1/cameras", headers=ha, json=body(8554))).json()
    assert (await c.get("/api/v1/cameras", headers=viewer)).status_code == 200
    assert (await c.get(f"/api/v1/cameras/{cam['id']}/stream", headers=viewer)).status_code == 200
    for method, url, kw in (("post", "/api/v1/cameras", {"json": body(8554)}), ("post", "/api/v1/cameras/test", {"json": {"host": "10.0.0.5"}}),
                            ("post", "/api/v1/cameras/discover", {"json": {}}), ("delete", f"/api/v1/cameras/{cam['id']}", {}),
                            ("patch", f"/api/v1/cameras/{cam['id']}", {"json": {"name": "x"}})):
        assert (await getattr(c, method)(url, headers=viewer, **kw)).status_code == 403, (method, url)
    assert (await c.get("/api/v1/cameras")).status_code == 401


async def test_plan_camera_limit_enforced(env, monkeypatch):
    c, maker = env
    monkeypatch.setenv("CAMERA_ALLOW_LOOPBACK", "1")
    h, d = await register(c, "Acme", "a@acme.io")
    async with maker() as s:
        org = (await s.execute(select(Organization))).scalar_one()
        org.max_cameras = 1
        await s.commit()
    assert (await c.post("/api/v1/cameras", headers=h, json=body(8554))).status_code == 201
    assert (await c.post("/api/v1/cameras", headers=h, json=body(8554, name="Second"))).status_code == 409


async def test_update_rotates_password_deactivate_and_delete(env, monkeypatch, runtime):
    c, maker = env
    monkeypatch.setenv("CAMERA_ALLOW_LOOPBACK", "1")
    h, _ = await register(c, "Acme", "a@acme.io")
    cam = (await c.post("/api/v1/cameras", headers=h, json=body(8554))).json()
    cid = uuid.UUID(cam["id"])
    async with maker() as s:
        old = (await s.execute(select(CameraCredential.password_encrypted))).scalar_one()
    r = await c.patch(f"/api/v1/cameras/{cid}", headers=h, json={"password": "NewPw-123", "name": "Renamed"})
    assert r.status_code == 200 and r.json()["name"] == "Renamed" and "NewPw" not in r.text
    async with maker() as s:
        new = (await s.execute(select(CameraCredential.password_encrypted))).scalar_one()
    assert new != old and vault.decrypt_secret(new) == "NewPw-123"
    assert (await c.patch(f"/api/v1/cameras/{cid}", headers=h, json={"is_active": False})).status_code == 200
    assert ("remove", cid) in runtime.calls
    assert (await c.delete(f"/api/v1/cameras/{cid}", headers=h)).status_code == 204
    async with maker() as s:
        assert (await s.execute(select(CameraRegistry))).first() is None
        assert (await s.execute(select(CameraCredential))).first() is None      # credential removed with the camera
    assert (await c.get(f"/api/v1/cameras/{cid}", headers=h)).status_code == 404


async def test_brand_catalog_claims_nothing_verified_and_validation(env):
    c, _ = env
    h, _ = await register(c, "Acme", "a@acme.io")
    cat = (await c.get("/api/v1/cameras/brands", headers=h)).json()
    assert cat["profiles"] and all(p["verified"] is False for p in cat["profiles"])
    assert (await c.post("/api/v1/cameras", headers=h, json=body(554, protocol="kp2p"))).status_code == 422
    assert (await c.post("/api/v1/cameras", headers=h, json=body(554, rtsp_path="nolead"))).status_code == 422
    assert (await c.post("/api/v1/cameras", headers=h, json=body(99999))).status_code == 422
