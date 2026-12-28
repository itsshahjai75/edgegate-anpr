"""Analysis Tab Queries, Multi-Criteria Filtering, Sorting, and Excel/PDF Report Exports."""

from __future__ import annotations

import io
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from fpdf import FPDF
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import AuditLog, ScanLog, User, Vehicle
from app.routers.scans import compute_log_tag, serialize_scan_row
from app.security import get_current_user, get_current_user_media
from app.services.brand_recognizer import normalize_vehicle_brand_label
from app.services.retention_manager import retention_manager


router = APIRouter(prefix="/api/analysis", tags=["Analysis & Reports"])


def _parse_date(val: Optional[str], end_of_day: bool = False) -> Optional[datetime]:
    """Parse UI local date/datetime string into naive UTC datetime for SQLite ScanLog comparison."""
    if not val:
        return None
    raw = val.strip()
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is not None:
            return dt.astimezone(timezone.utc).replace(tzinfo=None)
        if len(raw) <= 10 and end_of_day:
            dt = dt.replace(hour=23, minute=59, second=59, microsecond=999999)
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    except ValueError:
        return None


def _apply_analysis_filters(
    db: Session,
    *,
    plate: Optional[str],
    flat: Optional[str],
    member: Optional[str],
    status: Optional[str],
    trigger_tag: Optional[str] = None,
    vehicle_type: Optional[str] = None,
    vehicle_brand: Optional[str] = None,
    camera_type: Optional[str],
    camera_id: Optional[int],
    date_from: Optional[str],
    date_to: Optional[str],
    time_from: Optional[str],
    time_to: Optional[str],
    search: Optional[str],
    sort: str,
) -> list[ScanLog]:
    query = db.query(ScanLog)

    if plate:
        query = query.filter(ScanLog.detected_text.ilike(f"%{plate.strip().upper()}%"))
    if flat:
        query = query.filter(ScanLog.flat_number.ilike(f"%{flat.strip()}%"))
    if member:
        query = query.filter(ScanLog.member_name.ilike(f"%{member.strip()}%"))
    if camera_id is not None:
        query = query.filter(ScanLog.camera_id == camera_id)
    if camera_type and camera_type.upper() in ("ENTRY", "EXIT"):
        query = query.filter(ScanLog.camera_type == camera_type.upper())
    if vehicle_type and vehicle_type.strip().lower() != "all":
        query = query.filter(ScanLog.vehicle_type == vehicle_type.strip())
    if vehicle_brand and vehicle_brand.strip().lower() != "all":
        query = query.filter(ScanLog.vehicle_brand == vehicle_brand.strip())

    dt_from = _parse_date(date_from, end_of_day=False)
    dt_to = _parse_date(date_to, end_of_day=True)
    if dt_from:
        query = query.filter(ScanLog.timestamp >= dt_from)
    if dt_to:
        query = query.filter(ScanLog.timestamp <= dt_to)

    if status:
        st = status.strip().lower()
        if st == "verified":
            query = query.filter(ScanLog.is_verified.is_(True))
        elif st == "unverified":
            query = query.filter(ScanLog.is_verified.is_(False))
        elif st == "green":
            query = query.filter(ScanLog.verification_tier == "GREEN_AUTO")
        elif st == "yellow":
            query = query.filter(ScanLog.verification_tier == "YELLOW_GUARD")
        elif st == "red":
            query = query.filter(ScanLog.verification_tier == "RED_DENIED")
        elif st == "pending_confirm":
            query = query.filter(ScanLog.scan_status == "PENDING_GUARD_CONFIRM")
        elif st in ("reverse", "all_reverse"):
            query = query.filter(
                or_(
                    ScanLog.scan_status == "REVERSE_UNVERIFIED",
                    ScanLog.guard_action.ilike("REVERSE_%"),
                )
            )
        elif st == "ir_remote":
            query = query.filter(ScanLog.guard_action == "REVERSE_IR_REMOTE")
        elif st == "manual_open":
            query = query.filter(ScanLog.guard_action == "REVERSE_MANUAL_OPEN")
        elif st == "reverse_unverified":
            query = query.filter(ScanLog.scan_status == "REVERSE_UNVERIFIED")
        elif st == "guard_confirmed":
            query = query.filter(ScanLog.guard_action == "GUARD_CONFIRMED")

    if trigger_tag and trigger_tag.strip().lower() != "all":
        tag_val = trigger_tag.strip().lower()
        if tag_val == "all_reverse":
            query = query.filter(
                or_(
                    ScanLog.scan_status == "REVERSE_UNVERIFIED",
                    ScanLog.guard_action.ilike("REVERSE_%"),
                    ScanLog.guard_action == "GUARD_CONFIRMED",
                )
            )
        elif tag_val == "ir_remote":
            query = query.filter(ScanLog.guard_action == "REVERSE_IR_REMOTE")
        elif tag_val == "manual_open":
            query = query.filter(ScanLog.guard_action == "REVERSE_MANUAL_OPEN")
        elif tag_val == "reverse_unverified":
            query = query.filter(ScanLog.scan_status == "REVERSE_UNVERIFIED")
        elif tag_val == "guard_confirmed":
            query = query.filter(ScanLog.guard_action == "GUARD_CONFIRMED")
        elif tag_val == "auto_anpr":
            query = query.filter(ScanLog.scan_status.in_(["AUTHORIZED_PLATE", "AUTHORIZED_LOGO"]))
        elif tag_val == "denied":
            query = query.filter(ScanLog.scan_status == "DENIED")

    if search:
        term = f"%{search.strip()}%"
        query = query.filter(
            or_(
                ScanLog.detected_text.ilike(term),
                ScanLog.member_name.ilike(term),
                ScanLog.flat_number.ilike(term),
                ScanLog.camera_name.ilike(term),
                ScanLog.matched_company.ilike(term),
            )
        )

    sort_map = {
        "recent": [ScanLog.timestamp.desc(), ScanLog.id.desc()],
        "oldest": [ScanLog.timestamp.asc(), ScanLog.id.asc()],
        "member_asc": [func.coalesce(ScanLog.member_name, "zzz").asc(), ScanLog.timestamp.desc()],
        "member_desc": [func.coalesce(ScanLog.member_name, "").desc(), ScanLog.timestamp.desc()],
        "flat_asc": [func.coalesce(ScanLog.flat_number, "zzz").asc(), ScanLog.timestamp.desc()],
        "flat_desc": [func.coalesce(ScanLog.flat_number, "").desc(), ScanLog.timestamp.desc()],
        "accuracy_desc": [ScanLog.confidence.desc(), ScanLog.timestamp.desc()],
        "response_asc": [ScanLog.response_time_ms.asc(), ScanLog.timestamp.desc()],
    }
    order_clauses = sort_map.get(sort, sort_map["recent"])
    rows = query.order_by(*order_clauses).limit(2000).all()

    # Optional time-of-day filter (HH:MM in local server/gate time)
    if time_from or time_to:
        tf = (time_from or "00:00").strip()
        tt = (time_to or "23:59").strip()
        filtered: list[ScanLog] = []
        for r in rows:
            local_dt = r.timestamp.replace(tzinfo=timezone.utc).astimezone()
            hhmm = local_dt.strftime("%H:%M")
            if tf <= hhmm <= tt:
                filtered.append(r)
        return filtered
    return rows


