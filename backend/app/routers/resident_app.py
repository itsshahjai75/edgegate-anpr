"""Resident-Only Mobile App Endpoints (Strict per-resident isolation for vehicles & entry/exit logs)."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import FileResponse
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.config import SNAPSHOTS_DIR
from app.database import get_db
from app.models import ResidentProfile, ScanLog, User, Vehicle
from app.security import get_current_user, get_current_user_media
from app.services.ws_hub import to_iso_utc


router = APIRouter(prefix="/api/resident", tags=["Resident App"])


def _get_resident_scope(current_user: User, db: Session) -> tuple[ResidentProfile, list[str]]:
    if not current_user.resident_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Resident profile is not linked to this user account",
        )
    resident = (
        db.query(ResidentProfile)
        .filter(ResidentProfile.id == current_user.resident_id)
        .first()
    )
    if not resident:
        raise HTTPException(status_code=404, detail="Resident profile not found")
    plates = [
        v.plate_number
        for v in db.query(Vehicle).filter(Vehicle.resident_id == resident.id).all()
    ]
    return resident, plates


@router.get("/me")
def get_resident_profile(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    resident, _ = _get_resident_scope(current_user, db)
    vehicles = db.query(Vehicle).filter(Vehicle.resident_id == resident.id).all()
    return {
        "id": resident.id,
        "name": resident.name,
        "flat_number": resident.flat_number,
        "mobile_number": resident.mobile_number,
        "email": resident.email,
        "username": current_user.username,
        "vehicles": [
            {
                "id": v.id,
                "plate_number": v.plate_number,
                "vehicle_type": v.vehicle_type,
                "is_active": v.is_active,
            }
            for v in vehicles
        ],
    }


@router.get("/logs")
def list_resident_logs(
    camera_type: Optional[str] = Query(default=None),
    plate: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    """Return check-in / check-out logs strictly belonging to the authenticated resident's vehicles."""
    resident, plates = _get_resident_scope(current_user, db)

    if plates:
        query = db.query(ScanLog).filter(
            or_(
                ScanLog.resident_id == resident.id,
                ScanLog.detected_text.in_(plates),
            )
        )
    else:
        query = db.query(ScanLog).filter(ScanLog.resident_id == resident.id)

    if camera_type and camera_type.upper() in ("ENTRY", "EXIT"):
        query = query.filter(ScanLog.camera_type == camera_type.upper())
    if plate:
        query = query.filter(ScanLog.detected_text == plate.strip().upper())

    rows = query.order_by(ScanLog.id.desc()).limit(limit).all()
    return [
        {
            "id": r.id,
            "timestamp": to_iso_utc(r.timestamp),
            "camera_name": r.camera_name,
            "camera_type": r.camera_type,
            "event_type": "CHECK_OUT" if r.camera_type == "EXIT" else "CHECK_IN",
            "plate_number": r.detected_text,
            "confidence": r.confidence,
            "verification_tier": r.verification_tier,
            "is_verified": r.is_verified,
            "scan_status": r.scan_status,
            "barrier_action": r.barrier_action,
            "response_time_ms": r.response_time_ms,
            "snapshot_url": f"/api/resident/logs/{r.id}/snapshot/1" if r.snapshot_path else None,
            "snapshot_urls": [
                url
                for url, path_val in (
                    (f"/api/resident/logs/{r.id}/snapshot/1", r.snapshot_path),
                    (f"/api/resident/logs/{r.id}/snapshot/2", r.snapshot_path_2),
                    (f"/api/resident/logs/{r.id}/snapshot/3", r.snapshot_path_3),
                )
                if path_val
            ],
            "plate_crop_url": f"/api/resident/logs/{r.id}/snapshot/plate" if r.plate_crop_path else None,
        }
        for r in rows
    ]


@router.get("/logs/{scan_id}/snapshot/{slot}")
def get_resident_scan_snapshot(
    scan_id: int,
    slot: str,
    current_user: User = Depends(get_current_user_media),
    db: Session = Depends(get_db),
) -> FileResponse:
    resident, plates = _get_resident_scope(current_user, db)
    row = db.query(ScanLog).filter(ScanLog.id == scan_id).first()
    if not row or (row.resident_id != resident.id and row.detected_text not in plates):
        raise HTTPException(status_code=403, detail="Access denied to this snapshot")

    path_map = {
        "1": row.snapshot_path,
        "2": row.snapshot_path_2 or row.snapshot_path,
        "3": row.snapshot_path_3 or row.snapshot_path,
        "plate": row.plate_crop_path or row.snapshot_path,
    }
    rel = path_map.get(slot)
    if not rel:
        raise HTTPException(status_code=404, detail="Snapshot not found")
    file_path = (SNAPSHOTS_DIR / rel).resolve()
    if not str(file_path).startswith(str(SNAPSHOTS_DIR.resolve())) or not file_path.exists():
        raise HTTPException(status_code=404, detail="Snapshot file missing")
    return FileResponse(path=Path(file_path), media_type="image/jpeg")
