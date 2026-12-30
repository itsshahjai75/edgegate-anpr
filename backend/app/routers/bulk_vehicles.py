"""Bulk Excel & CSV/Text Vehicle/Resident Import: Template Download, Partial Import, Duplicate Replace/Skip & Export."""

from __future__ import annotations

import csv
import io
import re
import threading
import time
import uuid
from typing import Any, Callable, Literal, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import SessionLocal, get_db
from app.models import AuditLog, BulkUploadBatch, BulkUploadItem, ResidentProfile, User, Vehicle
from app.schemas import normalize_plate_text, validate_plate_syntax
from app.security import get_current_user, get_current_user_media, hash_password
from app.services.trace_logger import trace_logger
from app.services.ws_hub import to_iso_utc


router = APIRouter(prefix="/api/vehicles/bulk", tags=["Bulk Excel & CSV Import"])

MOBILE_RE = re.compile(r"^\+?\d[\d\s\-]{5,18}$")
LOOKS_LIKE_PLATE_RE = re.compile(r"^[A-Z0-9\-\s]{4,24}$")

_BULK_JOBS_LOCK = threading.Lock()
_BULK_JOBS: dict[str, dict[str, Any]] = {}


def _set_bulk_job(job_id: str, **updates: Any) -> dict[str, Any]:
    with _BULK_JOBS_LOCK:
        job = _BULK_JOBS.setdefault(job_id, {"job_id": job_id, "created_at": time.monotonic()})
        job.update(updates)
        # Prune finished jobs older than 30 minutes
        now_m = time.monotonic()
        stale = [
            jid
            for jid, jdata in _BULK_JOBS.items()
            if jid != job_id
            and jdata.get("status") in ("COMPLETED", "FAILED")
            and (now_m - float(jdata.get("created_at", now_m))) > 1800.0
        ]
        for jid in stale:
            _BULK_JOBS.pop(jid, None)
        return dict(job)


class BulkItemUpdateRequest(BaseModel):
    raw_plate: Optional[str] = None
    member_name: Optional[str] = None
    flat_number: Optional[str] = None
    mobile_number: Optional[str] = None
    email: Optional[str] = None
    vehicle_type: Optional[str] = None


class BulkTextUploadRequest(BaseModel):
    text: str = Field(..., min_length=1)
    column_order: Literal["auto", "plate_flat", "flat_plate"] = "auto"
    duplicate_action: Literal["ask", "replace", "skip"] = "ask"


class ResolveDuplicatesRequest(BaseModel):
    action: Literal["replace", "skip"]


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


def _serialize_batch(batch: BulkUploadBatch, *, replaced_count: int = 0, skipped_count: int = 0) -> dict:
    items = [i for i in batch.items]
    unresolved = [i for i in items if not i.resolved and i.validation_status != "VALID_MEMBER"]
    duplicates_pending = [
        _serialize_item(i)
        for i in items
        if i.validation_status == "DUPLICATE" and not i.resolved
    ]
    failed_items = [
        _serialize_item(i)
        for i in items
        if not i.resolved and i.validation_status != "VALID_MEMBER"
    ]
    return {
        "id": batch.id,
        "filename": batch.filename,
        "total_rows": batch.total_rows,
        "imported_count": batch.imported_count,
        "replaced_count": replaced_count,
        "skipped_count": skipped_count,
        "duplicate_count": batch.duplicate_count,
        "pending_duplicate_count": len(duplicates_pending),
        "invalid_syntax_count": batch.invalid_syntax_count,
        "missing_fields_count": batch.missing_fields_count,
        "unresolved_count": len(unresolved),
        "uploaded_by": batch.uploaded_by,
        "created_at": to_iso_utc(batch.created_at),
        "message": (
            f"{batch.imported_count}/{batch.total_rows} entries added successfully"
            + (f"; {len(unresolved)} row(s) need attention." if unresolved else ".")
        ),
        "items": [_serialize_item(i) for i in items],
        "failed_items": failed_items,
        "duplicates": duplicates_pending,
    }


