from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .api.routes import router
from .camera_manager import CameraManager
from .config import BACKEND_DIR, Settings, load_cameras
from .logging_setup import setup_logging
from .services.detector import DETECTOR
from .services.mediamtx import MediaMTX

settings = Settings()
setup_logging(settings.log_level, BACKEND_DIR.parent / "logs")
log = logging.getLogger("app")
DIST = BACKEND_DIR.parent / "frontend" / "dist"


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:  # Phase 9: validate configuration FIRST (before any camera/DB work); production refuses to start on errors
        from .core.envcheck import enforce
        enforce()
    except RuntimeError:
        raise
    except Exception:  # pragma: no cover
        log.exception("Configuration check failed to run")
    mtx = MediaMTX(settings.mediamtx_api)
    cams = load_cameras(settings.cameras_file)
    manager = CameraManager(cams, settings, mtx)
    app.state.manager = manager
    DETECTOR.start()
    manager.start()
    saas_rt = None
    try:  # Phase 4: DB-backed cameras run beside (never instead of) the cameras.yaml manager
        from .camera_integration.runtime import MediaMTXEx, SaasCameraRuntime
        from .core.database import AsyncSessionLocal
        saas_rt = SaasCameraRuntime(MediaMTXEx(settings.mediamtx_api), AsyncSessionLocal, settings.rtsp_port)
        app.state.saas_runtime = saas_rt
        saas_rt.manager = manager          # lets bridged platform cameras mirror the original cameras.yaml cameras
        saas_rt.start()
    except Exception:  # pragma: no cover
        log.exception("SaaS camera runtime not started")
    occ = None
    if saas_rt is not None:
        try:  # Phase 5: seat-occupancy engine consumes the existing detector's results (additive; DB failures are contained)
            from .occupancy.engine import OccupancyEngine
            occ = OccupancyEngine(AsyncSessionLocal, saas_rt)
            app.state.occupancy_engine = occ
            await occ.start()
        except Exception:  # pragma: no cover
            log.exception("Occupancy engine not started")
            occ = None
    disp = None
    try:  # Phase 6C: e-mail outbox dispatcher (idle when SMTP is not configured)
        from .core.database import AsyncSessionLocal as _Session
        from .notifications.dispatcher import Dispatcher
        disp = Dispatcher(_Session)
        disp.start()
        from .notifications.alerts import AlertEvaluator
        evaluator = AlertEvaluator(_Session)
        evaluator.start()
        app.state.alert_evaluator = evaluator
    except Exception:  # pragma: no cover
        log.exception("Notification dispatcher not started")
    log.info("Started with %d camera(s): %s", len(cams), ", ".join(c.id for c in cams))
    yield
    if disp is not None:
        await disp.stop()
        await app.state.alert_evaluator.stop()
    if occ is not None:
        await occ.stop()
    if saas_rt is not None:
        await saas_rt.stop()
        await saas_rt.mtx.close()
    await manager.stop()
    await mtx.close()


app = FastAPI(title="CCTV Stream", lifespan=lifespan)
from .core.observability import RequestContextMiddleware  # noqa: E402
app.add_middleware(RequestContextMiddleware)
app.include_router(router)

try:  # SaaS API is additive; the original CCTV app must keep working if its DB deps are absent
    from .api.v1.router import api_v1
    app.include_router(api_v1)
except Exception:  # pragma: no cover
    log.exception("SaaS v1 API not loaded")

if DIST.is_dir():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    async def spa(path: str):
        f = (DIST / path).resolve()
        if path and f.is_file() and DIST in f.parents:
            return FileResponse(f)
        return FileResponse(DIST / "index.html")
