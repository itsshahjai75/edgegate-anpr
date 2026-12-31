"""Scheduled Fresh Restart & Cache Purge Service (default 1h; options: 1, 3, 6, 9, 12h)."""

from __future__ import annotations

import gc
import json
import logging
import os
import shutil
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from app.config import DATA_DIR
from app.database import SessionLocal, engine
from app.models import AuditLog, SystemSetting
from app.services.trace_logger import trace_logger
from app.services.ws_hub import iso_utc_now, ws_hub


logger = logging.getLogger(__name__)

DEFAULT_AUTO_RESTART_HOURS = 12
ALLOWED_RESTART_HOURS = (0, 1, 3, 6, 9, 12)
RESTART_EXIT_CODE = 42


def _read_ts_setting(key: str) -> Optional[str]:
    try:
        with SessionLocal() as db:
            row = db.query(SystemSetting).filter(SystemSetting.key == key).first()
            if row is not None:
                val = json.loads(row.value)
                return str(val) if val else None
    except Exception:
        pass
    return None


def _write_ts_setting(key: str, iso_ts: str) -> None:
    try:
        serialized = json.dumps(iso_ts)
        with SessionLocal() as db:
            row = db.query(SystemSetting).filter(SystemSetting.key == key).first()
            if row:
                row.value = serialized
            else:
                db.add(SystemSetting(key=key, value=serialized))
            db.commit()
    except Exception:
        pass