def _build_summary(rows: list[ScanLog], db: Optional[Session] = None) -> dict:
    total = len(rows)
    verified = sum(1 for r in rows if r.is_verified)
    unverified = total - verified
    green = sum(1 for r in rows if r.verification_tier == "GREEN_AUTO")
    yellow = sum(1 for r in rows if r.verification_tier == "YELLOW_GUARD")
    red = sum(1 for r in rows if r.verification_tier == "RED_DENIED")
    entry = sum(1 for r in rows if (r.camera_type or "ENTRY") == "ENTRY")
    exit_c = sum(1 for r in rows if (r.camera_type or "ENTRY") == "EXIT")
    reverse_count = sum(
        1
        for r in rows
        if r.scan_status == "REVERSE_UNVERIFIED" or str(r.guard_action or "").startswith("REVERSE_")
    )
    ir_remote_count = sum(1 for r in rows if r.guard_action == "REVERSE_IR_REMOTE")
    manual_open_count = sum(1 for r in rows if r.guard_action == "REVERSE_MANUAL_OPEN")
    guard_confirmed_count = sum(1 for r in rows if r.guard_action == "GUARD_CONFIRMED")
    avg_resp = round(sum((r.response_time_ms or 0.0) for r in rows) / total, 1) if total else 0.0
    avg_acc = round((sum((r.confidence or 0.0) for r in rows) / total) * 100.0, 1) if total else 0.0

    cam_stats: dict[str, dict] = {}
    for r in rows:
        cname = r.camera_name or "Unknown"
        bucket = cam_stats.setdefault(
            cname,
            {"camera_name": cname, "count": 0, "verified": 0, "sum_acc": 0.0, "sum_ms": 0.0},
        )
        bucket["count"] += 1
        if r.is_verified:
            bucket["verified"] += 1
        bucket["sum_acc"] += float(r.confidence or 0.0)
        bucket["sum_ms"] += float(r.response_time_ms or 0.0)

    camera_breakdown = [
        {
            "camera_name": v["camera_name"],
            "total": v["count"],
            "verified": v["verified"],
            "avg_accuracy_pct": round((v["sum_acc"] / v["count"]) * 100.0, 1),
            "avg_response_ms": round(v["sum_ms"] / v["count"], 1),
        }
        for v in cam_stats.values()
    ]

    vehicle_counts: dict[str, int] = {}
    brand_counts: dict[str, int] = {}
    unique_plate_brands: dict[str, str] = {}
    for idx, r in enumerate(rows):
        vt = getattr(r, "vehicle_type", None) or "Unknown"
        vehicle_counts[vt] = vehicle_counts.get(vt, 0) + 1
        vb = getattr(r, "vehicle_brand", None) or "Unknown"
        brand_counts[vb] = brand_counts.get(vb, 0) + 1
        plate_key = (r.detected_text or "").strip().upper()
        if plate_key:
            prev_b = unique_plate_brands.get(plate_key)
            if not prev_b or prev_b == "Unknown":
                unique_plate_brands[plate_key] = vb
        else:
            unique_plate_brands[f"__ANON_{r.id or idx}"] = vb

    society_plate_brands: dict[str, str] = dict(unique_plate_brands)
    if db is not None:
        try:
            reg_rows = db.query(Vehicle.plate_number, Vehicle.vehicle_brand, Vehicle.company_name).filter(
                Vehicle.is_active.is_(True),
                Vehicle.is_member.is_(True),
            ).all()
            for p_no, reg_vb, reg_comp in reg_rows:
                norm_vb = normalize_vehicle_brand_label(reg_vb) or normalize_vehicle_brand_label(reg_comp) or (reg_vb.strip() if reg_vb else None)
                p_key = (p_no or "").strip().upper()
                if p_key and norm_vb and (p_key not in society_plate_brands or society_plate_brands[p_key] == "Unknown"):
                    society_plate_brands[p_key] = norm_vb
        except Exception:
            pass

    society_brand_counts: dict[str, int] = {}
    for b_val in society_plate_brands.values():
        society_brand_counts[b_val] = society_brand_counts.get(b_val, 0) + 1
    society_brand_counts = dict(
        sorted(
            society_brand_counts.items(),
            key=lambda kv: (kv[0] == "Unknown", -kv[1], kv[0]),
        )
    )
    brand_counts = dict(
        sorted(
            brand_counts.items(),
            key=lambda kv: (kv[0] == "Unknown", -kv[1], kv[0]),
        )
    )

    return {
        "total": total,
        "verified": verified,
        "unverified": unverified,
        "green_count": green,
        "yellow_count": yellow,
        "red_count": red,
        "entry_count": entry,
        "exit_count": exit_c,
        "reverse_count": reverse_count,
        "ir_remote_count": ir_remote_count,
        "manual_open_count": manual_open_count,
        "guard_confirmed_count": guard_confirmed_count,
        "avg_response_ms": avg_resp,
        "avg_accuracy_pct": avg_acc,
        "camera_breakdown": camera_breakdown,
        "vehicle_breakdown": vehicle_counts,
        "brand_breakdown": brand_counts,
        "society_brand_counts": society_brand_counts,
    }


