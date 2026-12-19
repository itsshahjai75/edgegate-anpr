"""Authenticated real-time WebSocket event hub endpoint with Resident isolation."""

from __future__ import annotations

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect

from app.database import SessionLocal
from app.models import User
from app.security import decode_access_token
from app.services.barrier_controller import barrier_controller
from app.services.camera_manager import camera_manager
from app.services.service_control import get_service_status
from app.services.ws_hub import iso_utc_now, ws_hub


router = APIRouter(tags=["WebSockets"])


@router.websocket("/ws/events")
async def websocket_events(
    websocket: WebSocket,
    token: str | None = Query(default=None),
) -> None:
    """Authenticated WebSocket streaming scan_event, barrier_status, and camera_status."""
    resolved_token = token
    if not resolved_token:
        auth_header = websocket.headers.get("authorization", "")
        if auth_header.lower().startswith("bearer "):
            resolved_token = auth_header[7:].strip()

    if not resolved_token:
        await websocket.close(code=4401, reason="Authentication required")
        return

    user_role = "admin"
    resident_id = None
    try:
        payload = decode_access_token(resolved_token)
        username = payload.get("sub")
        with SessionLocal() as db:
            user = db.query(User).filter(User.username == username).first()
            if not user or not user.is_active:
                await websocket.close(code=4401, reason="Invalid user")
                return
            user_role = user.role or "admin"
            resident_id = user.resident_id
    except Exception:
        await websocket.close(code=4401, reason="Invalid or expired token")
        return

    await ws_hub.connect(websocket, role=user_role, resident_id=resident_id)
    try:
        if user_role == "resident":
            await websocket.send_json(
                {
                    "event": "connected",
                    "role": "resident",
                    "resident_id": resident_id,
                    "timestamp": iso_utc_now(),
                }
            )
        else:
            await websocket.send_json(
                {
                    "event": "connected",
                    "role": user_role,
                    "timestamp": iso_utc_now(),
                    "service": get_service_status(),
                    "barriers": barrier_controller.get_all_states(),
                    "cameras": camera_manager.get_all_statuses(),
                }
            )
        while True:
            msg = await websocket.receive_text()
            if msg.strip().lower() == "ping":
                await websocket.send_json({"event": "pong", "timestamp": iso_utc_now()})
    except WebSocketDisconnect:
        ws_hub.disconnect(websocket)
    except Exception:
        ws_hub.disconnect(websocket)
