"""Thread-safe WebSocket Event Hub with role/resident filtering for real-time updates."""

from __future__ import annotations

import asyncio
import logging
import threading
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from fastapi import WebSocket


logger = logging.getLogger(__name__)

# Explicit India Standard Time (UTC+05:30) — works reliably on Windows/Linux without tzdata
IST = timezone(timedelta(hours=5, minutes=30), name="IST")


def ist_now() -> datetime:
    """Return current timezone-aware datetime in India Standard Time (UTC+05:30)."""
    return datetime.now(IST)


def to_ist(dt: Optional[datetime]) -> Optional[datetime]:
    """Convert a naive UTC (SQLite) or aware datetime to explicit IST (UTC+05:30)."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc).astimezone(IST)
    return dt.astimezone(IST)


def iso_utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def to_iso_utc(dt: Optional[datetime]) -> Optional[str]:
    """Ensure naive UTC SQLite datetimes always serialize with explicit +00:00 timezone."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc).isoformat()
    return dt.astimezone(timezone.utc).isoformat()


class WebSocketHub:
    """Manages active WebSocket clients and broadcasts events from async or worker threads."""

    def __init__(self) -> None:
        self._connections: dict[WebSocket, dict[str, Any]] = {}
        self._lock = threading.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None

    def set_event_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    async def connect(
        self,
        websocket: WebSocket,
        *,
        role: str = "admin",
        resident_id: Optional[int] = None,
    ) -> None:
        await websocket.accept()
        with self._lock:
            self._connections[websocket] = {
                "role": role,
                "resident_id": resident_id,
            }

    def disconnect(self, websocket: WebSocket) -> None:
        with self._lock:
            self._connections.pop(websocket, None)

    async def broadcast(self, event_type: str, data: dict[str, Any]) -> None:
        payload = {
            "event": event_type,
            "timestamp": iso_utc_now(),
            **data,
        }
        with self._lock:
            targets = list(self._connections.items())

        stale: list[WebSocket] = []
        for ws, meta in targets:
            # Resident accounts only receive events belonging to their own resident_id (or public service status)
            if meta.get("role") == "resident":
                res_id = meta.get("resident_id")
                if event_type in ("scan_event", "scan_updated"):
                    if not res_id or data.get("resident_id") != res_id:
                        continue
                elif event_type == "data_sync":
                    target_res_id = data.get("resident_id")
                    if not res_id or target_res_id != res_id:
                        continue
                elif event_type not in ("service_status",):
                    continue
            try:
                await ws.send_json(payload)
            except Exception:
                stale.append(ws)

        if stale:
            with self._lock:
                for ws in stale:
                    self._connections.pop(ws, None)

    def broadcast_threadsafe(self, event_type: str, data: dict[str, Any]) -> None:
        """Schedule a broadcast from a synchronous background thread."""
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        try:
            asyncio.run_coroutine_threadsafe(self.broadcast(event_type, data), loop)
        except Exception as exc:
            logger.debug("WebSocket threadsafe broadcast failed: %s", exc)

    def broadcast_sync(
        self,
        domain: str,
        action: str,
        *,
        entity_id: Optional[int] = None,
        resident_id: Optional[int] = None,
        extra: Optional[dict[str, Any]] = None,
    ) -> None:
        """Notify all connected Admin, Guard, and linked Resident portals/apps cleanly."""
        payload: dict[str, Any] = {
            "domain": domain,
            "action": action,
        }
        if entity_id is not None:
            payload["entity_id"] = entity_id
        if resident_id is not None:
            payload["resident_id"] = resident_id
        if extra:
            payload.update(extra)
        self.broadcast_threadsafe("data_sync", payload)

    @property
    def client_count(self) -> int:
        with self._lock:
            return len(self._connections)


ws_hub = WebSocketHub()
