"""Rolling FIFO Retention Manager (30-Day Default) for Scan Logs, Snapshots, and Queues."""

from __future__ import annotations

import json
import logging
import os
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.config import SNAPSHOTS_DIR
from app.database import SessionLocal
from app.models import AlertQueue, AuditLog, ScanLog, SystemSetting
from app.services.trace_logger import trace_logger


logger = logging.getLogger(__name__)

RETENTION_DAYS = int(os.getenv("ANPR_RETENTION_DAYS", "30"))
PURGE_INTERVAL_SECONDS = 6 * 3600  # Run every 6 hours


class RetentionManager:
    """Enforces configurable (default 30-day) first-in-first-out deletion of scan logs and local snapshot images."""

    def __init__(self) -> None:
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_purge_at: str | None = None
        self._last_deleted_scans: int = 0
        self._last_deleted_files: int = 0

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run_loop, name="retention-fifo", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None

    @staticmethod
    def get_effective_retention_days() -> int:
        try:
            with SessionLocal() as db:
                row = db.query(SystemSetting).filter(SystemSetting.key == "retention_days").first()
                if row is not None:
                    val = int(json.loads(row.value))
                    return max(1, min(365, val))
        except Exception:
            pass
        return max(1, RETENTION_DAYS)

    def _run_loop(self) -> None:
        try:
            self.purge_expired()
        except Exception as exc:
            logger.warning("Initial FIFO retention purge error: %s", exc)
        while not self._stop_event.wait(PURGE_INTERVAL_SECONDS):
            try:
                self.purge_expired()
            except Exception as exc:
                logger.warning("Scheduled FIFO retention purge error: %s", exc)

    @staticmethod
    def _delete_snapshot_file(filename: str | None) -> bool:
        if not filename:
            return False
        try:
            base = SNAPSHOTS_DIR.resolve()
            target = (base / filename).resolve()
            if str(target).startswith(str(base)) and target.is_file():
                target.unlink(missing_ok=True)
                return True
        except OSError:
            pass
        return False

    @classmethod
    def delete_scan_rows(cls, db: Session, rows: list[ScanLog]) -> tuple[int, int]:
        """Delete the given ScanLog ORM rows and their associated local snapshot JPEGs."""
        deleted_scans = 0
        deleted_files = 0
        for row in rows:
            for path_attr in (
                row.snapshot_path,
                row.snapshot_path_2,
                row.snapshot_path_3,
                row.plate_crop_path,
            ):
                if cls._delete_snapshot_file(path_attr):
                    deleted_files += 1
            db.delete(row)
            deleted_scans += 1
        return deleted_scans, deleted_files

    def purge_expired(self, days: Optional[int] = None) -> dict[str, Any]:
        """Delete records older than `days` (FIFO) and reclaim local snapshot storage."""
        eff_days = max(1, int(days)) if days is not None else self.get_effective_retention_days()
        cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=eff_days)
        deleted_scans = 0
        deleted_files = 0

        with SessionLocal() as db:
            old_scans = (
                db.query(ScanLog)
                .filter(ScanLog.timestamp < cutoff)
                .order_by(ScanLog.timestamp.asc())
                .all()
            )
            deleted_scans, deleted_files = self.delete_scan_rows(db, old_scans)

            deleted_alerts = (
                db.query(AlertQueue)
                .filter(AlertQueue.created_at < cutoff)
                .delete(synchronize_session=False)
            )
            deleted_audits = (
                db.query(AuditLog)
                .filter(AuditLog.created_at < cutoff)
                .delete(synchronize_session=False)
            )
            db.commit()

        self._last_purge_at = datetime.now(timezone.utc).isoformat()
        self._last_deleted_scans = deleted_scans
        self._last_deleted_files = deleted_files
        if deleted_scans > 0 or deleted_files > 0:
            trace_logger.log(
                "RETENTION_FIFO",
                f"FIFO purged scans={deleted_scans} files={deleted_files} "
                f"alerts={deleted_alerts} audits={deleted_audits} older_than={eff_days}d",
            )
        return {
            "retention_days": eff_days,
            "cutoff_utc": cutoff.isoformat(),
            "deleted_scans": deleted_scans,
            "deleted_files": deleted_files,
            "last_purge_at": self._last_purge_at,
        }

    def get_status(self) -> dict[str, Any]:
        eff_days = self.get_effective_retention_days()
        total_bytes = 0
        total_files = 0
        if SNAPSHOTS_DIR.is_dir():
            for entry in Path(SNAPSHOTS_DIR).iterdir():
                if entry.is_file():
                    total_files += 1
                    try:
                        total_bytes += entry.stat().st_size
                    except OSError:
                        pass
        return {
            "retention_days": eff_days,
            "mode": f"FIFO_{eff_days}_DAY_LOOP",
            "last_purge_at": self._last_purge_at,
            "last_deleted_scans": self._last_deleted_scans,
            "last_deleted_files": self._last_deleted_files,
            "snapshot_file_count": total_files,
            "snapshot_storage_mb": round(total_bytes / (1024 * 1024), 2),
        }


retention_manager = RetentionManager()