def _pick_unique_username(db: Session, base: str, known_usernames: Optional[set[str]] = None) -> str:
    clean = re.sub(r"[^A-Za-z0-9_.\-]", "", (base or "").strip()) or "resident"
    cand = clean
    idx = 1
    if known_usernames is not None:
        while cand in known_usernames:
            idx += 1
            cand = f"{clean}_{idx}"
        known_usernames.add(cand)
        return cand
    while (
        db.query(ResidentProfile.id).filter(ResidentProfile.app_username == cand).first() is not None
        or db.query(User.id).filter(User.username == cand).first() is not None
    ):
        idx += 1
        cand = f"{clean}_{idx}"
    return cand


def _create_or_update_member_and_vehicle(
    db: Session,
    *,
    norm_plate: str,
    member_name: str,
    flat_number: str,
    mobile_number: str,
    email: Optional[str],
    vehicle_type: str,
    replace_existing: bool = False,
    prehashed_default_pw: Optional[str] = None,
    known_usernames: Optional[set[str]] = None,
    resident_cache: Optional[dict[tuple[str, str], ResidentProfile]] = None,
) -> bool:
    """Create or safely update Vehicle + ResidentProfile without UNIQUE constraint crashes."""
    clean_flat = (flat_number or "").strip()
    clean_mobile = (mobile_number or "").strip()
    clean_name = (member_name or "").strip() or f"Flat {clean_flat}"
    clean_email = (email or "").strip() or None
    clean_type = (vehicle_type or "").strip() or "Car"

    res: Optional[ResidentProfile] = None
    if resident_cache is not None:
        if clean_mobile:
            res = resident_cache.get(("m", clean_flat, clean_mobile))
        if res is None:
            res = resident_cache.get(("n", clean_flat, clean_name))
    if res is None and clean_mobile:
        res = (
            db.query(ResidentProfile)
            .filter(
                ResidentProfile.flat_number == clean_flat,
                ResidentProfile.mobile_number == clean_mobile,
            )
            .first()
        )
    if res is None:
        res = (
            db.query(ResidentProfile)
            .filter(
                ResidentProfile.flat_number == clean_flat,
                ResidentProfile.name == clean_name,
            )
            .first()
        )

    if res is None:
        uniq_username = _pick_unique_username(
            db, clean_mobile or norm_plate or f"flat_{clean_flat}", known_usernames=known_usernames
        )
        res = ResidentProfile(
            name=clean_name,
            flat_number=clean_flat,
            mobile_number=clean_mobile,
            email=clean_email,
            app_username=uniq_username,
            is_active=True,
        )
        db.add(res)
        db.flush()
        db.add(
            User(
                username=uniq_username,
                hashed_password=prehashed_default_pw or hash_password("1234"),
                role="resident",
                resident_id=res.id,
                is_active=True,
            )
        )
    else:
        if member_name.strip():
            res.name = clean_name
        if clean_mobile and not res.mobile_number:
            res.mobile_number = clean_mobile
        if clean_email:
            res.email = clean_email

    if resident_cache is not None and res is not None:
        if res.mobile_number:
            resident_cache[("m", clean_flat, res.mobile_number)] = res
        resident_cache[("n", clean_flat, res.name)] = res

    existing_veh = db.query(Vehicle).filter(Vehicle.plate_number == norm_plate).first()
    if existing_veh is not None:
        if not replace_existing:
            return False
        existing_veh.owner_name = res.name
        existing_veh.resident_id = res.id
        existing_veh.flat_number = clean_flat
        existing_veh.mobile_number = clean_mobile or existing_veh.mobile_number
        existing_veh.email = clean_email or existing_veh.email
        existing_veh.vehicle_type = clean_type
        existing_veh.is_member = True
        existing_veh.is_active = True
        existing_veh.plate_syntax_valid = True
        return True

    db.add(
        Vehicle(
            plate_number=norm_plate,
            owner_name=res.name,
            resident_id=res.id,
            flat_number=clean_flat,
            mobile_number=clean_mobile or None,
            email=clean_email,
            vehicle_type=clean_type,
            is_member=True,
            plate_syntax_valid=True,
            is_active=True,
        )
    )
    return True


