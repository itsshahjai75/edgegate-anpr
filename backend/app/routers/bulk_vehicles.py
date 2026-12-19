"""Bulk Excel Vehicle & Resident Import: Template Download, Validation, Inline Fix & Export."""

from __future__ import annotations

import io
import re
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import BulkUploadBatch, BulkUploadItem, ResidentProfile, User, Vehicle
from app.schemas import normalize_plate_text, validate_plate_syntax
from app.security import get_current_user, get_current_user_media, hash_password


router = APIRouter(prefix="/api/vehicles/bulk", tags=["Bulk Excel Import"])

MOBILE_RE = re.compile(r"^\+?\d[\d\s\-]{6,16}$")


class BulkItemUpdateRequest(BaseModel):
    raw_plate: Optional[str] = None
    member_name: Optional[str] = None
    flat_number: Optional[str] = None
    mobile_number: Optional[str] = None
    email: Optional[str] = None
    vehicle_type: Optional[str] = None


def _serialize_item(item: BulkUploadItem) -> dict:
    return {
        "id": item.id,
        "batch_id": item.batch_id,
        "row_number": item.row_number,
        "raw_plate": item.raw_plate,
        "normalized_plate": item.normalized_plate,
        "member_name": item.member_name,
        "flat_number": item.flat_number,
        "mobile_number": item.mobile_number,
        "email": item.email,
        "vehicle_type": item.vehicle_type,
        "validation_status": item.validation_status,
        "error_reason": item.error_reason,
        "is_non_member": item.is_non_member,
        "resolved": item.resolved,
    }


def _serialize_batch(batch: BulkUploadBatch) -> dict:
    items = [i for i in batch.items]
    unresolved = [i for i in items if not i.resolved and i.validation_status != "VALID_MEMBER"]
    return {
        "id": batch.id,
        "filename": batch.filename,
        "total_rows": batch.total_rows,
        "imported_count": batch.imported_count,
        "duplicate_count": batch.duplicate_count,
        "invalid_syntax_count": batch.invalid_syntax_count,
        "missing_fields_count": batch.missing_fields_count,
        "unresolved_count": len(unresolved),
        "uploaded_by": batch.uploaded_by,
        "created_at": batch.created_at.isoformat(),
        "items": [_serialize_item(i) for i in items],
    }


def _create_member_and_vehicle(
    db: Session,
    *,
    norm_plate: str,
    member_name: str,
    flat_number: str,
    mobile_number: str,
    email: Optional[str],
    vehicle_type: str,
) -> None:
    res = (
        db.query(ResidentProfile)
        .filter(
            ResidentProfile.flat_number == flat_number,
            ResidentProfile.mobile_number == mobile_number,
        )
        .first()
    )
    if res is None:
        res = ResidentProfile(
            name=member_name,
            flat_number=flat_number,
            mobile_number=mobile_number,
            email=email or None,
            app_username=mobile_number,
            is_active=True,
        )
        db.add(res)
        db.flush()
        existing_user = db.query(User).filter(User.username == mobile_number).first()
        if existing_user is None:
            db.add(
                User(
                    username=mobile_number,
                    hashed_password=hash_password("1234"),
                    role="resident",
                    resident_id=res.id,
                    is_active=True,
                )
            )
    veh = Vehicle(
        plate_number=norm_plate,
        owner_name=res.name,
        resident_id=res.id,
        flat_number=res.flat_number,
        mobile_number=res.mobile_number,
        email=res.email,
        vehicle_type=vehicle_type or "Car",
        is_member=True,
        plate_syntax_valid=True,
        is_active=True,
    )
    db.add(veh)


