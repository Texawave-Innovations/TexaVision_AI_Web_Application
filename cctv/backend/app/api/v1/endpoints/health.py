from __future__ import annotations

from fastapi import APIRouter, Request, Response
from sqlalchemy import text

from ....core.database import check_db_connection
from ....core.deps import DbSession
from ....notifications import mailer
from ....schemas.common import DbHealth

router = APIRouter(tags=["health"])


@router.get("/health/db", response_model=DbHealth)
async def db_health(response: Response):
    result = await check_db_connection()
    if result["status"] != "ok":
        response.status_code = 503
        result["database"] = "unavailable"  # never leak driver errors / DSNs to clients
    return result


@router.get("/health/live")
async def live():
    """Liveness: the process is up and serving requests. Does not touch any dependency."""
    return {"status": "ok"}


@router.get("/health/ready")
async def ready(request: Request, response: Response, db: DbSession):
    """Readiness: database reachable AND the schema is at the migration head. Reports background workers and whether e-mail
    is configured, without exposing any setting value. 503 when not ready (for load balancers / orchestrators)."""
    checks: dict[str, str] = {}
    try:
        await db.execute(text("SELECT 1"))
        checks["database"] = "ok"
        try:
            current = (await db.execute(text("SELECT version_num FROM alembic_version"))).scalar_one_or_none()
            from alembic.config import Config
            from alembic.script import ScriptDirectory
            from ....config import BACKEND_DIR
            cfg = Config(str(BACKEND_DIR / "alembic.ini"))
            cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
            head = ScriptDirectory.from_config(cfg).get_current_head()
            checks["migrations"] = "ok" if current == head else "outdated"
        except Exception:
            await db.rollback()
            checks["migrations"] = "unknown"
    except Exception:
        checks["database"] = "unavailable"
        checks["migrations"] = "unknown"
    st = request.app.state
    checks["occupancy_engine"] = "running" if getattr(st, "occupancy_engine", None) is not None else "stopped"
    checks["alert_evaluator"] = "running" if getattr(st, "alert_evaluator", None) is not None else "stopped"
    checks["email"] = "configured" if mailer.load_config() is not None else "not_configured"
    ok = checks["database"] == "ok" and checks["migrations"] in ("ok", "unknown")
    if not ok:
        response.status_code = 503
    return {"status": "ready" if ok else "not_ready", "checks": checks}