class MaintenanceScheduler:
    """Periodically flushes caches/memory and executes a clean service restart (1, 3, 6, 9, or 12 hours)."""

    def __init__(self) -> None:
        self._stop_event = threading.Event()
        self._reschedule_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        self._restarting = False
        self._started_at: str = iso_utc_now()
        self._started_mono: float = time.monotonic()
        self._last_restart_at: Optional[str] = None
        self._last_cache_cleared_at: Optional[str] = None
        self._next_restart_at: Optional[str] = None

    @staticmethod
    def get_restart_interval_hours() -> int:
        try:
            with SessionLocal() as db:
                row = (
                    db.query(SystemSetting)
                    .filter(SystemSetting.key == "auto_restart_hours")
                    .first()
                )
                if row is not None:
                    val = int(json.loads(row.value))
                    if val in ALLOWED_RESTART_HOURS:
                        return val
        except Exception:
            pass
        return DEFAULT_AUTO_RESTART_HOURS

    def start(self) -> None:
        self._started_at = iso_utc_now()
        self._started_mono = time.monotonic()
        self._last_restart_at = _read_ts_setting("last_restarted_at") or self._started_at
        self._last_cache_cleared_at = _read_ts_setting("last_cache_cleared_at") or self._started_at
        _write_ts_setting("last_restarted_at", self._started_at)
        if not _read_ts_setting("last_cache_cleared_at"):
            _write_ts_setting("last_cache_cleared_at", self._started_at)
        self._last_restart_at = self._started_at

        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._reschedule_event.clear()
        self._thread = threading.Thread(
            target=self._run_loop, name="maintenance-restart", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        self._reschedule_event.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None

    def notify_schedule_updated(self) -> None:
        """Wake scheduler loop immediately when admin changes auto_restart_hours."""
        self._reschedule_event.set()

    def _compute_next_iso(self, hours: int) -> Optional[str]:
        if hours <= 0:
            return None
        return (datetime.now(timezone.utc) + timedelta(hours=hours)).isoformat()

    def get_status(self) -> dict[str, Any]:
        hours = self.get_restart_interval_hours()
        last_restart = self._last_restart_at or _read_ts_setting("last_restarted_at") or self._started_at
        last_cache = self._last_cache_cleared_at or _read_ts_setting("last_cache_cleared_at")
        return {
            "started_at": self._started_at,
            "uptime_seconds": int(max(0.0, time.monotonic() - self._started_mono)),
            "auto_restart_hours": hours,
            "allowed_hours": [1, 3, 6, 9, 12],
            "last_restart_at": last_restart,
            "last_restarted_at": last_restart,
            "last_cache_cleared_at": last_cache,
            "next_restart_at": self._next_restart_at,
            "supervised": os.getenv("ANPR_SUPERVISED", "0") == "1",
        }

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            hours = self.get_restart_interval_hours()
            if hours <= 0:
                self._next_restart_at = None
                self._reschedule_event.wait(300.0)
                self._reschedule_event.clear()
                continue

            wait_seconds = float(hours) * 3600.0
            self._next_restart_at = self._compute_next_iso(hours)
            woken = self._reschedule_event.wait(timeout=wait_seconds)
            if self._stop_event.is_set():
                break
            if woken:
                self._reschedule_event.clear()
                continue
            try:
                self.perform_fresh_restart(
                    reason=f"SCHEDULED_{hours}H_FRESH_RESTART",
                    actor_username="SYSTEM",
                )
            except Exception as exc:
                logger.warning("Scheduled fresh restart encountered error: %s", exc)

    def _clear_runtime_caches(self) -> str:
        """Clear in-memory caches, motion history, temp scratch files, DB pool, and run GC."""
        from app.services.scan_processor import scan_processor
        from app.services.camera_manager import camera_manager

        scan_processor.clear_caches()
        for w in list(camera_manager._workers.values()):
            w._motion_detector.reset(w.camera_id)

        for cache_name in ("cache", "tmp", "web_cache"):
            cache_dir = DATA_DIR / cache_name
            if cache_dir.is_dir():
                shutil.rmtree(cache_dir, ignore_errors=True)

        try:
            engine.dispose()
        except Exception:
            pass
        gc.collect()

        ts = iso_utc_now()
        self._last_cache_cleared_at = ts
        _write_ts_setting("last_cache_cleared_at", ts)
        return ts

    def clear_caches_now(
        self,
        *,
        actor_username: str = "admin",
        actor_user_id: Optional[int] = None,
    ) -> dict[str, Any]:
        """Clear runtime and browser caches immediately without stopping cameras."""
        ts = self._clear_runtime_caches()
        trace_logger.log("CACHE", f"Runtime caches cleared by '{actor_username}'")
        try:
            with SessionLocal() as db:
                db.add(
                    AuditLog(
                        user_id=actor_user_id,
                        username=actor_username,
                        action="CACHE_CLEARED",
                        details="Cleared backend memory/frame caches and notified UI clients",
                    )
                )
                db.commit()
        except Exception:
            pass
        ws_hub.broadcast_threadsafe("cache_cleared", {"last_cache_cleared_at": ts})
        return {"status": "ok", "clear_cache": True, **self.get_status()}

    def perform_fresh_restart(
        self,
        *,
        reason: str = "MANUAL_FRESH_RESTART",
        actor_username: str = "admin",
        actor_user_id: Optional[int] = None,
    ) -> dict[str, Any]:
        """Notify UI to clear browser caches/cookies & hard-refresh, purge backend caches, and restart cleanly."""
        with self._lock:
            if self._restarting:
                return {"status": "already_restarting", **self.get_status()}
            self._restarting = True

        try:
            trace_logger.log(
                "MAINTENANCE",
                f"Fresh restart initiated by '{actor_username}' reason='{reason}'",
            )
            try:
                with SessionLocal() as db:
                    db.add(
                        AuditLog(
                            user_id=actor_user_id,
                            username=actor_username,
                            action="SYSTEM_FRESH_RESTART",
                            details=f"Fresh restart & cache clear ({reason})",
                        )
                    )
                    db.commit()
            except Exception:
                pass

            ws_hub.broadcast_threadsafe(
                "system_restarting",
                {
                    "reason": reason,
                    "clear_cache": True,
                    "timestamp": iso_utc_now(),
                },
            )
            time.sleep(0.35)

            from app.services.camera_manager import camera_manager
            from app.services.tunnel_manager import tunnel_manager

            camera_manager.stop_health_monitor()
            camera_manager.stop_all()
            self._clear_runtime_caches()

            now_ts = iso_utc_now()
            self._last_restart_at = now_ts
            _write_ts_setting("last_restarted_at", now_ts)
            self._next_restart_at = self._compute_next_iso(self.get_restart_interval_hours())

            if os.getenv("ANPR_SUPERVISED", "0") == "1":
                tunnel_manager.stop()
                trace_logger.log("MAINTENANCE", "Exiting worker process (code 42) for fresh OS restart")

                def _delayed_exit() -> None:
                    time.sleep(0.25)
                    os._exit(RESTART_EXIT_CODE)

                threading.Thread(target=_delayed_exit, name="restart-exit", daemon=True).start()
                return {
                    "status": "restarting_process",
                    "clear_cache": True,
                    **self.get_status(),
                }

            self._started_at = now_ts
            self._started_mono = time.monotonic()
            camera_manager.start_all()
            camera_manager.start_health_monitor()
            trace_logger.log("MAINTENANCE", "In-process fresh recycle & cache purge completed")
            return {
                "status": "recycled",
                "clear_cache": True,
                **self.get_status(),
            }
        finally:
            self._restarting = False


maintenance_scheduler = MaintenanceScheduler()
