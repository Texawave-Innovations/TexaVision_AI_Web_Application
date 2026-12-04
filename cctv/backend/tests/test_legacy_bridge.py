"""Legacy (cameras.yaml) camera bridge: Super Admin links cam1/cam2 to an organization as platform cameras. Uses a FAKE manager and
FAKE detector - this proves the wiring, NOT physical-camera behaviour (that is verified separately against the real cameras)."""
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.adapters import State
from app.camera_integration.runtime import SaasCameraRuntime
from app.main import app
from app.models import CameraRegistry, Seat, Workstation
from app.occupancy.engine import OccupancyEngine

from .test_alerts import login
from .test_phase3_api import PW, env, register  # noqa: F401
from .test_platform_admin import root_headers

CFG = SimpleNamespace(id="cam1", name="Mech Room Camera 1", model="TI8184-A", mac="A4:86:DB:1F:E6:C5", firmware="4.9", last_known_ip="192.168.1.6")


class FakeManager:
    def __init__(self):
        self.cams = {"cam1": SimpleNamespace(cfg=CFG, state=State.LIVE, message="Streaming", ip="192.168.1.6", last_state_change="t0")}
        self.reconnected = []

    def reconnect(self, cid):
        self.reconnected.append(cid)
        return cid in self.cams


@pytest.fixture
def fake_stack():
    mgr = FakeManager()
    rt = SaasCameraRuntime(None, None)
    rt.manager = mgr
    app.state.manager, app.state.saas_runtime = mgr, rt
    yield mgr, rt
    for a in ("manager", "saas_runtime"):
        if hasattr(app.state, a):
            delattr(app.state, a)


async def test_link_requires_super_admin_and_is_unique(env, fake_stack):
    c, maker = env
    mgr, rt = fake_stack
    ha, d = await register(c, "Acme", "a@acme.io")
    hb, db_ = await register(c, "Beta", "b@beta.io")
    root = await root_headers(c, maker)
    org = d["organization_id"]
    assert (await c.post(f"/api/v1/platform/organizations/{org}/legacy-cameras/cam1", headers=ha)).status_code == 403
    assert (await c.get("/api/v1/platform/legacy-cameras", headers=ha)).status_code == 403
    assert (await c.post(f"/api/v1/platform/organizations/{org}/legacy-cameras/nope", headers=root)).status_code == 404
    r = await c.post(f"/api/v1/platform/organizations/{org}/legacy-cameras/cam1", headers=root)
    assert r.status_code == 201 and r.json()["state"] == "LIVE"
    assert (await c.post(f"/api/v1/platform/organizations/{db_['organization_id']}/legacy-cameras/cam1", headers=root)).status_code == 409   # one org only
    lst = (await c.get("/api/v1/platform/legacy-cameras", headers=root)).json()
    assert lst[0]["legacy_id"] == "cam1" and lst[0]["organization_name"] == "Acme" and "password" not in str(lst).lower()
    # the tenant sees it as a normal platform camera with the REAL (mirrored) state; the other tenant sees nothing
    cams = (await c.get("/api/v1/cameras", headers=ha)).json()["items"]
    assert len(cams) == 1 and cams[0]["legacy_camera_id"] == "cam1" and cams[0]["protocol"] == "kp2p"
    assert cams[0]["runtime"]["state"] == "LIVE" and cams[0]["has_credentials"] is False
    assert (await c.get("/api/v1/cameras", headers=hb)).json()["items"] == []
    cid = cams[0]["id"]
    s = (await c.get(f"/api/v1/cameras/{cid}/stream", headers=ha)).json()
    assert s["available"] is True and s["whep_url"].endswith("/cam1/whep")            # watched through the ORIGINAL path
    mgr.cams["cam1"].state = State.OFFLINE
    assert (await c.get(f"/api/v1/cameras/{cid}/stream", headers=ha)).json()["available"] is False
    assert (await c.post(f"/api/v1/cameras/{cid}/reconnect", headers=ha)).status_code == 200 and mgr.reconnected == ["cam1"]
    # tenant cannot forge a bridge through the API
    r = await c.post("/api/v1/cameras", headers=hb, json={"name": "x", "host": "192.168.1.50", "legacy_camera_id": "cam2"})
    async with maker() as ss:
        assert not (await ss.execute(select(CameraRegistry).where(CameraRegistry.legacy_camera_id == "cam2"))).first()


async def test_unlinking_never_touches_the_legacy_camera(env, fake_stack):
    c, maker = env
    mgr, rt = fake_stack
    ha, d = await register(c, "Acme", "a@acme.io")
    root = await root_headers(c, maker)
    await c.post(f"/api/v1/platform/organizations/{d['organization_id']}/legacy-cameras/cam1", headers=root)
    cid = (await c.get("/api/v1/cameras", headers=ha)).json()["items"][0]["id"]
    assert (await c.delete(f"/api/v1/cameras/{cid}", headers=ha)).status_code == 204
    assert "cam1" in mgr.cams and mgr.cams["cam1"].state == State.LIVE                # original camera untouched
    # can be linked again afterwards
    assert (await c.post(f"/api/v1/platform/organizations/{d['organization_id']}/legacy-cameras/cam1", headers=root)).status_code == 201


class FakeDetector:
    status = "running on GPU"

    def __init__(self):
        self.on = set()

    def is_enabled(self, k): return k in self.on
    def add_listener(self, cb): pass
    def remove_listener(self, cb): pass


async def test_engine_maps_legacy_detector_key_to_the_platform_camera(env, fake_stack):
    c, maker = env
    mgr, rt = fake_stack
    ha, d = await register(c, "Acme", "a@acme.io")
    root = await root_headers(c, maker)
    org = uuid.UUID(d["organization_id"])
    await c.post(f"/api/v1/platform/organizations/{org}/legacy-cameras/cam1", headers=root)
    async with maker() as s:
        cam = (await s.execute(select(CameraRegistry))).scalar_one()
        ws = Workstation(organization_id=org, name="Desk", camera_id=cam.id)
        s.add(ws)
        await s.flush()
        s.add(Seat(organization_id=org, workstation_id=ws.id, label="A1", roi_x1=.1, roi_y1=.1, roi_x2=.5, roi_y2=.9))
        await s.commit()
        key = str(cam.id)
    rt.apply_bridge(cam.id, "cam1")
    det = FakeDetector()
    eng = OccupancyEngine(maker, rt, det)
    await eng.reload()
    assert eng.alias == {"cam1": key} and eng.cams[key].detect_key == "cam1"
    cc = eng.cams[key]
    assert eng.camera_reason(cc) == "detection_off"                  # legacy detection not enabled yet -> never trusted
    rt.set_detection(cam.id, True)                                   # goes to DETECTOR('cam1'), not a new frame grabber
    from app.services.detector import DETECTOR
    assert DETECTOR.is_enabled("cam1") is True
    DETECTOR.set_enabled("cam1", False)                              # restore the original state
    det.on.add("cam1")
    assert eng.camera_reason(cc) == "ok"
    mgr.cams["cam1"].state = State.OFFLINE
    assert eng.camera_reason(cc) == "camera_offline"
    # a result arriving under the legacy key is routed to the platform camera's seats
    import asyncio
    eng._loop = asyncio.get_running_loop()
    eng._on_result("cam1", [], 1.0, b"x")
    await asyncio.sleep(0)
    assert key in eng._inbox
