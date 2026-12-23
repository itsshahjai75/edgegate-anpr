"""Boom barrier live status, authenticated manual override, and Reverse Logging endpoints."""

from __future__ import annotations

import json
import os
import threading
import uuid
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import SessionLocal, get_db
from app.models import AuditLog, Camera, User
from app.security import bearer_scheme, decode_access_token, get_current_user
from app.services.barrier_controller import barrier_controller
from app.services.camera_manager import camera_manager
from app.services.scan_processor import scan_processor
from app.services.service_control import get_service_disabled_reason, is_service_enabled
from app.services.trace_logger import trace_logger


router = APIRouter(prefix="/api/barrier", tags=["Boom Barrier"])


class BarrierOverrideRequest(BaseModel):
    auto_close: bool = True
    hold_seconds: Optional[float] = Field(default=None, ge=1.0, le=120.0)
    reason: Optional[str] = Field(default="MANUAL_OVERRIDE", max_length=120)


class ReverseTriggerRequest(BaseModel):
    trigger_source: str = Field(default="IR_REMOTE", max_length=64)
    operator: Optional[str] = Field(default="IR_REMOTE", max_length=64)
    reason: Optional[str] = Field(default="External boom barrier open detected", max_length=160)


class BarrierTestRequest(BaseModel):
    action: str = Field(default="open", pattern="^(open|close)$")
    barrier_driver: str = Field(default="MOCK", max_length=32)
    barrier_config: dict = Field(default_factory=dict)
    camera_id: int = 0


def _trigger_async_reverse_capture(camera_id: int, trigger_source: str, operator: str) -> None:
    def _worker() -> None:
        with SessionLocal() as db:
            if not scan_processor.is_reverse_logging_enabled(db):
                return
            cam = db.query(Camera).filter(Camera.id == camera_id).first()
            if cam is None:
                return
            cam_snap = Camera(
                id=cam.id,
                name=cam.name,
                source_url=cam.source_url,
                gate_name=cam.gate_name,
                camera_type=getattr(cam, "camera_type", "ENTRY"),
                plate_roi_json=cam.plate_roi_json,
                windshield_roi_json=cam.windshield_roi_json,
                plate_confidence_threshold=cam.plate_confidence_threshold,
                logo_confidence_threshold=cam.logo_confidence_threshold,
                cooldown_seconds=cam.cooldown_seconds,
                barrier_driver=cam.barrier_driver,
                barrier_config_json=cam.barrier_config_json,
            )
        center, extras = camera_manager.capture_3_angle_frames(camera_id)
        if center is not None:
            scan_processor.record_reverse_log(
                center,
                cam_snap,
                trigger_source=trigger_source,
                operator=operator,
                extra_frames=extras,
            )

    threading.Thread(target=_worker, name=f"reverse-log-{camera_id}", daemon=True).start()


@router.post("/test", dependencies=[Depends(get_current_user)])
def test_barrier_connection(
    payload: BarrierTestRequest,
    current_user: User = Depends(get_current_user),
) -> dict:
    """Test Boom Barrier OPEN or CLOSE directly from Camera Setup UI and return exact HTTP/COM result."""
    trace_id = f"BTEST-{uuid.uuid4().hex[:8].upper()}"
    result = barrier_controller.test_command(
        driver=payload.barrier_driver,
        config=payload.barrier_config,
        open_cmd=(payload.action == "open"),
        camera_id=payload.camera_id,
        trace_id=trace_id,
    )
    trace_logger.log(
        "BARRIER_TEST",
        f"User='{current_user.username}' action={payload.action.upper()} driver={result['driver']} "
        f"accepted={result['accepted']} error={result.get('error')}",
        level="INFO" if result["accepted"] else "WARN",
        trace_id=trace_id,
    )
    return result


@router.get("/status", dependencies=[Depends(get_current_user)])
def get_all_barrier_statuses(db: Session = Depends(get_db)) -> list[dict]:
    """Get live barrier status for every configured camera/gate."""
    cameras = db.query(Camera).order_by(Camera.id.asc()).all()
    results = []
    for cam in cameras:
        state = barrier_controller.get_state(cam.id)
        results.append(
            {
                **state,
                "camera_name": cam.name,
                "gate_name": cam.gate_name,
                "driver": cam.barrier_driver,
            }
        )
    return results


@router.get("/{camera_id}/status", dependencies=[Depends(get_current_user)])
def get_camera_barrier_status(camera_id: int, db: Session = Depends(get_db)) -> dict:
    cam = db.query(Camera).filter(Camera.id == camera_id).first()
    if not cam:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found")
    state = barrier_controller.get_state(camera_id)
    return {
        **state,
        "camera_name": cam.name,
        "gate_name": cam.gate_name,
        "driver": cam.barrier_driver,
    }