def _format_filter_banner(
    *,
    plate: Optional[str],
    flat: Optional[str],
    member: Optional[str],
    status: Optional[str],
    trigger_tag: Optional[str],
    vehicle_type: Optional[str] = None,
    vehicle_brand: Optional[str] = None,
    camera_type: Optional[str],
    date_from: Optional[str],
    date_to: Optional[str],
    time_from: Optional[str],
    time_to: Optional[str],
    search: Optional[str],
) -> str:
    parts = []
    if trigger_tag and trigger_tag != "all":
        parts.append(f"Tag={trigger_tag.upper()}")
    if vehicle_type and vehicle_type != "all":
        parts.append(f"Vehicle={vehicle_type}")
    if vehicle_brand and vehicle_brand != "all":
        parts.append(f"Brand={vehicle_brand}")
    if status and status != "all":
        parts.append(f"Status={status.upper()}")
    if camera_type:
        parts.append(f"Gate={camera_type.upper()}")
    if plate:
        parts.append(f"Plate={plate.upper()}")
    if flat:
        parts.append(f"Flat={flat}")
    if member:
        parts.append(f"Member={member}")
    if date_from or date_to:
        parts.append(f"Date={date_from or '*'} to {date_to or '*'}")
    if time_from or time_to:
        parts.append(f"Time={time_from or '00:00'} to {time_to or '23:59'}")
    if search:
        parts.append(f"Search='{search}'")
    return " | ".join(parts) if parts else "All Logs (Last 90 Days)"