def _validate_row(
    db: Session,
    seen_plates: set[str],
    raw_plate: str,
    member_name: str,
    flat_number: str,
    mobile_number: str,
    email: str,
    existing_plates: Optional[set[str]] = None,
) -> tuple[str, str, str]:
    """Validate row requiring ONLY Plate Number & Flat Number (all other fields optional)."""
    missing = []
    if not (raw_plate or "").strip():
        missing.append("Plate Number")
    if not (flat_number or "").strip():
        missing.append("Flat Number")
    if missing:
        return (
            "MISSING_FIELDS",
            normalize_plate_text(raw_plate),
            f"Missing required field(s): {', '.join(missing)} "
            f"(plate='{raw_plate or '-'}', flat='{flat_number or '-'}')",
        )

    syntax_ok, norm_plate, syntax_err = validate_plate_syntax(raw_plate)
    if not syntax_ok:
        return "INVALID_SYNTAX", norm_plate, syntax_err

    clean_mobile = (mobile_number or "").strip()
    if clean_mobile and not MOBILE_RE.match(clean_mobile):
        return (
            "INVALID_SYNTAX",
            norm_plate,
            f"Plate {norm_plate} ({member_name or flat_number}): Invalid mobile number '{clean_mobile}' (expected digits, optional + or -)",
        )

    clean_email = (email or "").strip()
    if clean_email and ("@" not in clean_email or "." not in clean_email.split("@")[-1]):
        return (
            "INVALID_SYNTAX",
            norm_plate,
            f"Plate {norm_plate} ({member_name or flat_number}): Invalid email format '{clean_email}'",
        )

    if norm_plate in seen_plates:
        return (
            "DUPLICATE",
            norm_plate,
            f"Plate '{norm_plate}' appears more than once in this uploaded sheet",
        )

    if existing_plates is not None:
        exists_db = norm_plate in existing_plates
    else:
        exists_db = db.query(Vehicle.id).filter(Vehicle.plate_number == norm_plate).first() is not None
    if exists_db:
        return (
            "DUPLICATE",
            norm_plate,
            f"Plate '{norm_plate}' is already registered in the system",
        )

    return "VALID_MEMBER", norm_plate, ""