def _validate_row(
    db: Session,
    seen_plates: set[str],
    raw_plate: str,
    member_name: str,
    flat_number: str,
    mobile_number: str,
    email: str,
) -> tuple[str, str, str]:
    """Return (validation_status, normalized_plate, error_reason)."""
    missing = []
    if not raw_plate:
        missing.append("Plate Number")
    if not member_name:
        missing.append("Member Name")
    if not flat_number:
        missing.append("Flat Number")
    if not mobile_number:
        missing.append("Mobile Number")
    if missing:
        return "MISSING_FIELDS", normalize_plate_text(raw_plate), f"Missing: {', '.join(missing)}"

    syntax_ok, norm_plate, syntax_err = validate_plate_syntax(raw_plate)
    if not syntax_ok:
        return "INVALID_SYNTAX", norm_plate, syntax_err

    if not MOBILE_RE.match(mobile_number):
        return "INVALID_SYNTAX", norm_plate, "Invalid mobile number format"

    if email and ("@" not in email or "." not in email.split("@")[-1]):
        return "INVALID_SYNTAX", norm_plate, "Invalid email format"

    if norm_plate in seen_plates:
        return "DUPLICATE", norm_plate, f"Duplicate plate '{norm_plate}' inside uploaded Excel file"

    exists_db = db.query(Vehicle.id).filter(Vehicle.plate_number == norm_plate).first()
    if exists_db:
        return "DUPLICATE", norm_plate, f"Plate '{norm_plate}' already exists in database"

    return "VALID_MEMBER", norm_plate, ""


