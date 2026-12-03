"""Phase 5 occupancy API tests (SQLite + stub runtime/engine): RBAC, validation, tenancy, history, snapshots, policy."""
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.main import app
from app.models import CameraRegistry, Employee, Notification, OccupancyEvent, Organization
from app.models.occupancy import EventType

from .test_phase3_api import env, make_user, register  # noqa: F401  (env is a fixture)

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
ROI = {"x1": 0.1, "y1": 0.1, "x2": 0.5, "y2": 0.8}


class StubRuntime:
    def __init__(self): self.calls = []
    def set_detection(self, cid, on): self.calls.append((cid, on))
    def info(self, cid): return {"state": "LIVE"}


class StubEngine:
    started = True

    def __init__(self, snapshot_dir):
        self.snapshot_dir, self.reloads = snapshot_dir, 0

    def request_reload(self): self.reloads += 1
    def live_state(self, org_id): return [{"seat_id": "x", "status": "empty", "org": str(org_id)}]


@pytest.fixture(autouse=True)
def stubs(tmp_path):
    rt, eng = StubRuntime(), StubEngine(tmp_path)
    app.state.saas_runtime, app.state.occupancy_engine = rt, eng
    yield rt, eng
    del app.state.saas_runtime, app.state.occupancy_engine


async def org_of(maker, slug_part):
    async with maker() as s:
        return (await s.execute(select(Organization).where(Organization.name == slug_part))).scalar_one().id


async def add_camera(maker, org_id, name="cam"):
    async with maker() as s:
        cam = CameraRegistry(organization_id=org_id, name=name, host="h.example.com")
        s.add(cam)
        await s.commit()
        return cam.id


async def setup(c, maker, name="Acme", email="a@acme.io"):
    h, _ = await register(c, name, email)
    org = await org_of(maker, name)
    cam = await add_camera(maker, org)
    ws = (await c.post("/api/v1/workstations", headers=h, json={"name": "Row 1", "camera_id": str(cam)})).json()
    return h, org, cam, ws


async def test_rbac_viewer_reads_but_cannot_manage(env):
    c, maker = env
    admin, org, cam, ws = await setup(c, maker)
    viewer = await make_user(c, admin, "v@acme.io", "viewer")
    manager = await make_user(c, admin, "m@acme.io", "manager")
    employee = await make_user(c, admin, "e@acme.io", "employee")
    assert (await c.get("/api/v1/workstations", headers=viewer)).status_code == 200
    assert (await c.get("/api/v1/occupancy/live", headers=viewer)).status_code == 200
    assert (await c.post("/api/v1/seats", headers=viewer, json={"workstation_id": ws["id"], "label": "x"})).status_code == 403
    assert (await c.put("/api/v1/occupancy/policy", headers=viewer, json={})).status_code == 403
    assert (await c.get("/api/v1/seats", headers=employee)).status_code == 403
    assert (await c.post("/api/v1/seats", headers=manager, json={"workstation_id": ws["id"], "label": "M1"})).status_code == 201
    assert (await c.get("/api/v1/seats")).status_code == 401


@pytest.mark.parametrize("roi", [{"x1": 0.5, "y1": 0.1, "x2": 0.2, "y2": 0.8}, {"x1": -0.1, "y1": 0, "x2": 0.5, "y2": 1},
                                 {"x1": 0.1, "y1": 0.1, "x2": 1.5, "y2": 0.9}, {"x1": 0.1, "y1": 0.1, "x2": 0.105, "y2": 0.9}])
async def test_invalid_regions_are_rejected(env, roi):
    c, maker = env
    h, _, _, ws = await setup(c, maker)
    r = await c.post("/api/v1/seats", headers=h, json={"workstation_id": ws["id"], "label": "A1", "roi": roi})
    assert r.status_code == 422


async def test_create_seat_with_region_enables_detection_and_reloads_engine(env, stubs):
    c, maker = env
    rt, eng = stubs
    h, org, cam, ws = await setup(c, maker)
    r = await c.post("/api/v1/seats", headers=h, json={"workstation_id": ws["id"], "label": "A1", "roi": ROI})
    assert r.status_code == 201 and r.json()["roi"] == ROI and r.json()["current_status"] == "unknown"
    assert (cam, True) in rt.calls and eng.reloads >= 2
    async with maker() as s:
        assert (await s.get(CameraRegistry, cam)).ai_detection_enabled is True
    # clear the region (explicit null): seat stays but is no longer monitored
    sid = r.json()["id"]
    r2 = await c.patch(f"/api/v1/seats/{sid}", headers=h, json={"roi": None})
    assert r2.status_code == 200 and r2.json()["roi"] is None and r2.json()["label"] == "A1"
    r3 = await c.patch(f"/api/v1/seats/{sid}", headers=h, json={"label": "A1b"})
    assert r3.json()["label"] == "A1b" and r3.json()["roi"] is None   # untouched fields are preserved
    assert (await c.delete(f"/api/v1/seats/{sid}", headers=h)).status_code == 204