def _process_parsed_rows(
    db: Session,
    *,
    filename: str,
    username: str,
    parsed_rows: list[dict[str, Any]],
    duplicate_action: str = "ask",
    progress_cb: Optional[Callable[[int, int, str, int], None]] = None,
) -> dict:
    """Validate and partially import every valid row, preserving bad rows in BulkUploadBatch."""
    batch = BulkUploadBatch(
        filename=filename,
        uploaded_by=username,
    )
    db.add(batch)
    db.flush()

    # Pre-compute default bcrypt hash once & preload lookups to prevent >60s timeouts on large sheets
    prehashed_pw = hash_password("1234")
    existing_plates: set[str] = {
        str(p[0]) for p in db.query(Vehicle.plate_number).all() if p and p[0]
    }
    known_usernames: set[str] = {
        str(r[0]) for r in db.query(ResidentProfile.app_username).all() if r and r[0]
    } | {str(u[0]) for u in db.query(User.username).all() if u and u[0]}
    resident_cache: dict[tuple[str, str], ResidentProfile] = {}

    seen_plates: set[str] = set()
    imported_count = 0
    replaced_count = 0
    skipped_count = 0
    dup_count = 0
    syntax_count = 0
    missing_count = 0
    total_rows = 0
    non_empty_total = max(1, sum(1 for e in parsed_rows if any([e.get("raw_plate"), e.get("member_name"), e.get("flat_number"), e.get("mobile_number"), e.get("email")])))

    for idx_pos, entry in enumerate(parsed_rows):
        row_idx = int(entry["row_number"])
        raw_plate = str(entry.get("raw_plate") or "").strip()
        member_name = str(entry.get("member_name") or "").strip()
        flat_number = str(entry.get("flat_number") or "").strip()
        mobile_number = str(entry.get("mobile_number") or "").strip()
        email = str(entry.get("email") or "").strip()
        vehicle_type = str(entry.get("vehicle_type") or "").strip() or "Car"

        if not any([raw_plate, member_name, flat_number, mobile_number, email]):
            continue

        total_rows += 1
        if progress_cb and (total_rows == 1 or total_rows % 10 == 0 or idx_pos == len(parsed_rows) - 1):
            progress_cb(
                total_rows,
                non_empty_total,
                f"Processing row {total_rows} of {non_empty_total} ({raw_plate or flat_number or 'entry'})",
                imported_count,
            )
        v_status, norm_plate, reason = _validate_row(
            db,
            seen_plates,
            raw_plate,
            member_name,
            flat_number,
            mobile_number,
            email,
            existing_plates=existing_plates,
        )
        in_sheet_dup = norm_plate in seen_plates
        if norm_plate:
            seen_plates.add(norm_plate)

        if v_status == "DUPLICATE" and not in_sheet_dup and duplicate_action in ("replace", "skip"):
            if duplicate_action == "replace":
                try:
                    with db.begin_nested():
                        _create_or_update_member_and_vehicle(
                            db,
                            norm_plate=norm_plate,
                            member_name=member_name,
                            flat_number=flat_number,
                            mobile_number=mobile_number,
                            email=email,
                            vehicle_type=vehicle_type,
                            replace_existing=True,
                            prehashed_default_pw=prehashed_pw,
                            known_usernames=known_usernames,
                            resident_cache=resident_cache,
                        )
                    existing_plates.add(norm_plate)
                    replaced_count += 1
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
                    continue
                except Exception as exc:
                    v_status = "INVALID_SYNTAX"
                    reason = f"Failed replacing plate '{norm_plate}': {exc}"
            else:
                skipped_count += 1
                dup_count += 1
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
                        validation_status="SKIPPED_DUPLICATE",
                        error_reason=f"Skipped duplicate plate '{norm_plate}'",
                        is_non_member=False,
                        resolved=True,
                    )
                )
                continue

        if v_status == "VALID_MEMBER":
            try:
                with db.begin_nested():
                    _create_or_update_member_and_vehicle(
                        db,
                        norm_plate=norm_plate,
                        member_name=member_name,
                        flat_number=flat_number,
                        mobile_number=mobile_number,
                        email=email,
                        vehicle_type=vehicle_type,
                        replace_existing=False,
                        prehashed_default_pw=prehashed_pw,
                        known_usernames=known_usernames,
                        resident_cache=resident_cache,
                    )
                existing_plates.add(norm_plate)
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
                continue
            except Exception as exc:
                v_status = "INVALID_SYNTAX"
                reason = f"Could not save plate '{norm_plate}': {exc}"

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

    db.add(
        AuditLog(
            username=username,
            action="BULK_UPLOAD",
            details=(
                f"File='{filename}' total={total_rows} imported={imported_count} "
                f"duplicates={dup_count} invalid={syntax_count} missing={missing_count}"
            ),
        )
    )
    db.commit()
    db.refresh(batch)
    trace_logger.log(
        "BULK_IMPORT",
        f"User='{username}' file='{filename}' imported={imported_count}/{total_rows} "
        f"duplicates={dup_count} invalid={syntax_count} missing={missing_count}",
    )
    from app.services.ws_hub import ws_hub

    ws_hub.broadcast_sync("vehicles", "bulk_imported", extra={"imported_count": imported_count})
    ws_hub.broadcast_sync("residents", "bulk_imported", extra={"imported_count": imported_count})
    return _serialize_batch(batch, replaced_count=replaced_count, skipped_count=skipped_count)