@router.get("/template")
def download_bulk_excel_template(_user=Depends(get_current_user_media)) -> StreamingResponse:
    """Download Excel bulk vehicle/resident entry template."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Vehicle_Bulk_Template"
    headers = [
        "Plate Number",
        "Member Name",
        "Flat Number",
        "Mobile Number",
        "Email",
        "Vehicle Type",
    ]
    ws.append(headers)
    fill = PatternFill(start_color="065F46", end_color="065F46", fill_type="solid")
    font = Font(color="FFFFFF", bold=True)
    for col_idx in range(1, len(headers) + 1):
        c = ws.cell(row=1, column=col_idx)
        c.fill = fill
        c.font = font

    ws.append(["MH12AB1234", "Rahul Sharma", "A-101", "9876543210", "rahul@example.com", "Car"])
    ws.append(["DL3CAB5678", "Priya Patel", "B-402", "9822011223", "priya@example.com", "SUV"])

    for col in ws.columns:
        max_len = max((len(str(c.value or "")) for c in col), default=14)
        ws.column_dimensions[col[0].column_letter].width = max(max_len + 4, 18)

    guide = wb.create_sheet("Instructions")
    guide.append(["EdgeGate ANPR Bulk Vehicle Upload Guide"])
    guide.append(["1. Keep the exact header columns on row 1 of sheet 'Vehicle_Bulk_Template'."])
    guide.append(["2. Plate Number must follow standard format without special symbols (e.g., MH12AB1234)."])
    guide.append(["3. Member Name, Flat Number, and Mobile Number are mandatory to link the Resident App."])
    guide.append(["4. Duplicate, malformed, or incomplete rows are flagged as Non-Member for manual review or export."])

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="EdgeGate_Bulk_Vehicle_Template.xlsx"'},
    )


@router.post("/upload")
async def upload_bulk_excel(
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Upload Excel bulk sheet, import valid members, and track duplicates/invalid rows."""
    raw_bytes = await file.read()
    try:
        wb = load_workbook(io.BytesIO(raw_bytes), data_only=True)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid Excel (.xlsx) file: {exc}") from exc

    ws = wb.active
    rows_iter = list(ws.iter_rows(values_only=True))
    if len(rows_iter) < 2:
        raise HTTPException(status_code=400, detail="Excel sheet contains no data rows")

    raw_headers = [str(h or "").strip().lower() for h in rows_iter[0]]

    def find_col(*aliases: str) -> Optional[int]:
        for idx, h in enumerate(raw_headers):
            for alias in aliases:
                if alias in h:
                    return idx
        return None

    col_plate = find_col("plate", "vehicle no", "number")
    col_name = find_col("member", "owner", "name")
    col_flat = find_col("flat", "unit", "house", "apt")
    col_mobile = find_col("mobile", "phone", "contact")
    col_email = find_col("email", "mail")
    col_type = find_col("type")

    if col_plate is None:
        col_plate, col_name, col_flat, col_mobile, col_email, col_type = 0, 1, 2, 3, 4, 5

    batch = BulkUploadBatch(
        filename=file.filename or "bulk_upload.xlsx",
        uploaded_by=current_user.username,
    )
    db.add(batch)
    db.flush()

    seen_plates: set[str] = set()
    imported_count = 0
    dup_count = 0
    syntax_count = 0
    missing_count = 0
    total_rows = 0

    for row_idx, row_vals in enumerate(rows_iter[1:], start=2):
        def cell_str(idx: Optional[int]) -> str:
            if idx is None or idx >= len(row_vals) or row_vals[idx] is None:
                return ""
            val = row_vals[idx]
            if isinstance(val, float) and val.is_integer():
                return str(int(val))
            return str(val).strip()

        raw_plate = cell_str(col_plate)
        member_name = cell_str(col_name)
        flat_number = cell_str(col_flat)
        mobile_number = cell_str(col_mobile)
        email = cell_str(col_email)
        vehicle_type = cell_str(col_type) or "Car"

        # Skip completely blank trailing Excel rows
        if not any([raw_plate, member_name, flat_number, mobile_number, email]):
            continue

        total_rows += 1
        v_status, norm_plate, reason = _validate_row(
            db, seen_plates, raw_plate, member_name, flat_number, mobile_number, email
        )
        if norm_plate:
            seen_plates.add(norm_plate)

        if v_status == "VALID_MEMBER":
            _create_member_and_vehicle(
                db,
                norm_plate=norm_plate,
                member_name=member_name,
                flat_number=flat_number,
                mobile_number=mobile_number,
                email=email,
                vehicle_type=vehicle_type,
            )
            imported_count += 1
            db.add(
                BulkUploadItem(
                    batch_id=batch.id,
                    row_number=row_idx,
                    raw_plate=raw_plate,
                    normalized_plate=norm_plate,
                    member_name=member_name,
                    flat_number=flat_number,
                    mobile_number=mobile_number,
                    email=email or None,
                    vehicle_type=vehicle_type,
                    validation_status="VALID_MEMBER",
                    error_reason="",
                    is_non_member=False,
                    resolved=True,
                )
            )
        else:
            if v_status == "DUPLICATE":
                dup_count += 1
            elif v_status == "INVALID_SYNTAX":
                syntax_count += 1
            else:
                missing_count += 1

            db.add(
                BulkUploadItem(
                    batch_id=batch.id,
                    row_number=row_idx,
                    raw_plate=raw_plate,
                    normalized_plate=norm_plate,
                    member_name=member_name,
                    flat_number=flat_number,
                    mobile_number=mobile_number,
                    email=email or None,
                    vehicle_type=vehicle_type,
                    validation_status=v_status,
                    error_reason=reason,
                    is_non_member=True,
                    resolved=False,
                )
            )

    batch.total_rows = total_rows
    batch.imported_count = imported_count
    batch.duplicate_count = dup_count
    batch.invalid_syntax_count = syntax_count
    batch.missing_fields_count = missing_count
    db.commit()
    db.refresh(batch)
    return _serialize_batch(batch)


@router.get("/batches/latest", dependencies=[Depends(get_current_user)])
def get_latest_bulk_batch(db: Session = Depends(get_db)) -> Optional[dict]:
    batch = db.query(BulkUploadBatch).order_by(BulkUploadBatch.id.desc()).first()
    if not batch:
        return None
    return _serialize_batch(batch)


@router.get("/batches/{batch_id}", dependencies=[Depends(get_current_user)])
def get_bulk_batch(batch_id: int, db: Session = Depends(get_db)) -> dict:
    batch = db.query(BulkUploadBatch).filter(BulkUploadBatch.id == batch_id).first()
    if not batch:
        raise HTTPException(status_code=404, detail="Bulk upload batch not found")
    return _serialize_batch(batch)


