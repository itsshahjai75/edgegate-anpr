"""Scan history logs, 3-angle snapshots, 90-day unique plate identity history, and guard confirmation."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.config import SNAPSHOTS_DIR
from app.database import get_db
from app.models import AlertQueue, AuditLog, Camera, ResidentProfile, ScanLog, User, Vehicle
from app.schemas import BulkScanDeleteRequest, normalize_plate_text
from app.security import get_current_user, get_current_user_media
from app.services.barrier_controller import barrier_controller
from app.services.retention_manager import retention_manager
from app.services.trace_logger import trace_logger
from app.services.ws_hub import to_iso_utc, ws_hub


router = APIRouter(tags=["Scans & Logs"])


def compute_log_tag(row: ScanLog) -> str:
    """Return a clear, guard-friendly tag describing how the event occurred."""
    ga = str(getattr(row, "guard_action", None) or "").upper()
    st = str(getattr(row, "scan_status", None) or "").upper()
    if ga == "REVERSE_IR_REMOTE":
        return "IR REMOTE"
    if ga == "REVERSE_MANUAL_OPEN":
        return "MANUAL OPEN"
    if st == "REVERSE_UNVERIFIED" or ga.startswith("REVERSE_"):
        return "REVERSE LOG"
    if ga == "GUARD_CONFIRMED":
        return "GUARD CONFIRMED"
    if ga == "GUARD_REJECTED":
        return "GUARD REJECTED"
    if st == "PENDING_GUARD_CONFIRM":
        return "PENDING CONFIRM"
    if st in ("AUTHORIZED_PLATE", "AUTHORIZED_LOGO"):
        return "AUTO ANPR"
    return "DENIED / UNREAD"


def serialize_scan_row(row: ScanLog) -> dict:
    details = {}
    if row.details_json:
        try:
            details = json.loads(row.details_json)
        except json.JSONDecodeError:
            details = {}

    snapshot_urls = [
        url
        for url, path_val in (
            (f"/api/scans/{row.id}/snapshot/1", row.snapshot_path),
            (f"/api/scans/{row.id}/snapshot/2", row.snapshot_path_2),
            (f"/api/scans/{row.id}/snapshot/3", row.snapshot_path_3),
        )
        if path_val
    ]
    if not snapshot_urls and row.snapshot_path:
        snapshot_urls = [f"/api/scans/{row.id}/snapshot"]

    return {
        "id": row.id,
        "camera_id": row.camera_id,
        "camera_name": row.camera_name,
        "camera_type": getattr(row, "camera_type", None) or "ENTRY",
        "timestamp": to_iso_utc(row.timestamp),
        "scan_status": row.scan_status,
        "match_type": row.match_type,
        "detected_text": row.detected_text,
        "vehicle_type": getattr(row, "vehicle_type", None) or "Unknown",
        "vehicle_brand": getattr(row, "vehicle_brand", None) or "Unknown",
        "vehicle_model": getattr(row, "vehicle_model", None),
        "matched_company": row.matched_company,
        "resident_id": getattr(row, "resident_id", None),
        "member_name": getattr(row, "member_name", None),
        "flat_number": getattr(row, "flat_number", None),
        "confidence": row.confidence,
        "verification_tier": getattr(row, "verification_tier", None) or "RED_DENIED",
        "is_verified": bool(getattr(row, "is_verified", False)),
        "is_member_matched": bool(getattr(row, "is_member_matched", False)),
        "guard_action": getattr(row, "guard_action", None) or "DENIED",
        "log_tag": compute_log_tag(row),
        "response_time_ms": float(getattr(row, "response_time_ms", 0.0) or 0.0),
        "barrier_action": row.barrier_action,
        "barrier_error": details.get("barrier_error"),
        "status_reason": details.get("status_reason"),
        "snapshot_url": f"/api/scans/{row.id}/snapshot" if row.snapshot_path else None,
        "snapshot_urls": snapshot_urls,
        "plate_crop_url": (
            f"/api/scans/{row.id}/snapshot/plate"
            if getattr(row, "plate_crop_path", None)
            else None
        ),
        "details": details,
    }


@router.get("/api/scans", dependencies=[Depends(get_current_user)])
def list_scan_logs(
    camera_id: Optional[int] = Query(default=None),
    scan_status: Optional[str] = Query(default=None),
    verified: Optional[bool] = Query(default=None),
    vehicle_type: Optional[str] = Query(default=None),
    vehicle_brand: Optional[str] = Query(default=None),
    hours: Optional[int] = Query(default=None, ge=1, le=2160),
    limit: int = Query(default=50, ge=1, le=500),
    db: Session = Depends(get_db),
) -> list[dict]:
    """List recent vehicle/logo scan logs with optional 24h, vehicle_type, vehicle_brand & verified filters."""
    query = db.query(ScanLog)
    if camera_id is not None:
        query = query.filter(ScanLog.camera_id == camera_id)
    if scan_status:
        query = query.filter(ScanLog.scan_status == scan_status)
    if verified is not None:
        query = query.filter(ScanLog.is_verified.is_(verified))
    if vehicle_type and vehicle_type.lower() != "all":
        query = query.filter(ScanLog.vehicle_type == vehicle_type)
    if vehicle_brand and vehicle_brand.lower() != "all":
        query = query.filter(ScanLog.vehicle_brand == vehicle_brand)
    if hours is not None:
        cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=hours)
        query = query.filter(ScanLog.timestamp >= cutoff)

    rows = query.order_by(ScanLog.id.desc()).limit(limit).all()
    return [serialize_scan_row(row) for row in rows]


@router.get("/api/scans/plate/{plate_text}/history", dependencies=[Depends(get_current_user)])
def get_plate_90d_history(
    plate_text: str,
    db: Session = Depends(get_db),
) -> dict:
    """Return 90-day unique identity profile and entry/exit timeline for a number plate."""
    norm = normalize_plate_text(plate_text)
    if not norm:
        raise HTTPException(status_code=400, detail="Valid plate_text is required")

    cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=90)
    rows = (
        db.query(ScanLog)
        .filter(ScanLog.detected_text == norm, ScanLog.timestamp >= cutoff)
        .order_by(ScanLog.timestamp.desc(), ScanLog.id.desc())
        .limit(500)
        .all()
    )
    vehicle = db.query(Vehicle).filter(Vehicle.plate_number == norm).first()
    resident = None
    if vehicle and vehicle.resident_id:
        resident = db.query(ResidentProfile).filter(ResidentProfile.id == vehicle.resident_id).first()

    verified_count = sum(1 for r in rows if r.is_verified)
    unverified_count = len(rows) - verified_count
    entry_count = sum(1 for r in rows if (r.camera_type or "ENTRY") == "ENTRY")
    exit_count = sum(1 for r in rows if (r.camera_type or "ENTRY") == "EXIT")

    return {
        "plate_number": norm,
        "retention_days": 90,
        "total_events": len(rows),
        "verified_count": verified_count,
        "unverified_count": unverified_count,
        "entry_count": entry_count,
        "exit_count": exit_count,
        "is_registered_member": bool(vehicle and vehicle.is_member),
        "vehicle": (
            {
                "id": vehicle.id,
                "owner_name": vehicle.owner_name,
                "flat_number": vehicle.flat_number,
                "mobile_number": vehicle.mobile_number,
                "email": vehicle.email,
                "vehicle_type": vehicle.vehicle_type,
                "is_member": vehicle.is_member,
            }
            if vehicle
            else None
        ),
        "resident": (
            {
                "id": resident.id,
                "name": resident.name,
                "flat_number": resident.flat_number,
                "mobile_number": resident.mobile_number,
                "email": resident.email,
            }
            if resident
            else None
        ),
        "history": [serialize_scan_row(r) for r in rows],
    }


@router.post("/api/scans/{scan_id}/confirm")
def confirm_yellow_scan_and_open(
    scan_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Guard confirmation for 50-80% Yellow-tier detection -> opens boom barrier immediately."""
    row = db.query(ScanLog).filter(ScanLog.id == scan_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="Scan log not found")

    cam = db.query(Camera).filter(Camera.id == row.camera_id).first() if row.camera_id else None
    if cam is not None:
        cfg = json.loads(cam.barrier_config_json or "{}")
        bar_res = barrier_controller.open_barrier(
            camera_id=cam.id,
            driver=cam.barrier_driver,
            config=cfg,
            camera_name=cam.name,
            reason=f"GUARD_CONFIRM:{row.detected_text or scan_id}",
        )
        row.barrier_action = bar_res["status"]
    else:
        row.barrier_action = "OPEN"

    row.scan_status = "AUTHORIZED_PLATE"
    row.guard_action = "GUARD_CONFIRMED"
    db.add(
        AuditLog(
            user_id=current_user.id,
            username=current_user.username,
            action="GUARD_CONFIRM_OPEN",
            camera_id=row.camera_id,
            details=f"Confirmed scan #{scan_id} plate={row.detected_text} conf={row.confidence}",
        )
    )
    db.commit()
    db.refresh(row)
    serialized = serialize_scan_row(row)
    ws_hub.broadcast_threadsafe("scan_updated", serialized)
    return serialized