@router.get("/template")
def download_bulk_excel_template(_user=Depends(get_current_user_media)) -> StreamingResponse:
    """Download Excel bulk vehicle/resident entry template."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Vehicle_Bulk_Template"
    headers = [
        "Plate Number *",
        "Member Name (Optional)",
        "Flat Number *",
        "Mobile Number (Optional)",
        "Email (Optional)",
        "Vehicle Type (Optional)",
    ]
    ws.append(headers)
    fill = PatternFill(start_color="065F46", end_color="065F46", fill_type="solid")
    font = Font(color="FFFFFF", bold=True)
    for col_idx in range(1, len(headers) + 1):
        c = ws.cell(row=1, column=col_idx)
        c.fill = fill
        c.font = font

    ws.append(["MH12AB1234", "Rahul Sharma", "A-101", "9876543210", "rahul@example.com", "4-Wheeler"])
    ws.append(["GJ01BK2020", "", "B-402", "", "", "2-Wheeler"])

    for col in ws.columns:
        max_len = max((len(str(c.value or "")) for c in col), default=14)
        ws.column_dimensions[col[0].column_letter].width = max(max_len + 4, 22)

    guide = wb.create_sheet("Instructions")
    guide.append(["EdgeGate ANPR Bulk Vehicle & Member Import Guide"])
    guide.append(["1. Only Plate Number and Flat Number are mandatory. All other columns are optional."])
    guide.append(["2. Any alphanumeric central, state, BH, or custom number plate format is supported."])
    guide.append(["3. Valid entries import immediately even if some rows have errors; bad rows are listed clearly for review."])
    guide.append(["4. Duplicates prompt you to either Replace existing records or Skip them."])

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="EdgeGate_Bulk_Vehicle_Template.xlsx"'},
    )


def _parse_excel_or_csv_bytes(raw_bytes: bytes, filename: str) -> tuple[str, list[dict[str, Any]]]:
    """Parse uploaded .xlsx/.xlsm/.csv bytes into normalized row dicts."""
    if not raw_bytes:
        raise ValueError("Uploaded file is empty.")

    fname = (filename or "bulk_upload.xlsx").strip()
    lower_name = fname.lower()
    rows_iter: list[tuple[Any, ...]] = []

    if lower_name.endswith(".csv"):
        try:
            text_data = raw_bytes.decode("utf-8-sig", errors="replace")
            reader = csv.reader(io.StringIO(text_data))
            rows_iter = [tuple(r) for r in reader]
        except Exception as exc:
            raise ValueError(f"Could not read CSV file: {exc}") from exc
    else:
        try:
            wb = load_workbook(io.BytesIO(raw_bytes), data_only=True, read_only=True)
            ws = wb.active
            if ws is None:
                raise ValueError("Workbook has no active worksheet")
            rows_iter = [tuple(r) for r in ws.iter_rows(values_only=True)]
            wb.close()
        except Exception as exc:
            raise ValueError(
                f"Could not open '{fname}' as an Excel (.xlsx) or CSV file. "
                f"Please save as .xlsx or .csv and retry. ({exc})"
            ) from exc

    if len(rows_iter) < 2:
        raise ValueError("Sheet contains no data rows below the header. Please add at least 1 vehicle row.")

    raw_headers = [str(h or "").strip().lower() for h in rows_iter[0]]

    def find_col(*aliases: str) -> Optional[int]:
        for idx, h in enumerate(raw_headers):
            for alias in aliases:
                if alias in h:
                    return idx
        return None

    col_plate = find_col("plate", "vehicle no", "veh", "reg", "number")
    col_name = find_col("member", "owner", "name", "resident")
    col_flat = find_col("flat", "unit", "house", "apt", "block")
    col_mobile = find_col("mobile", "phone", "contact", "tel")
    col_email = find_col("email", "mail")
    col_type = find_col("type", "wheeler")

    if col_plate is None and col_flat is None:
        if len(raw_headers) == 2:
            col_plate, col_flat = 0, 1
            col_name = col_mobile = col_email = col_type = None
        else:
            col_plate, col_name, col_flat, col_mobile, col_email, col_type = 0, 1, 2, 3, 4, 5

    def cell_str(row_vals: tuple[Any, ...], idx: Optional[int]) -> str:
        if idx is None or idx >= len(row_vals) or row_vals[idx] is None:
            return ""
        val = row_vals[idx]
        if isinstance(val, float) and val.is_integer():
            return str(int(val))
        return str(val).strip()

    parsed_rows: list[dict[str, Any]] = []
    for row_idx, row_vals in enumerate(rows_iter[1:], start=2):
        parsed_rows.append(
            {
                "row_number": row_idx,
                "raw_plate": cell_str(row_vals, col_plate),
                "member_name": cell_str(row_vals, col_name),
                "flat_number": cell_str(row_vals, col_flat),
                "mobile_number": cell_str(row_vals, col_mobile),
                "email": cell_str(row_vals, col_email),
                "vehicle_type": cell_str(row_vals, col_type) or "Car",
            }
        )
    return fname, parsed_rows


def _parse_text_csv_payload(payload: BulkTextUploadRequest) -> list[dict[str, Any]]:
    """Parse pasted text/CSV rows into normalized bulk row dicts."""
    lines = payload.text.replace("\r\n", "\n").split("\n")
    parsed_rows: list[dict[str, Any]] = []
    for line_no, raw_line in enumerate(lines, start=1):
        cleaned_line = raw_line.strip().rstrip(",").strip()
        if not cleaned_line:
            continue
        low = cleaned_line.lower()
        if line_no == 1 and ("plate" in low or "flat" in low) and not any(c.isdigit() for c in low):
            continue
        if "," in cleaned_line:
            parts = [p.strip() for p in cleaned_line.split(",")]
        elif "\t" in cleaned_line:
            parts = [p.strip() for p in cleaned_line.split("\t")]
        else:
            parts = [p.strip() for p in cleaned_line.split()]
        p0 = parts[0] if len(parts) >= 1 else ""
        p1 = parts[1] if len(parts) >= 2 else ""
        p2 = parts[2] if len(parts) >= 3 else ""
        p3 = parts[3] if len(parts) >= 4 else ""
        p4 = parts[4] if len(parts) >= 5 else ""
        if payload.column_order == "flat_plate":
            raw_flat, raw_plate = p0, p1
        elif payload.column_order == "plate_flat":
            raw_plate, raw_flat = p0, p1
        else:
            p0_clean = normalize_plate_text(p0)
            p1_clean = normalize_plate_text(p1)
            if p1 and LOOKS_LIKE_PLATE_RE.match(p1.upper()) and len(p1_clean) >= 6 and len(p0_clean) <= 5:
                raw_flat, raw_plate = p0, p1
            else:
                raw_plate, raw_flat = p0, p1
        parsed_rows.append(
            {
                "row_number": line_no,
                "raw_plate": raw_plate,
                "flat_number": raw_flat,
                "member_name": p2,
                "mobile_number": p3,
                "email": p4,
                "vehicle_type": "Car",
            }
        )
    if not parsed_rows:
        raise ValueError("No entries found. Paste at least one line such as: GJ01AB1234, A-101")
    return parsed_rows


def _run_bulk_job(
    job_id: str,
    *,
    filename: str,
    username: str,
    parsed_rows: list[dict[str, Any]],
    duplicate_action: str,
) -> None:
    try:
        total_est = max(1, len(parsed_rows))
        _set_bulk_job(
            job_id,
            status="IMPORTING",
            percent=20,
            processed=0,
            total=total_est,
            phase=f"Validating & saving {total_est} rows...",
        )

        def on_progress(done: int, total: int, phase_txt: str, imported_so_far: int) -> None:
            pct = min(96, 20 + int((done / max(1, total)) * 76))
            _set_bulk_job(
                job_id,
                percent=pct,
                processed=done,
                total=total,
                imported_count=imported_so_far,
                phase=phase_txt,
            )

        with SessionLocal() as db:
            result = _process_parsed_rows(
                db,
                filename=filename,
                username=username,
                parsed_rows=parsed_rows,
                duplicate_action=duplicate_action,
                progress_cb=on_progress,
            )
        _set_bulk_job(
            job_id,
            status="COMPLETED",
            percent=100,
            processed=result.get("total_rows", len(parsed_rows)),
            total=result.get("total_rows", len(parsed_rows)),
            imported_count=result.get("imported_count", 0),
            phase=f"Completed: {result.get('imported_count', 0)} imported",
            result=result,
        )
    except Exception as exc:
        trace_logger.log("BULK_IMPORT", f"Background bulk upload failed: {exc}", level="ERROR")
        _set_bulk_job(
            job_id,
            status="FAILED",
            percent=100,
            phase=f"Upload failed: {exc}",
            error=str(exc),
        )


@router.get("/jobs/{job_id}")
def get_bulk_upload_job(
    job_id: str,
    _user: User = Depends(get_current_user),
) -> dict:
    """Poll real-time percentage progress for an asynchronous bulk import job."""
    with _BULK_JOBS_LOCK:
        job = _BULK_JOBS.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Upload progress job not found or expired.")
        return dict(job)


@router.post("/upload-start")
async def start_bulk_excel_upload(
    file: UploadFile = File(...),
    duplicate_action: Literal["ask", "replace", "skip"] = Query(default="ask"),
    current_user: User = Depends(get_current_user),
) -> dict:
    """Start bulk Excel/CSV import immediately in the background with live progress polling (zero 60s timeout)."""
    raw_bytes = await file.read()
    try:
        fname, parsed_rows = _parse_excel_or_csv_bytes(raw_bytes, file.filename or "bulk_upload.xlsx")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    job_id = uuid.uuid4().hex
    job = _set_bulk_job(
        job_id,
        status="PARSING",
        percent=15,
        processed=0,
        total=len(parsed_rows),
        imported_count=0,
        filename=fname,
        phase=f"Parsed {len(parsed_rows)} rows from {fname}. Starting database import...",
        result=None,
        error=None,
    )
    threading.Thread(
        target=_run_bulk_job,
        args=(job_id,),
        kwargs={
            "filename": fname,
            "username": current_user.username,
            "parsed_rows": parsed_rows,
            "duplicate_action": duplicate_action,
        },
        name=f"bulk-import-{job_id[:6]}",
        daemon=True,
    ).start()
    return job


@router.post("/text-upload-start")
def start_bulk_text_upload(
    payload: BulkTextUploadRequest,
    current_user: User = Depends(get_current_user),
) -> dict:
    """Start pasted text/CSV bulk import with live progress tracking."""
    try:
        parsed_rows = _parse_text_csv_payload(payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    job_id = uuid.uuid4().hex
    job = _set_bulk_job(
        job_id,
        status="PARSING",
        percent=15,
        processed=0,
        total=len(parsed_rows),
        imported_count=0,
        filename="pasted_csv_text.csv",
        phase=f"Parsed {len(parsed_rows)} pasted lines. Starting database import...",
        result=None,
        error=None,
    )
    threading.Thread(
        target=_run_bulk_job,
        args=(job_id,),
        kwargs={
            "filename": "pasted_csv_text.csv",
            "username": current_user.username,
            "parsed_rows": parsed_rows,
            "duplicate_action": payload.duplicate_action,
        },
        name=f"bulk-text-{job_id[:6]}",
        daemon=True,
    ).start()
    return job


@router.post("/upload")
async def upload_bulk_excel(
    file: UploadFile = File(...),
    duplicate_action: Literal["ask", "replace", "skip"] = Query(default="ask"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Upload Excel (.xlsx/.xlsm) or CSV bulk sheet, partially import valid rows, and return itemized issues."""
    raw_bytes = await file.read()
    try:
        fname, parsed_rows = _parse_excel_or_csv_bytes(raw_bytes, file.filename or "bulk_upload.xlsx")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return _process_parsed_rows(
        db,
        filename=fname,
        username=current_user.username,
        parsed_rows=parsed_rows,
        duplicate_action=duplicate_action,
    )


