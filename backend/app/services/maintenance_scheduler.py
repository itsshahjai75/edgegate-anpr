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
from pathlib import Path
from typing import Any, Optional

from app.config import DATA_DIR
from app.database import SessionLocal, engine
from app.models import AuditLog, SystemSetting
from app.services.trace_logger import trace_logger
from app.services.ws_hub import iso_utc_now, ws_hub


logger = logging.getLogger(__name__)

DEFAULT_AUTO_RESTART_HOURS = 1
ALLOWED_RESTART_HOURS = (0, 1, 3, 6, 9, 12)
RESTART_EXIT_CODE = 42


class MaintenanceScheduler:
    """Periodically flushes caches/memory and executes a clean service restart (1, 3, 6, 9, or 12 hours)."""

    def __init__(self) -> None:
        self._stop_event = threading.Event()
        self._reschedule_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        self._restarting = False
        self._last_restart_at: Optional[str] = None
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
        return {
            "auto_restart_hours": hours,
            "allowed_hours": [1, 3, 6, 9, 12],
            "last_restart_at": self._last_restart_at,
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
                # Admin changed interval; recompute wait cleanly
                self._reschedule_event.clear()
                continue
            try:
                self.perform_fresh_restart(
                    reason=f"SCHEDULED_{hours}H_FRESH_RESTART",
                    actor_username="SYSTEM",
                )
            except Exception as exc:
                logger.warning("Scheduled fresh restart encountered error: %s", exc)

    def _clear_runtime_caches(self) -> None:
        """Clear in-memory caches, temp scratch files, DB connection pools, and run GC."""
        from app.services.scan_processor import scan_processor

        scan_processor.clear_caches()

        # Clear any transient cache directory inside DATA_DIR (never touches DB, license, or snapshots)
        for cache_name in ("cache", "tmp", "web_cache"):
            cache_dir = DATA_DIR / cache_name
            if cache_dir.is_dir():
                shutil.rmtree(cache_dir, ignore_errors=True)

        try:
            engine.dispose()
        except Exception:
            pass
        gc.collect()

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
                f"Fresh restart initiated by '{actor_username}' reason='{reason}' (clearing caches & recycling service)",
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

            # Tell connected browser / desktop UIs to clear browser cache/cookies and hard-reload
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

            self._last_restart_at = iso_utc_now()
            self._next_restart_at = self._compute_next_iso(self.get_restart_interval_hours())

            # In supervised launcher/start-script mode, exit with RESTART_EXIT_CODE so OS spawns a 100% fresh process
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

            # Unsupervised in-process fresh recycle (restarts camera workers & health monitor cleanly)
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
