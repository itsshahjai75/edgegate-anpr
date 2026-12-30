"""FastAPI entrypoint for the Internet-Proof Autonomous ANPR & Barrier System."""

from __future__ import annotations

import asyncio
import logging
import os
import sys
import threading

for _noisy in ("httpx", "httpcore", "uvicorn.access", "sqlalchemy.engine"):
    logging.getLogger(_noisy).setLevel(logging.WARNING)
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.config import BASE_DIR, LOGS_DIR, ensure_directories, get_lan_ip, settings
from app.database import Base, SessionLocal, engine, ensure_schema_migrations
from app.models import AuditLog
from app.routers import (
    agent,
    analysis,
    auth,
    barrier,
    bulk_vehicles,
    cameras,
    companies,
    health,
    license as license_router,
    logs as logs_router,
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
from app.services.maintenance_scheduler import maintenance_scheduler
from app.services.plate_recognizer import plate_recognizer
from app.services.retention_manager import retention_manager
from app.services.service_control import is_service_enabled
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


def _boost_self_priority() -> str:
    """Elevate EdgeGate's own process priority safely without terminating other vendor services."""
    try:
        if os.name == "nt":
            import ctypes

            ABOVE_NORMAL_PRIORITY_CLASS = 0x00008000
            handle = ctypes.windll.kernel32.GetCurrentProcess()
            ok = ctypes.windll.kernel32.SetPriorityClass(handle, ABOVE_NORMAL_PRIORITY_CLASS)
            return "ABOVE_NORMAL" if ok else "DEFAULT"
        if hasattr(os, "nice"):
            os.nice(-5)
            return "NICE_-5"
    except Exception:
        pass
    return "DEFAULT"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize SQLite WAL DB, migrations, 90d retention, camera threads, and optional tunnel."""
    ensure_directories()
    prio = _boost_self_priority()
    Base.metadata.create_all(bind=engine)
    ensure_schema_migrations()
    try:
        import json as _json
        from app.database import SessionLocal
        from app.models import SystemSetting

        with SessionLocal() as _db:
            for _k, _v in (
                ("installed_version", settings.APP_VERSION),
                ("installed_build_date", settings.BUILD_DATE),
            ):
                _row = _db.query(SystemSetting).filter(SystemSetting.key == _k).first()
                _ser = _json.dumps(_v)
                if _row:
                    _row.value = _ser
                else:
                    _db.add(SystemSetting(key=_k, value=_ser))
            _db.commit()
    except Exception:
        pass
    lan_ip = get_lan_ip()
    trace_logger.log(
        "SYSTEM",
        f"EdgeGate ANPR v{settings.APP_VERSION} ({settings.BUILD_DATE}) starting | priority={prio} port={settings.PORT} "
        f"lan_url=http://{lan_ip}:{settings.PORT} logs_dir={LOGS_DIR.resolve()}",
    )
    ws_hub.set_event_loop(asyncio.get_running_loop())
    if is_service_enabled():
        threading.Thread(target=plate_recognizer.warmup, name="ocr-warmup", daemon=True).start()
    retention_manager.start()
    camera_manager.start_all()
    camera_manager.start_health_monitor()
    alert_dispatcher.start()
    maintenance_scheduler.start()
    tunnel_manager.start_if_enabled()
    try:
        yield
    finally:
        maintenance_scheduler.stop()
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
app.include_router(logs_router.router)
app.include_router(license_router.router)
app.include_router(tunnel.router)
app.include_router(agent.router)
app.include_router(ws.router)


@app.exception_handler(Exception)
async def global_unexpected_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Catch unexpected server faults cleanly, log them to trace/audit logs, and return human-readable JSON."""
    msg = f"Unexpected error processing {request.method} {request.url.path}: {exc}"
    trace_logger.log("SYSTEM_ERROR", msg, level="ERROR")
    try:
        with SessionLocal() as db:
            db.add(AuditLog(username="SYSTEM", action="SYSTEM_ERROR", details=msg[:500]))
            db.commit()
    except Exception:
        pass
    return JSONResponse(
        status_code=500,
        content={
            "detail": (
                "An unexpected error occurred on the local server. "
                "The incident was logged cleanly in System Logs; please retry or check your input."
            )
        },
    )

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
        return FileResponse(
            WEB_DIST_DIR / "index.html",
            headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
        )