@router.post("/text-upload")
def upload_bulk_text_csv(
    payload: BulkTextUploadRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Quick copy-paste CSV/text upload (e.g., 'gj013ab1234 a-101,' or 'plate, flat, name, mobile')."""
    try:
        parsed_rows = _parse_text_csv_payload(payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return _process_parsed_rows(
        db,
        filename="pasted_csv_text.csv",
        username=current_user.username,
        parsed_rows=parsed_rows,
        duplicate_action=payload.duplicate_action,
    )


@router.post("/batches/{batch_id}/resolve-duplicates")
def resolve_batch_duplicates(
    batch_id: int,
    payload: ResolveDuplicatesRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Resolve pending DUPLICATE rows in a batch by replacing existing records or skipping them."""
    batch = db.query(BulkUploadBatch).filter(BulkUploadBatch.id == batch_id).first()
    if not batch:
        raise HTTPException(status_code=404, detail="Bulk upload batch not found")

    dup_items = (
        db.query(BulkUploadItem)
        .filter(
            BulkUploadItem.batch_id == batch_id,
            BulkUploadItem.validation_status == "DUPLICATE",
            BulkUploadItem.resolved.is_(False),
        )
        .all()
    )
    replaced = 0
    skipped = 0
    for item in dup_items:
        norm_p = item.normalized_plate or normalize_plate_text(item.raw_plate or "")
        if payload.action == "replace" and norm_p:
            try:
                with db.begin_nested():
                    _create_or_update_member_and_vehicle(
                        db,
                        norm_plate=norm_p,
                        member_name=item.member_name or "",
                        flat_number=item.flat_number or "N/A",
                        mobile_number=item.mobile_number or "",
                        email=item.email,
                        vehicle_type=item.vehicle_type or "Car",
                        replace_existing=True,
                    )
                item.validation_status = "VALID_MEMBER"
                item.error_reason = ""
                item.is_non_member = False
                item.resolved = True
                replaced += 1
            except Exception as exc:
                item.error_reason = f"Replace failed for '{norm_p}': {exc}"
        else:
            item.validation_status = "SKIPPED_DUPLICATE"
            item.error_reason = f"Skipped duplicate plate '{norm_p}'"
            item.is_non_member = False
            item.resolved = True
            skipped += 1

    batch.imported_count = (batch.imported_count or 0) + replaced
    db.add(
        AuditLog(
            username=current_user.username,
            action="BULK_DUPLICATE_RESOLUTION",
            details=f"Batch #{batch_id} action={payload.action} replaced={replaced} skipped={skipped}",
        )
    )
    db.commit()
    db.refresh(batch)
    from app.services.ws_hub import ws_hub

    ws_hub.broadcast_sync("vehicles", "bulk_resolved", entity_id=batch_id)
    ws_hub.broadcast_sync("residents", "bulk_resolved", entity_id=batch_id)
    return _serialize_batch(batch, replaced_count=replaced, skipped_count=skipped)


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
        _create_or_update_member_and_vehicle(
            db,
            norm_plate=norm_plate,
            member_name=item.member_name or "",
            flat_number=item.flat_number or "",
            mobile_number=item.mobile_number or "",
            email=item.email,
            vehicle_type=item.vehicle_type or "Car",
            replace_existing=False,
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