@router.get("/logs", dependencies=[Depends(get_current_user)])
def query_analysis_logs(
    plate: Optional[str] = Query(default=None),
    flat: Optional[str] = Query(default=None),
    member: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
    trigger_tag: Optional[str] = Query(default=None),
    vehicle_type: Optional[str] = Query(default=None),
    vehicle_brand: Optional[str] = Query(default=None),
    camera_type: Optional[str] = Query(default=None),
    camera_id: Optional[int] = Query(default=None),
    date_from: Optional[str] = Query(default=None),
    date_to: Optional[str] = Query(default=None),
    time_from: Optional[str] = Query(default=None),
    time_to: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    sort: str = Query(default="recent"),
    limit: int = Query(default=200, ge=1, le=2000),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict:
    """Filter, sort, and summarize rolling ANPR scan history for the Analysis tab."""
    rows = _apply_analysis_filters(
        db,
        plate=plate,
        flat=flat,
        member=member,
        status=status,
        trigger_tag=trigger_tag,
        vehicle_type=vehicle_type,
        vehicle_brand=vehicle_brand,
        camera_type=camera_type,
        camera_id=camera_id,
        date_from=date_from,
        date_to=date_to,
        time_from=time_from,
        time_to=time_to,
        search=search,
        sort=sort,
    )
    summary = _build_summary(rows, db=db)
    sliced = rows[offset : offset + limit]
    return {
        "summary": summary,
        "items": [serialize_scan_row(r) for r in sliced],
    }


@router.get("/export/excel")
def export_analysis_excel(
    plate: Optional[str] = Query(default=None),
    flat: Optional[str] = Query(default=None),
    member: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
    trigger_tag: Optional[str] = Query(default=None),
    vehicle_type: Optional[str] = Query(default=None),
    vehicle_brand: Optional[str] = Query(default=None),
    camera_type: Optional[str] = Query(default=None),
    camera_id: Optional[int] = Query(default=None),
    date_from: Optional[str] = Query(default=None),
    date_to: Optional[str] = Query(default=None),
    time_from: Optional[str] = Query(default=None),
    time_to: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    sort: str = Query(default="recent"),
    _user=Depends(get_current_user_media),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    """Export filtered Analysis data as an Excel (.xlsx) report."""
    rows = _apply_analysis_filters(
        db,
        plate=plate,
        flat=flat,
        member=member,
        status=status,
        trigger_tag=trigger_tag,
        vehicle_type=vehicle_type,
        vehicle_brand=vehicle_brand,
        camera_type=camera_type,
        camera_id=camera_id,
        date_from=date_from,
        date_to=date_to,
        time_from=time_from,
        time_to=time_to,
        search=search,
        sort=sort,
    )
    filter_desc = _format_filter_banner(
        plate=plate,
        flat=flat,
        member=member,
        status=status,
        trigger_tag=trigger_tag,
        vehicle_type=vehicle_type,
        vehicle_brand=vehicle_brand,
        camera_type=camera_type,
        date_from=date_from,
        date_to=date_to,
        time_from=time_from,
        time_to=time_to,
        search=search,
    )
    wb = Workbook()
    ws = wb.active
    ws.title = "EdgeGate ANPR Report"

    ws.append(["EdgeGate ANPR - Gate & Security Audit Report", f"Filters: {filter_desc}", f"Total: {len(rows)}"])
    ws.cell(row=1, column=1).font = Font(bold=True, size=12)

    headers = [
        "Scan ID",
        "Timestamp (Local)",
        "Log Tag",
        "Plate Number",
        "Vehicle Type",
        "Car Brand / Make",
        "Member Name",
        "Flat Number",
        "Camera",
        "Type (Entry/Exit)",
        "Verified",
        "Tier",
        "Accuracy (%)",
        "Response Time (ms)",
        "Status",
        "Barrier Action",
        "Reason / Error Details",
    ]
    ws.append(headers)
    header_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=2, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center")

    for r in rows:
        ser = serialize_scan_row(r)
        reason = ser.get("barrier_error") or ser.get("status_reason") or ""
        local_ts = r.timestamp.replace(tzinfo=timezone.utc).astimezone().strftime("%d-%m-%Y %a %I:%M:%S %p")
        ws.append(
            [
                r.id,
                local_ts,
                compute_log_tag(r),
                r.detected_text or "UNREADABLE",
                getattr(r, "vehicle_type", None) or "Unknown",
                getattr(r, "vehicle_brand", None) or "Unknown",
                r.member_name or "Non-Member / Visitor",
                r.flat_number or "-",
                r.camera_name,
                r.camera_type or "ENTRY",
                "Verified" if r.is_verified else "Unverified",
                r.verification_tier,
                round(float(r.confidence or 0.0) * 100.0, 1),
                round(float(r.response_time_ms or 0.0), 1),
                r.scan_status,
                r.barrier_action,
                reason,
            ]
        )

    for col in ws.columns:
        max_len = max((len(str(c.value or "")) for c in col), default=12)
        ws.column_dimensions[col[0].column_letter].width = min(max_len + 4, 34)

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="EdgeGate_ANPR_Analysis_Report.xlsx"'},
    )


@router.get("/export/pdf")
def export_analysis_pdf(
    plate: Optional[str] = Query(default=None),
    flat: Optional[str] = Query(default=None),
    member: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
    trigger_tag: Optional[str] = Query(default=None),
    vehicle_type: Optional[str] = Query(default=None),
    vehicle_brand: Optional[str] = Query(default=None),
    camera_type: Optional[str] = Query(default=None),
    camera_id: Optional[int] = Query(default=None),
    date_from: Optional[str] = Query(default=None),
    date_to: Optional[str] = Query(default=None),
    time_from: Optional[str] = Query(default=None),
    time_to: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    sort: str = Query(default="recent"),
    _user=Depends(get_current_user_media),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    """Export filtered Analysis data as a printable PDF report."""
    rows = _apply_analysis_filters(
        db,
        plate=plate,
        flat=flat,
        member=member,
        status=status,
        trigger_tag=trigger_tag,
        vehicle_type=vehicle_type,
        vehicle_brand=vehicle_brand,
        camera_type=camera_type,
        camera_id=camera_id,
        date_from=date_from,
        date_to=date_to,
        time_from=time_from,
        time_to=time_to,
        search=search,
        sort=sort,
    )
    summary = _build_summary(rows, db=db)
    filter_desc = _format_filter_banner(
        plate=plate,
        flat=flat,
        member=member,
        status=status,
        trigger_tag=trigger_tag,
        vehicle_type=vehicle_type,
        vehicle_brand=vehicle_brand,
        camera_type=camera_type,
        date_from=date_from,
        date_to=date_to,
        time_from=time_from,
        time_to=time_to,
        search=search,
    )

    pdf = FPDF(orientation="L", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=True, margin=12)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 15)
    pdf.cell(0, 8, "EdgeGate ANPR - Gate Security & Entry/Exit Report", ln=True)
    pdf.set_font("Helvetica", "", 8.5)
    pdf.cell(
        0,
        5,
        f"Generated: {datetime.now().strftime('%d-%m-%Y %a %I:%M:%S %p')} | Filters: {filter_desc}".encode(
            "latin-1", errors="replace"
        ).decode("latin-1"),
        ln=True,
    )
    pdf.cell(
        0,
        5,
        f"Total: {summary['total']} | Verified: {summary['verified']} | Unverified: {summary['unverified']} | "
        f"Reverse/IR/Manual: {summary['reverse_count']} | Avg Accuracy: {summary['avg_accuracy_pct']}% | "
        f"Avg Response: {summary['avg_response_ms']} ms",
        ln=True,
    )
    pdf.ln(3)

    widths = [10, 28, 22, 20, 15, 22, 28, 14, 24, 12, 13, 13, 15, 17]
    headers = [
        "ID",
        "Timestamp",
        "Log Tag",
        "Plate",
        "Vehicle",
        "Brand / Make",
        "Member",
        "Flat",
        "Camera",
        "Type",
        "Verified",
        "Acc",
        "Resp(ms)",
        "Barrier",
    ]
    pdf.set_fill_color(15, 23, 42)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 7.2)
    for w, h in zip(widths, headers):
        pdf.cell(w, 7, h, border=1, fill=True, align="C")
    pdf.ln()

    pdf.set_text_color(20, 20, 20)
    pdf.set_font("Helvetica", "", 7.2)
    for r in rows[:400]:
        local_ts = r.timestamp.replace(tzinfo=timezone.utc).astimezone().strftime("%d-%m-%Y %a %I:%M:%S %p")
        vals = [
            str(r.id),
            local_ts,
            compute_log_tag(r)[:14],
            (r.detected_text or "-")[:12],
            (getattr(r, "vehicle_type", None) or "Unknown")[:10],
            (getattr(r, "vehicle_brand", None) or "Unknown")[:14],
            (r.member_name or "Non-Member")[:16],
            (r.flat_number or "-")[:8],
            (r.camera_name or "-")[:13],
            (r.camera_type or "ENTRY")[:5],
            "Yes" if r.is_verified else "No",
            f"{round((r.confidence or 0.0) * 100, 1)}%",
            f"{round(r.response_time_ms or 0.0, 0):.0f}",
            (r.barrier_action or "-")[:9],
        ]
        for w, val in zip(widths, vals):
            safe_val = val.encode("latin-1", errors="replace").decode("latin-1")
            pdf.cell(w, 6, safe_val, border=1)
        pdf.ln()

    pdf_bytes = bytes(pdf.output())
    return StreamingResponse(
        io.BytesIO(pdf_bytes),
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="EdgeGate_ANPR_Analysis_Report.pdf"'},
    )


