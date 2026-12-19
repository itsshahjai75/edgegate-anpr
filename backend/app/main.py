"""FastAPI entrypoint for the Internet-Proof Autonomous ANPR & Barrier System."""

from __future__ import annotations

import asyncio
import os
import sys
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.config import BASE_DIR, LOGS_DIR, ensure_directories, get_lan_ip, settings
from app.database import Base, engine, ensure_schema_migrations
from app.routers import (
    analysis,
    auth,
    barrier,
    bulk_vehicles,
    cameras,
    companies,
    health,
    license as license_router,
    resident_app,
    residents,
    scans,
    settings as settings_router,
    stream,
    test_lab,
    tunnel,
    vehicles,
    ws,
)
from app.services.alert_dispatcher import alert_dispatcher
from app.services.camera_manager import camera_manager
from app.services.plate_recognizer import plate_recognizer
from app.services.retention_manager import retention_manager
from app.services.trace_logger import trace_logger
from app.services.tunnel_manager import tunnel_manager
from app.services.ws_hub import ws_hub


def resolve_web_dist_dir() -> Path | None:
    """Locate built React static bundle for single-port serving & Desktop packaging."""
    candidates = []
    env_dir = os.getenv("ANPR_WEB_DIST_DIR", "").strip()
    if env_dir:
        candidates.append(Path(env_dir))
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "web_dist")
    candidates.append(BASE_DIR.parent / "web" / "dist")
    candidates.append(BASE_DIR / "web_dist")
    for path in candidates:
        if (path / "index.html").is_file():
            return path
    return None


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize SQLite WAL DB, migrations, 90d retention, camera threads, and optional tunnel."""
    ensure_directories()
    Base.metadata.create_all(bind=engine)
    ensure_schema_migrations()
    lan_ip = get_lan_ip()
    trace_logger.log(
        "SYSTEM",
        f"EdgeGate ANPR starting | port={settings.PORT} lan_url=http://{lan_ip}:{settings.PORT} "
        f"logs_dir={LOGS_DIR.resolve()}",
    )
    ws_hub.set_event_loop(asyncio.get_running_loop())
    threading.Thread(target=plate_recognizer.warmup, name="ocr-warmup", daemon=True).start()
    retention_manager.start()
    camera_manager.start_all()
    camera_manager.start_health_monitor()
    alert_dispatcher.start()
    tunnel_manager.start_if_enabled()
    try:
        yield
    finally:
        tunnel_manager.stop()
        camera_manager.stop_health_monitor()
        camera_manager.stop_all()
        retention_manager.stop()
        alert_dispatcher.stop()
        trace_logger.log("SYSTEM", "EdgeGate ANPR shutdown complete")


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"],
)

app.include_router(health.router)
app.include_router(auth.router, prefix="/api/auth")
app.include_router(auth.router, prefix="/auth", include_in_schema=False)
app.include_router(residents.router)
app.include_router(resident_app.router)
app.include_router(bulk_vehicles.router)
app.include_router(vehicles.router)
app.include_router(companies.router)
app.include_router(cameras.router)
app.include_router(stream.router)
app.include_router(barrier.router)
app.include_router(scans.router)
app.include_router(analysis.router)
app.include_router(test_lab.router)
app.include_router(settings_router.router)
app.include_router(license_router.router)
app.include_router(tunnel.router)
app.include_router(ws.router)

WEB_DIST_DIR = resolve_web_dist_dir()
if WEB_DIST_DIR is not None:
    assets_dir = WEB_DIST_DIR / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=assets_dir), name="web-assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def serve_spa(full_path: str):
        if full_path.startswith(("api/", "auth/", "ws/", "docs", "openapi.json")):
            raise HTTPException(status_code=404, detail="Not found")
        candidate = (WEB_DIST_DIR / full_path).resolve()
        if (
            full_path
            and str(candidate).startswith(str(WEB_DIST_DIR.resolve()))
            and candidate.is_file()
        ):
            return FileResponse(candidate)
        return FileResponse(WEB_DIST_DIR / "index.html")
