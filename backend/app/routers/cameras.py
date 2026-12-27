"""CRUD endpoints for gate cameras, ROIs, and barrier driver config."""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import AuditLog, Camera, User
from app.schemas import CameraCreate, CameraOut, CameraROIUpdate, CameraUpdate
from app.security import get_current_user
from app.services.camera_manager import camera_manager
from app.services.service_control import is_service_enabled
from app.services.trace_logger import trace_logger
from app.services.ws_hub import ws_hub


router = APIRouter(
    prefix="/api/cameras",
    tags=["Cameras & Gates"],
    dependencies=[Depends(get_current_user)],
)


@router.get("", response_model=list[CameraOut])
def list_cameras(db: Session = Depends(get_db)) -> list[CameraOut]:
    """List all configured gate cameras."""
    cameras = db.query(Camera).order_by(Camera.id.asc()).all()
    return [CameraOut.from_orm_camera(cam) for cam in cameras]


@router.post("", response_model=CameraOut, status_code=status.HTTP_201_CREATED)
def create_camera(
    payload: CameraCreate,
    db: Session = Depends(get_db),
) -> CameraOut:
    """Register a new RTSP, webcam, or file camera source."""
    existing = db.query(Camera).filter(Camera.name == payload.name.strip()).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Camera '{payload.name}' already exists",
        )

    cam = Camera(
        name=payload.name.strip(),
        source_url=payload.source_url,
        gate_name=payload.gate_name.strip(),
        camera_type=payload.camera_type,
        speed_profile=payload.speed_profile,
        stream_mode=payload.stream_mode,
        windshield_enabled=payload.windshield_enabled,
        is_active=payload.is_active,
        plate_roi_json=payload.plate_roi.model_dump_json(),
        windshield_roi_json=payload.windshield_roi.model_dump_json(),
        plate_confidence_threshold=payload.plate_confidence_threshold,
        logo_confidence_threshold=payload.logo_confidence_threshold,
        cooldown_seconds=payload.cooldown_seconds,
        barrier_driver=payload.barrier_driver,
        barrier_config_json=json.dumps(payload.barrier_config),
    )
    db.add(cam)
    db.commit()
    db.refresh(cam)
    camera_manager.sync_camera(cam.id, cam.is_active)
    ws_hub.broadcast_sync("cameras", "created", entity_id=cam.id)
    return CameraOut.from_orm_camera(cam)


@router.get("/{camera_id}", response_model=CameraOut)
def get_camera(camera_id: int, db: Session = Depends(get_db)) -> CameraOut:
    """Get a single camera configuration."""
    cam = db.query(Camera).filter(Camera.id == camera_id).first()
    if not cam:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found")
    return CameraOut.from_orm_camera(cam)


@router.put("/{camera_id}", response_model=CameraOut)
def update_camera(
    camera_id: int,
    payload: CameraUpdate,
    db: Session = Depends(get_db),
) -> CameraOut:
    """Update a camera configuration."""
    cam = db.query(Camera).filter(Camera.id == camera_id).first()
    if not cam:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found")

    updates = payload.model_dump(exclude_unset=True)
    if "name" in updates and updates["name"]:
        cleaned_name = updates["name"].strip()
        dup = (
            db.query(Camera)
            .filter(Camera.name == cleaned_name, Camera.id != camera_id)
            .first()
        )
        if dup:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Camera '{cleaned_name}' already exists",
            )
        cam.name = cleaned_name
        del updates["name"]

    if "plate_roi" in updates and updates["plate_roi"] is not None:
        cam.plate_roi_json = json.dumps(updates.pop("plate_roi"))
    if "windshield_roi" in updates and updates["windshield_roi"] is not None:
        cam.windshield_roi_json = json.dumps(updates.pop("windshield_roi"))
    if "barrier_config" in updates and updates["barrier_config"] is not None:
        cam.barrier_config_json = json.dumps(updates.pop("barrier_config"))

    for key, value in updates.items():
        if value is not None:
            setattr(cam, key, value)

    db.commit()
    db.refresh(cam)
    camera_manager.sync_camera(cam.id, cam.is_active)
    ws_hub.broadcast_sync("cameras", "updated", entity_id=cam.id)
    return CameraOut.from_orm_camera(cam)


@router.patch("/{camera_id}/roi", response_model=CameraOut)
def update_camera_roi(
    camera_id: int,
    payload: CameraROIUpdate,
    db: Session = Depends(get_db),
) -> CameraOut:
    """Update plate_roi and/or windshield_roi for a camera."""
    cam = db.query(Camera).filter(Camera.id == camera_id).first()
    if not cam:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found")

    if payload.plate_roi is not None:
        cam.plate_roi_json = payload.plate_roi.model_dump_json()
    if payload.windshield_roi is not None:
        cam.windshield_roi_json = payload.windshield_roi.model_dump_json()

    db.commit()
    db.refresh(cam)
    camera_manager.sync_camera(cam.id, cam.is_active)
    ws_hub.broadcast_sync("cameras", "roi_updated", entity_id=cam.id)
    return CameraOut.from_orm_camera(cam)


@router.patch("/{camera_id}/toggle", response_model=CameraOut)
def toggle_camera_active(
    camera_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CameraOut:
    """Enable or pause a single camera without removing its config or ROIs."""
    cam = db.query(Camera).filter(Camera.id == camera_id).first()
    if not cam:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found")

    cam.is_active = not cam.is_active
    db.add(
        AuditLog(
            user_id=current_user.id,
            username=current_user.username,
            action="CAMERA_ENABLED" if cam.is_active else "CAMERA_PAUSED",
            camera_id=cam.id,
            details=f"Camera='{cam.name}' active={cam.is_active}",
        )
    )
    db.commit()
    db.refresh(cam)
    camera_manager.sync_camera(cam.id, cam.is_active)
    status_label = (
        ("SERVICE_PAUSED" if not is_service_enabled() else "CONNECTING")
        if cam.is_active
        else "PAUSED"
    )
    trace_logger.log(
        "CAMERA",
        f"Operator='{current_user.username}' toggled Cam#{cam.id} ('{cam.name}') -> "
        f"active={cam.is_active} status={status_label}",
    )
    ws_hub.broadcast_threadsafe(
        "camera_status",
        {
            "camera_id": cam.id,
            "is_active": cam.is_active,
            "status": status_label,
            "fps": 0.0,
            "resolution": "",
        },
    )
    return CameraOut.from_orm_camera(cam)


@router.delete("/{camera_id}")
def delete_camera(camera_id: int, db: Session = Depends(get_db)) -> dict:
    """Delete a camera."""
    cam = db.query(Camera).filter(Camera.id == camera_id).first()
    if not cam:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found")
    camera_manager.remove_worker(camera_id)
    db.delete(cam)
    db.commit()
    ws_hub.broadcast_sync("cameras", "deleted", entity_id=camera_id)
    return {"status": "deleted", "id": camera_id}
