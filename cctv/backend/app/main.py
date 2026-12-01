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
    mtx = MediaMTX(settings.mediamtx_api)
    cams = load_cameras(settings.cameras_file)
    manager = CameraManager(cams, settings, mtx)
    app.state.manager = manager
    DETECTOR.start()
    manager.start()
    log.info("Started with %d camera(s): %s", len(cams), ", ".join(c.id for c in cams))
    yield
    await manager.stop()
    await mtx.close()


app = FastAPI(title="CCTV Stream", lifespan=lifespan)
app.include_router(router)

if DIST.is_dir():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    async def spa(path: str):
        f = (DIST / path).resolve()
        if path and f.is_file() and DIST in f.parents:
            return FileResponse(f)
        return FileResponse(DIST / "index.html")
