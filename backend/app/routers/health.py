"""Health, system network, COM port discovery, and master service pause/resume endpoints."""

from __future__ import annotations

from typing import Literal, Optional

import psutil
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.config import LOGS_DIR, get_lan_ip, settings
from app.database import get_db, get_sqlite_journal_mode
from app.models import User
from app.security import get_current_user
from app.services.auto_discovery import auto_discover_all
from app.services.barrier_controller import DEFAULT_NON_CLASH_COM_PORT
from app.services.camera_manager import camera_manager
from app.services.maintenance_scheduler import maintenance_scheduler
from app.services.plate_recognizer import plate_recognizer
from app.services.retention_manager import retention_manager
from app.services.service_control import (
    get_service_disabled_reason,
    get_service_status,
    is_service_enabled,
    set_service_enabled,
)
from app.services.trace_logger import trace_logger


router = APIRouter(tags=["Health"])


class ServiceToggleRequest(BaseModel):
    enabled: Optional[bool] = None
    action: Optional[Literal["start", "stop", "pause", "resume"]] = None
    reason: Optional[str] = Field(default="", max_length=200)


def _build_health_payload(db: Session) -> dict:
    journal_mode = get_sqlite_journal_mode(db)
    user_count = db.query(User).count()
    mem = psutil.virtual_memory()
    svc_enabled = is_service_enabled()
    return {
        "status": "ok",
        "app": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "build_date": settings.BUILD_DATE,
        "port": settings.PORT,
        "service_enabled": svc_enabled,
        "service_disabled_reason": "" if svc_enabled else get_service_disabled_reason(),
        "database": "sqlite",
        "journal_mode": journal_mode,
        "wal_active": journal_mode == "wal",
        "needs_setup": user_count == 0,
        "ocr_ready": plate_recognizer.is_ready,
        "edge_offline_ready": True,
        "cpu_percent": psutil.cpu_percent(interval=None),
        "memory_percent": mem.percent,
    }


@router.get("/health")
def health_check(db: Session = Depends(get_db)) -> dict:
    """Verify service availability and SQLite WAL mode."""
    return _build_health_payload(db)


@router.get("/api/health")
def api_health_check(db: Session = Depends(get_db)) -> dict:
    """API-prefixed health endpoint."""
    return _build_health_payload(db)


@router.get("/api/system/network", dependencies=[Depends(get_current_user)])
def get_system_network_info() -> dict:
    """Return active Edge server port, LAN IP URL, service status, and trace log paths."""
    lan_ip = get_lan_ip()
    trace_info = trace_logger.get_info()
    svc = get_service_status()
    return {
        "port": settings.PORT,
        "lan_ip": lan_ip,
        "local_url": f"http://{lan_ip}:{settings.PORT}",
        "loopback_url": f"http://127.0.0.1:{settings.PORT}",
        "logs_dir": str(LOGS_DIR.resolve()),
        "trace_log_file": trace_info["log_file"],
        "camera_check_interval_minutes": round(
            camera_manager.get_check_interval_seconds() / 60, 1
        ),
        "last_camera_check_at": camera_manager.get_last_check_run_at(),
        "maintenance": maintenance_scheduler.get_status(),
        **svc,
    }


@router.post("/api/system/restart")
def trigger_fresh_restart(current_user: User = Depends(get_current_user)) -> dict:
    """Clear caches and perform a fresh service restart immediately."""
    return maintenance_scheduler.perform_fresh_restart(
        reason="MANUAL_ADMIN_RESTART",
        actor_username=current_user.username,
        actor_user_id=current_user.id,
    )


@router.get("/api/system/runtime", dependencies=[Depends(get_current_user)])
def get_system_runtime_status() -> dict:
    """Return service start/pause/stop state, uptime, last restarted, and last cache-cleared timestamps."""
    return {
        "port": settings.PORT,
        "lan_ip": get_lan_ip(),
        "version": settings.APP_VERSION,
        "build_date": settings.BUILD_DATE,
        **get_service_status(),
        **maintenance_scheduler.get_status(),
    }


@router.get("/api/system/service", dependencies=[Depends(get_current_user)])
def read_service_status() -> dict:
    """Return current Master EdgeGate Service active/paused/stopped state."""
    return get_service_status()


@router.post("/api/system/service/toggle")
def toggle_service_status(
    payload: Optional[ServiceToggleRequest] = None,
    current_user: User = Depends(get_current_user),
) -> dict:
    """Start, Stop, Pause, or Resume the entire EdgeGate service in 1 click without uninstalling."""
    req = payload or ServiceToggleRequest()
    if req.action in ("start", "resume"):
        target = True
        state = "ACTIVE"
    elif req.action == "stop":
        target = False
        state = "STOPPED"
    elif req.action == "pause":
        target = False
        state = "PAUSED"
    else:
        target = (not is_service_enabled()) if req.enabled is None else bool(req.enabled)
        state = "ACTIVE" if target else "PAUSED"
    return set_service_enabled(
        target,
        state=state,
        reason=req.reason or "",
        actor_user_id=current_user.id,
        actor_username=current_user.username,
    )


@router.post("/api/system/cache/clear")
def clear_system_caches(current_user: User = Depends(get_current_user)) -> dict:
    """Clear backend memory/frame caches immediately and record last_cache_cleared_at."""
    return maintenance_scheduler.clear_caches_now(
        actor_username=current_user.username,
        actor_user_id=current_user.id,
    )


@router.get("/api/system/ports", dependencies=[Depends(get_current_user)])
def list_available_serial_ports() -> dict:
    """Discover physical USB/COM serial ports on this PC and return non-default defaults."""
    ports: list[dict[str, str]] = []
    try:
        from serial.tools import list_ports  # type: ignore

        for p in list_ports.comports():
            ports.append(
                {
                    "device": str(p.device),
                    "description": str(p.description or ""),
                    "hwid": str(p.hwid or ""),
                }
            )
    except Exception:
        pass
    return {
        "serial_ports": ports,
        "recommended_server_port": settings.PORT,
        "recommended_usb_port": ports[0]["device"] if ports else "",
        "recommended_http_relay_example": "http://192.168.1.241:1880/relay/edgegate?turn=on",
    }


@router.get("/api/system/auto-discover", dependencies=[Depends(get_current_user)])
def run_hardware_auto_discovery(
    include_webcams: bool = False,
    include_lan: bool = True,
) -> dict:
    """Automatically scan USB relays, webcams, and LAN cameras/relays for zero-tech setup."""
    return auto_discover_all(include_webcams=include_webcams, include_lan=include_lan)


@router.get("/api/system/retention", dependencies=[Depends(get_current_user)])
def get_retention_status() -> dict:
    """Return rolling FIFO auto-purge status (30-day default) and snapshot storage footprint."""
    return retention_manager.get_status()


@router.post("/api/system/retention/purge", dependencies=[Depends(get_current_user)])
def trigger_retention_purge(days: Optional[int] = None) -> dict:
    """Run FIFO retention purge immediately (defaults to configured retention_days)."""
    return retention_manager.purge_expired(days=days)