@router.put("/items/{item_id}", dependencies=[Depends(get_current_user)])
def edit_and_revalidate_bulk_item(
    item_id: int,
    payload: BulkItemUpdateRequest,
    db: Session = Depends(get_db),
) -> dict:
    """Admin inline edit for a flagged duplicate/invalid row -> promotes to Member if valid."""
    item = db.query(BulkUploadItem).filter(BulkUploadItem.id == item_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Bulk item not found")

    if payload.raw_plate is not None:
        item.raw_plate = payload.raw_plate.strip()
    if payload.member_name is not None:
        item.member_name = payload.member_name.strip()
    if payload.flat_number is not None:
        item.flat_number = payload.flat_number.strip()
    if payload.mobile_number is not None:
        item.mobile_number = payload.mobile_number.strip()
    if payload.email is not None:
        item.email = payload.email.strip()
    if payload.vehicle_type is not None:
        item.vehicle_type = payload.vehicle_type.strip() or "Car"

    v_status, norm_plate, reason = _validate_row(
        db,
        set(),
        item.raw_plate or "",
        item.member_name or "",
        item.flat_number or "",
        item.mobile_number or "",
        item.email or "",
    )
    item.normalized_plate = norm_plate
    item.validation_status = v_status
    item.error_reason = reason

    if v_status == "VALID_MEMBER":
        _create_member_and_vehicle(
            db,
            norm_plate=norm_plate,
            member_name=item.member_name or "",
            flat_number=item.flat_number or "",
            mobile_number=item.mobile_number or "",
            email=item.email,
            vehicle_type=item.vehicle_type or "Car",
        )
        item.is_non_member = False
        item.resolved = True
        batch = db.query(BulkUploadBatch).filter(BulkUploadBatch.id == item.batch_id).first()
        if batch:
            batch.imported_count += 1

    db.commit()
    db.refresh(item)
    return _serialize_item(item)


@router.delete("/batches/{batch_id}/invalid", dependencies=[Depends(get_current_user)])
def delete_all_invalid_bulk_items(batch_id: int, db: Session = Depends(get_db)) -> dict:
    """Delete all unresolved invalid/duplicate/non-member rows in a batch."""
    deleted = (
        db.query(BulkUploadItem)
        .filter(BulkUploadItem.batch_id == batch_id, BulkUploadItem.resolved.is_(False))
        .delete(synchronize_session=False)
    )
    db.commit()
    return {"status": "deleted", "deleted_count": deleted}


@router.get("/batches/{batch_id}/export-invalid")
def export_invalid_bulk_items(
    batch_id: int,
    _user=Depends(get_current_user_media),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    """Export unresolved/invalid rows (flagged Non-Member) to Excel for member correction & re-upload."""
    items = (
        db.query(BulkUploadItem)
        .filter(BulkUploadItem.batch_id == batch_id, BulkUploadItem.resolved.is_(False))
        .order_by(BulkUploadItem.row_number.asc())
        .all()
    )
    wb = Workbook()
    ws = wb.active
    ws.title = "Fix_And_Reupload"
    headers = [
        "Plate Number",
        "Member Name",
        "Flat Number",
        "Mobile Number",
        "Email",
        "Vehicle Type",
        "Issue Status (Non-Member)",
        "Error Details",
    ]
    ws.append(headers)
    fill = PatternFill(start_color="991B1B", end_color="991B1B", fill_type="solid")
    font = Font(color="FFFFFF", bold=True)
    for col_idx in range(1, len(headers) + 1):
        c = ws.cell(row=1, column=col_idx)
        c.fill = fill
        c.font = font

    for item in items:
        ws.append(
            [
                item.raw_plate or "",
                item.member_name or "",
                item.flat_number or "",
                item.mobile_number or "",
                item.email or "",
                item.vehicle_type or "Car",
                item.validation_status,
                item.error_reason or "",
            ]
        )

    for col in ws.columns:
        max_len = max((len(str(c.value or "")) for c in col), default=14)
        ws.column_dimensions[col[0].column_letter].width = min(max_len + 4, 36)

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="EdgeGate_Invalid_Rows_Batch_{batch_id}.xlsx"'},
    )
