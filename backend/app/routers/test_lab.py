"""Test Lab & on-demand simulation endpoints (/api/test/simulate-scan)."""

from __future__ import annotations

from typing import Optional

import cv2
import numpy as np
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Camera
from app.security import get_current_user
from app.services.camera_manager import camera_manager
from app.services.scan_processor import scan_processor
from app.services.service_control import get_service_disabled_reason, is_service_enabled


router = APIRouter(
    prefix="/api/test",
    tags=["Test Lab"],
    dependencies=[Depends(get_current_user)],
)


@router.post("/simulate-scan")
async def simulate_scan(
    image: Optional[UploadFile] = File(default=None),
    camera_id: Optional[int] = Form(default=None),
    apply_rois: bool = Form(default=False),
    bypass_cooldown: bool = Form(default=False),
    db: Session = Depends(get_db),
) -> dict:
    """Run full AI + Barrier + DB Log + WebSocket pipeline on an uploaded image or live frame."""
    if not is_service_enabled():
        reason = get_service_disabled_reason() or "Paused by Admin"
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"EdgeGate Service is paused ({reason}). Resume service to run simulations.",
        )
    if camera_id is not None:
        cam = db.query(Camera).filter(Camera.id == camera_id).first()
    else:
        cam = db.query(Camera).order_by(Camera.id.asc()).first()

    if not cam:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No camera found to attach simulation scan",
        )

    frame_bgr: Optional[np.ndarray] = None
    if image is not None:
        raw_bytes = await image.read()
        arr = np.frombuffer(raw_bytes, dtype=np.uint8)
        frame_bgr = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if frame_bgr is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Uploaded image could not be decoded",
            )
    else:
        worker = camera_manager.get_worker(cam.id)
        if worker is not None:
            frame_bgr = worker.get_latest_frame()
        if frame_bgr is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Provide an image upload or ensure the camera has an active frame",
            )

    return scan_processor.process_frame(
        frame_bgr,
        cam,
        apply_rois=apply_rois,
        bypass_cooldown=bypass_cooldown,
        source_label="TEST_LAB_SIMULATE",
    )


@router.post("/reset-cooldown/{camera_id}")
def reset_camera_cooldown(camera_id: int, db: Session = Depends(get_db)) -> dict:
    """Clear active cooldown timer for a camera (for testing / operator reset)."""
    cam = db.query(Camera).filter(Camera.id == camera_id).first()
    if not cam:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found")
    scan_processor.reset_cooldown(camera_id)
    return {"status": "ok", "camera_id": camera_id}
