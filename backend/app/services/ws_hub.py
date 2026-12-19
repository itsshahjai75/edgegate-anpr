"""Thread-safe WebSocket Event Hub with role/resident filtering for real-time updates."""

from __future__ import annotations

import asyncio
import logging
import threading
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import WebSocket


logger = logging.getLogger(__name__)


def iso_utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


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
            # Resident accounts only receive scan_event alerts for their own resident_id
            if meta.get("role") == "resident":
                if event_type != "scan_event":
                    continue
                res_id = meta.get("resident_id")
                if not res_id or data.get("resident_id") != res_id:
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

    @property
    def client_count(self) -> int:
        with self._lock:
            return len(self._connections)


ws_hub = WebSocketHub()
