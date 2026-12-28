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


def get_service_state() -> str:
    """Return explicit service state: ACTIVE, PAUSED, or STOPPED."""
    enabled = is_service_enabled()
    if enabled:
        return "ACTIVE"
    raw_state = str(_read_setting("service_state", "PAUSED") or "PAUSED").strip().upper()
    return raw_state if raw_state in ("PAUSED", "STOPPED") else "PAUSED"


def get_service_status() -> dict[str, Any]:
    enabled = is_service_enabled()
    state = get_service_state()
    reason = "" if enabled else (get_service_disabled_reason() or ("Stopped by Admin" if state == "STOPPED" else "Paused by Admin"))
    return {
        "service_enabled": enabled,
        "service_disabled_reason": reason,
        "service_state": state,
        "status": state,
        "updated_at": iso_utc_now(),
    }


def set_service_enabled(
    enabled: bool,
    *,
    reason: str = "",
    state: str | None = None,
    actor_user_id: int | None = None,
    actor_username: str = "admin",
) -> dict[str, Any]:
    """Enable, pause, or stop the entire EdgeGate runtime cleanly without uninstalling."""
    target_state = "ACTIVE" if enabled else (state if state in ("PAUSED", "STOPPED") else "PAUSED")
    default_reason = "" if enabled else ("Stopped by Admin" if target_state == "STOPPED" else "Paused by Admin")
    cleaned_reason = (reason or default_reason).strip() if not enabled else ""
    audit_action = (
        "SERVICE_STARTED"
        if enabled
        else ("SERVICE_STOPPED" if target_state == "STOPPED" else "SERVICE_PAUSED")
    )
    with _LOCK:
        _write_setting("service_enabled", bool(enabled))
        _write_setting("service_state", target_state)
        _write_setting("service_disabled_reason", cleaned_reason)

        with SessionLocal() as db:
            db.add(
                AuditLog(
                    user_id=actor_user_id,
                    username=actor_username,
                    action=audit_action,
                    details=f"state={target_state} reason='{cleaned_reason or 'Active'}'",
                )
            )
            db.commit()

    from app.services.camera_manager import camera_manager

    if enabled:
        camera_manager.start_all()
        trace_logger.log(
            "SERVICE",
            f"{audit_action} by '{actor_username}' (all active cameras running)",
        )
    else:
        camera_manager.stop_all()
        trace_logger.log(
            "SERVICE",
            f"{audit_action} by '{actor_username}' reason='{cleaned_reason}' "
            "(all camera workers & relays halted)",
            level="WARN",
        )

    payload = get_service_status()
    ws_hub.broadcast_threadsafe("service_status", payload)
    return payload
