import httpx
import pytest

from app.main import app


@pytest.fixture
def transport():
    return httpx.ASGITransport(app=app)


async def test_db_health_degrades_without_leaking(transport, monkeypatch):
    async def fake():
        return {"status": "error", "database": "password authentication failed for user secret"}
    monkeypatch.setattr("app.api.v1.endpoints.health.check_db_connection", fake)
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
        r = await c.get("/api/v1/health/db")
    assert r.status_code == 503 and "secret" not in r.text


async def test_db_health_ok(transport, monkeypatch):
    async def fake():
        return {"status": "ok", "database": "connected"}
    monkeypatch.setattr("app.api.v1.endpoints.health.check_db_connection", fake)
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
        r = await c.get("/api/v1/health/db")
    assert r.status_code == 200 and r.json()["status"] == "ok"


def test_existing_routes_still_registered():
    paths = set(app.openapi()["paths"])
    for p in ("/api/health", "/api/cameras", "/api/cameras/{cam_id}", "/api/cameras/{cam_id}/detections",
              "/api/cameras/{cam_id}/detection", "/api/cameras/{cam_id}/reconnect", "/api/cameras/{cam_id}/stream"):
        assert p in paths