@router.post("/delete-filtered")
def delete_filtered_analysis_logs(
    plate: Optional[str] = Query(default=None),
    flat: Optional[str] = Query(default=None),
    member: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
    trigger_tag: Optional[str] = Query(default=None),
    vehicle_type: Optional[str] = Query(default=None),
    vehicle_brand: Optional[str] = Query(default=None),
    camera_type: Optional[str] = Query(default=None),
    camera_id: Optional[int] = Query(default=None),
    date_from: Optional[str] = Query(default=None),
    date_to: Optional[str] = Query(default=None),
    time_from: Optional[str] = Query(default=None),
    time_to: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    sort: str = Query(default="recent"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Delete all scan logs (and their local JPEG images) matching the active Analysis filters."""
    rows = _apply_analysis_filters(
        db,
        plate=plate,
        flat=flat,
        member=member,
        status=status,
        trigger_tag=trigger_tag,
        vehicle_type=vehicle_type,
        vehicle_brand=vehicle_brand,
        camera_type=camera_type,
        camera_id=camera_id,
        date_from=date_from,
        date_to=date_to,
        time_from=time_from,
        time_to=time_to,
        search=search,
        sort=sort,
    )
    if not rows:
        return {
            "deleted_scans": 0,
            "deleted_files": 0,
            "storage": retention_manager.get_status(),
        }
    deleted_scans, deleted_files = retention_manager.delete_scan_rows(db, rows)
    db.add(
        AuditLog(
            user_id=current_user.id,
            username=current_user.username,
            action="DELETE_FILTERED_SCANS",
            details=(
                f"Purged filtered logs={deleted_scans} files={deleted_files} "
                f"filters=[{_format_filter_banner(plate=plate, flat=flat, member=member, status=status, trigger_tag=trigger_tag, vehicle_type=vehicle_type, vehicle_brand=vehicle_brand, camera_type=camera_type, date_from=date_from, date_to=date_to, time_from=time_from, time_to=time_to, search=search)}]"
            ),
        )
    )
    db.commit()
    return {
        "deleted_scans": deleted_scans,
        "deleted_files": deleted_files,
        "storage": retention_manager.get_status(),
    }