@router.post("/{camera_id}/open")
def manual_open_barrier(
    camera_id: int,
    payload: Optional[BarrierOverrideRequest] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Manually open a boom barrier, record audit log, and trigger 3-angle reverse photo logging."""
    if not is_service_enabled():
        reason = get_service_disabled_reason() or "Paused by Admin"
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"EdgeGate Service is paused ({reason}). Resume service first.",
        )
    cam = db.query(Camera).filter(Camera.id == camera_id).first()
    if not cam:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found")

    req = payload or BarrierOverrideRequest()
    cfg = json.loads(cam.barrier_config_json or "{}")
    trace_id = f"MAN-{uuid.uuid4().hex[:8].upper()}"
    trace_logger.log(
        "MANUAL_BARRIER",
        f"Operator='{current_user.username}' triggered OPEN on Cam#{cam.id} ({cam.name}) "
        f"driver={cam.barrier_driver} reason='{req.reason}'",
        trace_id=trace_id,
    )
    result = barrier_controller.open_barrier(
        camera_id=cam.id,
        driver=cam.barrier_driver,
        config=cfg,
        camera_name=cam.name,
        reason=req.reason or f"MANUAL_OPEN:{current_user.username}",
        auto_close=req.auto_close,
        hold_seconds=req.hold_seconds,
        trace_id=trace_id,
    )
    db.add(
        AuditLog(
            user_id=current_user.id,
            username=current_user.username,
            action="MANUAL_BARRIER_OPEN",
            camera_id=cam.id,
            details=f"Driver={cam.barrier_driver}, Status={result['status']}",
        )
    )
    db.commit()

    # Reverse log: automatically capture 3-angle photos & attempt OCR when guard opens manually
    _trigger_async_reverse_capture(cam.id, trigger_source="MANUAL_OPEN", operator=current_user.username)
    return result


@router.post("/{camera_id}/reverse-trigger")
def reverse_log_trigger(
    camera_id: int,
    payload: Optional[ReverseTriggerRequest] = None,
    reverse_token: Optional[str] = Query(default=None),
    x_reverse_token: Optional[str] = Header(default=None),
    credentials=Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> dict:
    """Reverse-Logging endpoint for IR remote / limit-switch / IP-camera Alarm-In hardware triggers.

    Captures 3-angle camera photos immediately, runs OCR, and logs as Verified or REVERSE_UNVERIFIED.
    """
    cam = db.query(Camera).filter(Camera.id == camera_id).first()
    if not cam:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found")

    cfg = json.loads(cam.barrier_config_json or "{}")
    expected_token = str(cfg.get("reverse_token") or os.getenv("ANPR_REVERSE_TOKEN", "")).strip()
    supplied_token = (reverse_token or x_reverse_token or "").strip()

    authorized = False
    actor = "IR_REMOTE"
    if credentials and credentials.credentials:
        jwt_data = decode_access_token(credentials.credentials)
        actor = str(jwt_data.get("sub") or "OPERATOR")
        authorized = True
    elif expected_token and supplied_token == expected_token:
        authorized = True
    elif not expected_token:
        # Local LAN hardware trigger allowed when camera doesn't require a separate shared secret
        authorized = True

    if not authorized:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid reverse-trigger credentials")

    req = payload or ReverseTriggerRequest()
    center, extras = camera_manager.capture_3_angle_frames(camera_id)
    if center is None:
        # No live frame available right now; still record audit notice
        db.add(
            AuditLog(
                username=actor,
                action="REVERSE_TRIGGER_NO_FRAME",
                camera_id=cam.id,
                details=f"Reverse trigger ({req.trigger_source}) received, camera frame unavailable",
            )
        )
        db.commit()
        return {
            "status": "NO_FRAME",
            "camera_id": camera_id,
            "trigger_source": req.trigger_source,
            "message": "Reverse trigger logged, but camera has no live frame right now",
        }

    event_payload = scan_processor.record_reverse_log(
        center,
        cam,
        trigger_source=req.trigger_source,
        operator=req.operator or actor,
        extra_frames=extras,
    )
    return event_payload


@router.post("/{camera_id}/close", dependencies=[Depends(get_current_user)])
def manual_close_barrier(
    camera_id: int,
    payload: Optional[BarrierOverrideRequest] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Manually close a boom barrier and record an audit log entry."""
    if not is_service_enabled():
        reason = get_service_disabled_reason() or "Paused by Admin"
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"EdgeGate Service is paused ({reason}). Resume service first.",
        )
    cam = db.query(Camera).filter(Camera.id == camera_id).first()
    if not cam:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found")

    req = payload or BarrierOverrideRequest()
    cfg = json.loads(cam.barrier_config_json or "{}")
    trace_id = f"MAN-{uuid.uuid4().hex[:8].upper()}"
    trace_logger.log(
        "MANUAL_BARRIER",
        f"Operator='{current_user.username}' triggered CLOSE on Cam#{cam.id} ({cam.name}) "
        f"driver={cam.barrier_driver} reason='{req.reason}'",
        trace_id=trace_id,
    )
    result = barrier_controller.close_barrier(
        camera_id=cam.id,
        driver=cam.barrier_driver,
        config=cfg,
        camera_name=cam.name,
        reason=req.reason or f"MANUAL_CLOSE:{current_user.username}",
        trace_id=trace_id,
    )
    db.add(
        AuditLog(
            user_id=current_user.id,
            username=current_user.username,
            action="MANUAL_BARRIER_CLOSE",
            camera_id=cam.id,
            details=f"Driver={cam.barrier_driver}, Status={result['status']}",
        )
    )
    db.commit()
    return result
