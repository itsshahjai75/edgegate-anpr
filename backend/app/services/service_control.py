"""Master EdgeGate Service Enable/Disable state (for non-clash standby, demo stop, or billing lock)."""

from __future__ import annotations

import json
import threading
from typing import Any

from app.database import SessionLocal
from app.models import AuditLog, SystemSetting
from app.services.trace_logger import trace_logger
from app.services.ws_hub import iso_utc_now, ws_hub


_LOCK = threading.Lock()


def _read_setting(key: str, default: Any) -> Any:
    try:
        with SessionLocal() as db:
            row = db.query(SystemSetting).filter(SystemSetting.key == key).first()
            if row is not None:
                try:
                    return json.loads(row.value)
                except json.JSONDecodeError:
                    return row.value
    except Exception:
        pass
    return default


def _write_setting(key: str, value: Any) -> None:
    serialized = json.dumps(value)
    with SessionLocal() as db:
        row = db.query(SystemSetting).filter(SystemSetting.key == key).first()
        if row:
            row.value = serialized
        else:
            db.add(SystemSetting(key=key, value=serialized))
        db.commit()


def is_service_enabled() -> bool:
    """Return True when EdgeGate AI, camera scanning, and relay triggers are active."""
    val = _read_setting("service_enabled", True)
    if isinstance(val, str):
        return val.strip().lower() not in ("false", "0", "no", "off")
    return bool(val)


def get_service_disabled_reason() -> str:
    return str(_read_setting("service_disabled_reason", "") or "").strip()


def get_service_status() -> dict[str, Any]:
    enabled = is_service_enabled()
    reason = "" if enabled else (get_service_disabled_reason() or "Paused by Admin")
    return {
        "service_enabled": enabled,
        "service_disabled_reason": reason,
        "status": "ACTIVE" if enabled else "PAUSED",
        "updated_at": iso_utc_now(),
    }


def set_service_enabled(
    enabled: bool,
    *,
    reason: str = "",
    actor_user_id: int | None = None,
    actor_username: str = "admin",
) -> dict[str, Any]:
    """Enable or pause the entire EdgeGate runtime cleanly without uninstalling."""
    cleaned_reason = (reason or "").strip() if not enabled else ""
    with _LOCK:
        _write_setting("service_enabled", bool(enabled))
        _write_setting("service_disabled_reason", cleaned_reason)

        with SessionLocal() as db:
            db.add(
                AuditLog(
                    user_id=actor_user_id,
                    username=actor_username,
                    action="SERVICE_RESUMED" if enabled else "SERVICE_PAUSED",
                    details=f"reason='{cleaned_reason or ('Active' if enabled else 'Paused by Admin')}'",
                )
            )
            db.commit()

    from app.services.camera_manager import camera_manager

    if enabled:
        camera_manager.start_all()
        trace_logger.log(
            "SERVICE",
            f"SERVICE_RESUMED by '{actor_username}' (all active cameras restarted)",
        )
    else:
        camera_manager.stop_all()
        trace_logger.log(
            "SERVICE",
            f"SERVICE_PAUSED by '{actor_username}' reason='{cleaned_reason or 'Admin Stop'}' "
            "(all camera workers & relays halted to avoid clashes)",
            level="WARN",
        )

    payload = get_service_status()
    ws_hub.broadcast_threadsafe("service_status", payload)
    return payload