async def test_tenant_isolation_for_workstations_seats_events_and_references(env, tmp_path):
    c, maker = env
    ha, org_a, cam_a, ws_a = await setup(c, maker, "Acme", "a@acme.io")
    hb, org_b, cam_b, ws_b = await setup(c, maker, "Beta", "b@beta.io")
    seat_a = (await c.post("/api/v1/seats", headers=ha, json={"workstation_id": ws_a["id"], "label": "A1", "roi": ROI})).json()
    async with maker() as s:
        emp = Employee(organization_id=org_a, employee_code="E1", full_name="Ann")
        ev = OccupancyEvent(seat_id=uuid.UUID(seat_a["id"]), organization_id=org_a, event_type=EventType.SEAT_EMPTY_START,
                            started_at=NOW, confirmed_at=NOW, is_open=True, snapshot_path=f"{org_a}/x.jpg")
        s.add_all([emp, ev])
        await s.commit()
        emp_id, ev_id = emp.id, ev.id
    # org B cannot see / change / delete org A objects (404, never 403: existence is not revealed)
    for method, url, kw in (("get", f"/api/v1/occupancy/events/{ev_id}", {}), ("get", f"/api/v1/occupancy/events/{ev_id}/snapshot", {}),
                            ("patch", f"/api/v1/seats/{seat_a['id']}", {"json": {"label": "hack"}}),
                            ("delete", f"/api/v1/seats/{seat_a['id']}", {}),
                            ("patch", f"/api/v1/workstations/{ws_a['id']}", {"json": {"name": "hack"}}),
                            ("delete", f"/api/v1/workstations/{ws_a['id']}", {})):
        assert (await getattr(c, method)(url, headers=hb, **kw)).status_code == 404, url
    assert (await c.post("/api/v1/seats", headers=hb, json={"workstation_id": ws_a["id"], "label": "x"})).status_code == 404
    assert (await c.get("/api/v1/seats", headers=hb)).json()["total"] == 0
    assert (await c.get("/api/v1/occupancy/events", headers=hb)).json()["total"] == 0
    assert (await c.get("/api/v1/occupancy/events", headers=ha)).json()["total"] == 1
    # org B cannot attach org A's camera or employee
    assert (await c.post("/api/v1/workstations", headers=hb, json={"name": "x", "camera_id": str(cam_a)})).status_code == 422
    seat_b = (await c.post("/api/v1/seats", headers=hb, json={"workstation_id": ws_b["id"], "label": "B1"})).json()
    assert (await c.patch(f"/api/v1/seats/{seat_b['id']}", headers=hb, json={"assigned_employee_id": str(emp_id)})).status_code == 422
    # live state is filtered by organization
    assert str(org_b) in (await c.get("/api/v1/occupancy/live", headers=hb)).text


async def test_events_filters_pagination_and_snapshot_serving_with_traversal_guard(env, stubs, tmp_path):
    c, maker = env
    h, org, cam, ws = await setup(c, maker)
    seat = (await c.post("/api/v1/seats", headers=h, json={"workstation_id": ws["id"], "label": "A1", "roi": ROI})).json()
    sid = uuid.UUID(seat["id"])
    (tmp_path / str(org)).mkdir()
    (tmp_path / str(org) / "ok.jpg").write_bytes(b"\xff\xd8jpeg")
    (tmp_path.parent / "secret.txt").write_text("secret")
    async with maker() as s:
        evs = []
        for i in range(5):
            evs.append(OccupancyEvent(seat_id=sid, organization_id=org, camera_id=cam, event_type=EventType.SEAT_EMPTY_START,
                                      started_at=NOW + timedelta(hours=i), confirmed_at=NOW + timedelta(hours=i, seconds=5),
                                      ended_at=None if i == 4 else NOW + timedelta(hours=i, minutes=3), is_open=(i == 4),
                                      duration_seconds=None if i == 4 else 175, end_reason=None if i == 4 else "returned",
                                      snapshot_path=f"{org}/ok.jpg" if i == 0 else ("../secret.txt" if i == 1 else None)))
        s.add_all(evs)
        await s.commit()
        ids = [e.id for e in evs]
    page = (await c.get("/api/v1/occupancy/events?limit=2&offset=1", headers=h)).json()
    assert page["total"] == 5 and len(page["items"]) == 2 and page["items"][0]["seat_label"] == "A1"
    assert page["items"][0]["workstation_name"] == "Row 1"
    assert [e["is_open"] for e in (await c.get("/api/v1/occupancy/events?is_open=true", headers=h)).json()["items"]] == [True]
    since = (NOW + timedelta(hours=3)).isoformat().replace("+00:00", "Z")
    assert (await c.get("/api/v1/occupancy/events", headers=h, params={"since": since})).json()["total"] == 2
    ok = await c.get(f"/api/v1/occupancy/events/{ids[0]}/snapshot", headers=h)
    assert ok.status_code == 200 and ok.headers["content-type"] == "image/jpeg" and ok.content == b"\xff\xd8jpeg"
    assert (await c.get(f"/api/v1/occupancy/events/{ids[1]}/snapshot", headers=h)).status_code == 404   # path traversal
    assert (await c.get(f"/api/v1/occupancy/events/{ids[2]}/snapshot", headers=h)).status_code == 404   # no snapshot


async def test_policy_defaults_update_and_validation(env, stubs):
    c, maker = env
    _, eng = stubs
    h, *_ = await setup(c, maker)
    d = (await c.get("/api/v1/occupancy/policy", headers=h)).json()
    assert d["confirm_seconds"] == 5.0 and d["notify_roles"] == "company_admin,manager"
    n = eng.reloads
    r = await c.put("/api/v1/occupancy/policy", headers=h, json={**d, "confirm_seconds": 8, "notify_roles": "viewer,manager"})
    assert r.status_code == 200 and (await c.get("/api/v1/occupancy/policy", headers=h)).json()["confirm_seconds"] == 8.0
    assert eng.reloads == n + 1
    for bad in ({"confirm_seconds": 0.2}, {"pending_grace_seconds": 9, "stale_seconds": 3}, {"notify_roles": "super_admin"},
                {"min_conf_empty": 0}):
        assert (await c.put("/api/v1/occupancy/policy", headers=h, json={**d, **bad})).status_code == 422, bad