@router.post("/api/scans/bulk-delete")
def bulk_delete_scan_logs(
    payload: BulkScanDeleteRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Delete multiple selected scan logs and their local snapshot files."""
    rows = db.query(ScanLog).filter(ScanLog.id.in_(payload.scan_ids)).all()
    if not rows:
        return {"deleted_scans": 0, "deleted_files": 0}
    deleted_scans, deleted_files = retention_manager.delete_scan_rows(db, rows)
    db.add(
        AuditLog(
            user_id=current_user.id,
            username=current_user.username,
            action="BULK_DELETE_SCANS",
            details=f"Deleted scans={deleted_scans} files={deleted_files}",
        )
    )
    db.commit()
    ws_hub.broadcast_sync("scans", "bulk_deleted")
    return {
        "deleted_scans": deleted_scans,
        "deleted_files": deleted_files,
        "storage": retention_manager.get_status(),
    }


@router.delete("/api/scans/{scan_id}")
def delete_single_scan_log(
    scan_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Delete a single scan log and all 4 associated local snapshot JPEGs."""
    row = db.query(ScanLog).filter(ScanLog.id == scan_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="Scan log not found")
    plate = row.detected_text or "-"
    deleted_scans, deleted_files = retention_manager.delete_scan_rows(db, [row])
    db.add(
        AuditLog(
            user_id=current_user.id,
            username=current_user.username,
            action="DELETE_SCAN",
            details=f"Deleted scan #{scan_id} plate={plate} files={deleted_files}",
        )
    )
    db.commit()
    ws_hub.broadcast_sync("scans", "deleted", entity_id=scan_id)
    return {
        "id": scan_id,
        "deleted_scans": deleted_scans,
        "deleted_files": deleted_files,
        "storage": retention_manager.get_status(),
    }


@router.post("/api/scans/{scan_id}/reject")
def reject_yellow_scan(
    scan_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Guard rejection for 50-80% Yellow-tier detection -> keeps barrier closed."""
    row = db.query(ScanLog).filter(ScanLog.id == scan_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="Scan log not found")
    row.scan_status = "DENIED"
    row.guard_action = "GUARD_REJECTED"
    row.barrier_action = "CLOSED"
    db.add(
        AuditLog(
            user_id=current_user.id,
            username=current_user.username,
            action="GUARD_REJECT",
            camera_id=row.camera_id,
            details=f"Rejected scan #{scan_id} plate={row.detected_text}",
        )
    )
    db.commit()
    db.refresh(row)
    serialized = serialize_scan_row(row)
    ws_hub.broadcast_threadsafe("scan_updated", serialized)
    return serialized


@router.post("/api/scans/bulk-delete")
def bulk_delete_scan_logs(
    payload: BulkScanDeleteRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Delete multiple selected scan logs and their local snapshot files."""
    rows = db.query(ScanLog).filter(ScanLog.id.in_(payload.scan_ids)).all()
    if not rows:
        return {"deleted_scans": 0, "deleted_files": 0}
    deleted_scans, deleted_files = retention_manager.delete_scan_rows(db, rows)
    db.add(
        AuditLog(
            user_id=current_user.id,
            username=current_user.username,
            action="BULK_DELETE_SCANS",
            details=f"Deleted scans={deleted_scans} files={deleted_files}",
        )
    )
    db.commit()
    ws_hub.broadcast_sync("scans", "bulk_deleted")
    return {
        "deleted_scans": deleted_scans,
        "deleted_files": deleted_files,
        "storage": retention_manager.get_status(),
    }


@router.delete("/api/scans/{scan_id}")
def delete_single_scan_log(
    scan_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Delete a single scan log and all 4 associated local snapshot JPEGs."""
    row = db.query(ScanLog).filter(ScanLog.id == scan_id).first()
    if not row:
        raise HTTPException(status_code=404, detail="Scan log not found")
    plate = row.detected_text or "-"
    deleted_scans, deleted_files = retention_manager.delete_scan_rows(db, [row])
    db.add(
        AuditLog(
            user_id=current_user.id,
            username=current_user.username,
            action="DELETE_SCAN",
            details=f"Deleted scan #{scan_id} plate={plate} files={deleted_files}",
        )
    )
    db.commit()
    return {
        "id": scan_id,
        "deleted_scans": deleted_scans,
        "deleted_files": deleted_files,
        "storage": retention_manager.get_status(),
    }


def _serve_snapshot_file(rel_path: Optional[str]) -> FileResponse:
    if not rel_path:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Snapshot not found")
    file_path = (SNAPSHOTS_DIR / rel_path).resolve()
    if not str(file_path).startswith(str(SNAPSHOTS_DIR.resolve())) or not file_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Snapshot file missing")
    return FileResponse(path=Path(file_path), media_type="image/jpeg")


@router.get("/api/scans/{scan_id}/snapshot")
def get_scan_snapshot(
    scan_id: int,
    _user=Depends(get_current_user_media),
    db: Session = Depends(get_db),
) -> FileResponse:
    """Serve primary saved scan snapshot image to authenticated users."""
    row = db.query(ScanLog).filter(ScanLog.id == scan_id).first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Snapshot not found")
    return _serve_snapshot_file(row.snapshot_path)


@router.get("/api/scans/{scan_id}/snapshot/{slot}")
def get_scan_snapshot_slot(
    scan_id: int,
    slot: str,
    _user=Depends(get_current_user_media),
    db: Session = Depends(get_db),
) -> FileResponse:
    """Serve one of the 3 angle snapshots (1, 2, 3) or zoomed plate crop (plate)."""
    row = db.query(ScanLog).filter(ScanLog.id == scan_id).first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Snapshot not found")
    slot_map = {
        "1": row.snapshot_path,
        "2": row.snapshot_path_2 or row.snapshot_path,
        "3": row.snapshot_path_3 or row.snapshot_path,
        "plate": row.plate_crop_path or row.snapshot_path,
    }
    if slot not in slot_map:
        raise HTTPException(status_code=400, detail="Invalid snapshot slot; use 1, 2, 3, or plate")
    return _serve_snapshot_file(slot_map[slot])


@router.get("/api/audit-logs", dependencies=[Depends(get_current_user)])
def list_audit_logs(
    limit: int = Query(default=50, ge=1, le=500),
    db: Session = Depends(get_db),
) -> list[dict]:
    """List administrative and manual barrier override audit events."""
    rows = db.query(AuditLog).order_by(AuditLog.id.desc()).limit(limit).all()
    return [
        {
            "id": r.id,
            "user_id": r.user_id,
            "username": r.username,
            "action": r.action,
            "camera_id": r.camera_id,
            "details": r.details,
            "created_at": to_iso_utc(r.created_at),
        }
        for r in rows
    ]


@router.get("/api/alerts/queue", dependencies=[Depends(get_current_user)])
def get_alert_queue_status(
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> dict:
    """Inspect offline-resilient outbound webhook/FCM queue."""
    pending = db.query(AlertQueue).filter(AlertQueue.status == "PENDING").count()
    sent = db.query(AlertQueue).filter(AlertQueue.status == "SENT").count()
    failed = db.query(AlertQueue).filter(AlertQueue.status == "FAILED").count()
    recent = db.query(AlertQueue).order_by(AlertQueue.id.desc()).limit(limit).all()
    return {
        "counts": {"pending": pending, "sent": sent, "failed": failed},
        "items": [
            {
                "id": item.id,
                "target_type": item.target_type,
                "status": item.status,
                "attempts": item.attempts,
                "last_error": item.last_error,
                "created_at": to_iso_utc(item.created_at),
                "sent_at": to_iso_utc(item.sent_at) if item.sent_at else None,
            }
            for item in recent
        ],
    }


@router.get("/api/logs/trace", dependencies=[Depends(get_current_user)])
def get_trace_logs(lines: int = Query(default=200, ge=10, le=2000)) -> dict:
    """Return standalone point-to-point diagnostic trace log path and recent lines."""
    info = trace_logger.get_info()
    return {
        **info,
        "lines": trace_logger.read_tail(lines),
    }


@router.get("/api/logs/trace/download")
def download_trace_log(_user=Depends(get_current_user_media)) -> FileResponse:
    """Download the standalone plain-text edgegate_trace.log file."""
    info = trace_logger.get_info()
    path = Path(info["log_file"])
    if not path.is_file():
        trace_logger.log("SYSTEM", "Trace log initialized on download request")
    return FileResponse(
        path=path,
        media_type="text/plain; charset=utf-8",
        filename="edgegate_trace.log",
    )
