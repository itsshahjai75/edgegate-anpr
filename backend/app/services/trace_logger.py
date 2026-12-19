"""Dedicated standalone point-to-point diagnostic text logger.

Writes millisecond-timestamped, human-readable trace logs to a separate
`logs/edgegate_trace.log` file (outside the SQLite DB and media storage) so
developers and support engineers can copy-paste full scan-to-barrier traces.
"""

from __future__ import annotations

import logging
import threading
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any, Optional

from app.config import LOGS_DIR, ensure_directories


TRACE_LOG_FILENAME = "edgegate_trace.log"


class _ImmediateFlushRotatingFileHandler(RotatingFileHandler):
    """RotatingFileHandler that flushes immediately for crash/power-loss safety."""

    def emit(self, record: logging.LogRecord) -> None:
        super().emit(record)
        self.flush()


class TraceLoggerService:
    """Thread-safe standalone trace logger for end-to-end ANPR & barrier diagnostics."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._logger = logging.getLogger("edgegate.trace")
        self._logger.setLevel(logging.INFO)
        self._logger.propagate = False
        self._configured_path: Optional[Path] = None
        self._ensure_handler()

    @property
    def log_file_path(self) -> Path:
        return LOGS_DIR / TRACE_LOG_FILENAME

    def _ensure_handler(self) -> None:
        ensure_directories()
        target = self.log_file_path.resolve()
        if self._configured_path == target and self._logger.handlers:
            return
        for h in list(self._logger.handlers):
            try:
                h.close()
            except Exception:
                pass
            self._logger.removeHandler(h)

        handler = _ImmediateFlushRotatingFileHandler(
            filename=str(target),
            maxBytes=10 * 1024 * 1024,
            backupCount=14,
            encoding="utf-8",
        )
        handler.setFormatter(logging.Formatter("%(message)s"))
        self._logger.addHandler(handler)
        self._configured_path = target

    def log(
        self,
        component: str,
        message: str,
        *,
        level: str = "INFO",
        trace_id: Optional[str] = None,
    ) -> None:
        """Append one timestamped diagnostic trace line to edgegate_trace.log."""
        now = datetime.now()
        ts = now.strftime("%Y-%m-%d %H:%M:%S.") + f"{now.microsecond // 1000:03d}"
        lvl = (level or "INFO").upper()
        comp = (component or "SYSTEM").upper()
        prefix = f"[{ts}] [{lvl:<5}] [{comp}]"
        if trace_id:
            prefix = f"{prefix} [{trace_id}]"
        line = f"{prefix} {message}"
        with self._lock:
            self._ensure_handler()
            self._logger.info(line)

    def get_info(self) -> dict[str, Any]:
        """Return trace log directory, active file path, size, and modified timestamp."""
        with self._lock:
            self._ensure_handler()
            path = self.log_file_path.resolve()
            exists = path.is_file()
            stat = path.stat() if exists else None
            return {
                "log_dir": str(LOGS_DIR.resolve()),
                "log_file": str(path),
                "exists": exists,
                "size_bytes": stat.st_size if stat else 0,
                "updated_at": (
                    datetime.fromtimestamp(stat.st_mtime).isoformat()
                    if stat
                    else None
                ),
            }

    def read_tail(self, limit: int = 200) -> list[str]:
        """Return the last `limit` lines of the trace log as clean strings."""
        safe_limit = max(1, min(int(limit), 2000))
        with self._lock:
            self._ensure_handler()
            path = self.log_file_path
            if not path.is_file():
                return []
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                return []
            lines = text.splitlines()
            return lines[-safe_limit:]


trace_logger = TraceLoggerService()
