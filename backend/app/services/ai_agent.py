"""100% Local Agentic AI engine for EdgeGate ANPR analytics, tracking, and troubleshooting."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models import AuditLog, Camera, ResidentProfile, ScanLog, Vehicle
from app.schemas import normalize_plate_text
from app.services.camera_manager import camera_manager
from app.services.service_control import get_service_status
from app.services.trace_logger import trace_logger
from app.services.tunnel_manager import tunnel_manager
from app.services.ws_hub import to_iso_utc, to_ist


KNOWN_BRANDS = [
    "Maruti Suzuki",
    "Suzuki",
    "Maruti",
    "Tata",
    "Mahindra",
    "Hyundai",
    "Kia",
    "Honda",
    "Toyota",
    "MG",
    "Skoda",
    "Volkswagen",
    "BMW",
    "Mercedes-Benz",
    "Mercedes",
    "Audi",
    "Jeep",
    "Ford",
    "Renault",
    "Nissan",
    "Bajaj",
    "Hero",
    "TVS",
    "Royal Enfield",
    "Yamaha",
    "OLA",
    "Ather",
    "BYD",
    "Volvo",
    "Jaguar",
    "Land Rover",
    "Porsche",
]

PLATE_FIND_RE = re.compile(r"\b([A-Z]{2}\s*[- ]?\d{1,2}\s*[- ]?[A-Z]{1,3}\s*[- ]?\d{3,4}|[A-Z0-9]{6,12})\b", re.I)
FLAT_FIND_RE = re.compile(r"\b([A-Z]{1,3}\s*[-]?\s*\d{1,4})\b", re.I)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _parse_hours_from_question(question: str, default_hours: int = 24) -> int:
    q = question.lower()
    if any(k in q for k in ("all time", "ever", "90 day", "90d", "quarter")):
        return 24 * 90
    if any(k in q for k in ("month", "30 day", "30d")):
        return 24 * 30
    if any(k in q for k in ("week", "7 day", "7d")):
        return 24 * 7
    if "48" in q or "2 day" in q:
        return 48
    if "today" in q or "24" in q:
        return 24
    m = re.search(r"(\d+)\s*(hour|hr|hrs|h)\b", q)
    if m:
        return max(1, min(2160, int(m.group(1))))
    m_d = re.search(r"(\d+)\s*(day|days|d)\b", q)
    if m_d:
        return max(1, min(90, int(m_d.group(1))) * 24)
    return default_hours


def _canon_brand(raw: Optional[str]) -> str:
    txt = (raw or "").strip()
    if not txt or txt.lower() in ("unknown", "none", "-", "n/a"):
        return "Unknown"
    low = txt.lower()
    if low in ("maruti", "suzuki", "maruti suzuki"):
        return "Maruti Suzuki"
    if low in ("mercedes", "mercedes-benz", "benz"):
        return "Mercedes-Benz"
    if low in ("vw", "volkswagen"):
        return "Volkswagen"
    return txt


def compute_plate_movement_stats(db: Session, *, hours: int = 24, plate_filter: Optional[str] = None, limit: int = 50) -> list[dict[str, Any]]:
    """Compute per-plate Entry count, Exit count, currently-inside state, and brand/owner metadata."""
    cutoff = _utc_now() - timedelta(hours=max(1, hours))
    query = db.query(ScanLog).filter(
        ScanLog.timestamp >= cutoff,
        ScanLog.detected_text.isnot(None),
        ScanLog.detected_text != "",
    )
    norm_filter = normalize_plate_text(plate_filter or "")
    if norm_filter:
        query = query.filter(ScanLog.detected_text.contains(norm_filter))

    rows = query.order_by(ScanLog.timestamp.asc(), ScanLog.id.asc()).limit(5000).all()

    veh_rows = db.query(Vehicle).all()
    veh_map = {v.plate_number: v for v in veh_rows}

    grouped: dict[str, dict[str, Any]] = {}
    for r in rows:
        plate = (r.detected_text or "").strip().upper()
        if not plate:
            continue
        rec = grouped.get(plate)
        cam_dir = (r.camera_type or "ENTRY").upper()
        if rec is None:
            veh = veh_map.get(plate)
            brand = _canon_brand(
                (r.vehicle_brand if r.vehicle_brand and r.vehicle_brand != "Unknown" else None)
                or (veh.vehicle_brand if veh else None)
                or (veh.company_name if veh else None)
            )
            model = (r.vehicle_model or (veh.vehicle_model if veh else None) or "").strip() or None
            rec = {
                "plate_number": plate,
                "entry_count": 0,
                "exit_count": 0,
                "total_scans": 0,
                "verified_count": 0,
                "denied_count": 0,
                "vehicle_brand": brand,
                "vehicle_model": model,
                "vehicle_type": r.vehicle_type or (veh.vehicle_type if veh else "Unknown"),
                "member_name": r.member_name or (veh.owner_name if veh else None),
                "flat_number": r.flat_number or (veh.flat_number if veh else None),
                "is_member": bool(r.is_member_matched or (veh and veh.is_member)),
                "first_seen_at": to_iso_utc(r.timestamp),
                "last_seen_at": to_iso_utc(r.timestamp),
                "last_direction": cam_dir,
                "last_camera": r.camera_name,
                "last_status": r.scan_status,
            }
            grouped[plate] = rec

        rec["total_scans"] += 1
        if cam_dir == "EXIT":
            rec["exit_count"] += 1
        else:
            rec["entry_count"] += 1
        if r.is_verified:
            rec["verified_count"] += 1
        if r.scan_status == "DENIED":
            rec["denied_count"] += 1
        if rec["vehicle_brand"] == "Unknown" and r.vehicle_brand and r.vehicle_brand != "Unknown":
            rec["vehicle_brand"] = _canon_brand(r.vehicle_brand)
        if not rec["vehicle_model"] and r.vehicle_model:
            rec["vehicle_model"] = r.vehicle_model
        rec["last_seen_at"] = to_iso_utc(r.timestamp)
        rec["last_direction"] = cam_dir
        rec["last_camera"] = r.camera_name
        rec["last_status"] = r.scan_status

    items = list(grouped.values())
    for item in items:
        item["net_inside"] = item["entry_count"] > item["exit_count"]
        item["status_badge"] = (
            "INSIDE"
            if item["entry_count"] > item["exit_count"]
            else ("EXITED" if item["exit_count"] > 0 else "LOGGED")
        )
    items.sort(key=lambda x: (x["total_scans"], x["last_seen_at"] or ""), reverse=True)
    return items[:limit]


def compute_brand_breakdown(db: Session, *, hours: int = 24) -> dict[str, Any]:
    """Summarize society registered vehicle brands/models plus live scan counts per brand."""
    cutoff = _utc_now() - timedelta(hours=max(1, hours))
    vehicles = db.query(Vehicle).filter(Vehicle.is_active.is_(True)).all()
    scan_rows = db.query(ScanLog).filter(ScanLog.timestamp >= cutoff).all()

    reg_counts: Counter[str] = Counter()
    model_counts: Counter[str] = Counter()
    for v in vehicles:
        brand = _canon_brand(getattr(v, "vehicle_brand", None) or getattr(v, "company_name", None))
        reg_counts[brand] += 1
        mod = (getattr(v, "vehicle_model", None) or "").strip()
        if mod:
            key = f"{brand} {mod}" if brand != "Unknown" else mod
            model_counts[key] += 1

    scan_counts: Counter[str] = Counter()
    entry_by_brand: Counter[str] = Counter()
    exit_by_brand: Counter[str] = Counter()
    for s in scan_rows:
        brand = _canon_brand(s.vehicle_brand or s.matched_company)
        scan_counts[brand] += 1
        if (s.camera_type or "ENTRY").upper() == "EXIT":
            exit_by_brand[brand] += 1
        else:
            entry_by_brand[brand] += 1

    all_brands = set(reg_counts.keys()) | set(scan_counts.keys())
    combined = []
    for brand in all_brands:
        combined.append(
            {
                "brand": brand,
                "registered_vehicles": reg_counts.get(brand, 0),
                "scans_in_window": scan_counts.get(brand, 0),
                "entry_scans": entry_by_brand.get(brand, 0),
                "exit_scans": exit_by_brand.get(brand, 0),
            }
        )
    combined.sort(key=lambda x: (x["scans_in_window"], x["registered_vehicles"]), reverse=True)
    return {
        "hours": hours,
        "total_registered_vehicles": len(vehicles),
        "total_scans_in_window": len(scan_rows),
        "brands": combined,
        "top_models": [{"model": k, "count": v} for k, v in model_counts.most_common(12)],
    }


def diagnose_system_health(db: Session) -> dict[str, Any]:
    """Inspect service state, camera monitor-only/barrier state, scan errors, tunnel, and recent alerts."""
    svc = get_service_status()
    cams = db.query(Camera).order_by(Camera.id.asc()).all()
    runtime = camera_manager.get_all_statuses()
    rt_map = {r["camera_id"]: r for r in runtime}
    cutoff_24h = _utc_now() - timedelta(hours=24)
    scans_24h = db.query(func.count(ScanLog.id)).filter(ScanLog.timestamp >= cutoff_24h).scalar() or 0
    total_scans = db.query(func.count(ScanLog.id)).scalar() or 0
    last_scan = db.query(ScanLog).order_by(ScanLog.id.desc()).first()

    cam_diag = []
    issues: list[str] = []
    if not svc.get("service_enabled", True):
        issues.append(
            f"Master EdgeGate service is currently {svc.get('service_state')} ({svc.get('service_disabled_reason') or 'Paused by Admin'}) — camera scanning is paused."
        )
    if not cams:
        issues.append("No cameras are configured yet in Gate Cameras.")

    for cam in cams:
        st = rt_map.get(cam.id, {})
        b_driver = str(cam.barrier_driver or "NONE").upper()
        last_err = st.get("last_scan_error") or st.get("last_error")
        cam_status = st.get("status") or ("PAUSED" if not cam.is_active else "OFFLINE")
        cam_diag.append(
            {
                "id": cam.id,
                "name": cam.name,
                "camera_type": cam.camera_type,
                "is_active": cam.is_active,
                "runtime_status": cam_status,
                "fps": st.get("fps", 0.0),
                "barrier_driver": b_driver,
                "monitor_only": b_driver == "NONE",
                "scans_this_session": st.get("scans_count", 0),
                "motion_triggers": st.get("motion_count", 0),
                "ocr_attempts": st.get("ocr_attempt_count", 0),
                "skipped_non_vehicle": st.get("skipped_count", 0),
                "cooldown_blocked": st.get("cooldown_count", 0),
                "stream_reconnects": st.get("reconnect_count", 0),
                "last_skip_reason": st.get("last_skip_reason"),
                "last_scan_at": st.get("last_scan_at"),
                "last_scan_error": st.get("last_scan_error"),
                "last_stream_error": st.get("last_error"),
            }
        )
        if cam.is_active and cam_status in ("OFFLINE", "RECONNECTING", "ERROR"):
            issues.append(f"Camera '{cam.name}' is {cam_status}: {st.get('last_error') or 'Stream unreachable'}")
        if st.get("last_scan_error"):
            issues.append(f"Camera '{cam.name}' reported scan error: {st.get('last_scan_error')}")

    if svc.get("service_enabled", True) and cams and scans_24h == 0:
        online_n = sum(1 for c in cam_diag if c["runtime_status"] == "ONLINE")
        if online_n == 0:
            issues.append("0 scans in last 24h because no active camera stream is ONLINE.")
        else:
            issues.append(
                f"{online_n} camera(s) ONLINE with 0 logged scans in 24h. Check ROI alignment over vehicle plates or run Test Lab / Test Stream."
            )

    t_status = tunnel_manager.get_status()
    if t_status.get("last_error"):
        issues.append(f"Cloudflare Tunnel error: {t_status['last_error']}")

    recent_warn_err = [
        line
        for line in trace_logger.read_tail(80)
        if "[ERROR" in line or "[WARN" in line
    ][-10:]

    return {
        "service": svc,
        "scans_last_24h": scans_24h,
        "total_scans_all_time": total_scans,
        "last_scan_at": to_iso_utc(last_scan.timestamp) if last_scan else None,
        "last_scan_plate": last_scan.detected_text if last_scan else None,
        "cameras": cam_diag,
        "tunnel": {
            "running": t_status.get("running"),
            "active_url": t_status.get("active_url"),
            "last_error": t_status.get("last_error"),
        },
        "recent_warnings_errors": recent_warn_err,
        "detected_issues": issues,
    }


def build_dashboard_ai_summary(db: Session, *, hours: int = 24) -> dict[str, Any]:
    """Build real-time AI insights, per-plate entry/exit counts, brand tally, and anomaly cards."""
    cutoff = _utc_now() - timedelta(hours=max(1, hours))
    scans = db.query(ScanLog).filter(ScanLog.timestamp >= cutoff).order_by(ScanLog.id.desc()).all()

    entry_total = sum(1 for s in scans if (s.camera_type or "ENTRY").upper() != "EXIT")
    exit_total = sum(1 for s in scans if (s.camera_type or "ENTRY").upper() == "EXIT")
    denied_total = sum(1 for s in scans if s.scan_status == "DENIED")
    pending_total = sum(1 for s in scans if s.scan_status == "PENDING_GUARD_CONFIRM")

    movements = compute_plate_movement_stats(db, hours=hours, limit=25)
    inside_vehicles = [m for m in movements if m["net_inside"]]
    repeat_visitors = [m for m in movements if m["total_scans"] >= 2]
    brand_data = compute_brand_breakdown(db, hours=hours)
    diag = diagnose_system_health(db)

    hour_buckets: Counter[int] = Counter()
    for s in scans:
        if s.timestamp:
            ist_dt = to_ist(s.timestamp)
            if ist_dt is not None:
                hour_buckets[ist_dt.hour] += 1
    peak_hour = hour_buckets.most_common(1)[0] if hour_buckets else None

    insights: list[dict[str, str]] = []
    if diag["detected_issues"]:
        insights.append(
            {
                "severity": "warning",
                "title": "AI Health Alert",
                "message": diag["detected_issues"][0],
            }
        )
    if repeat_visitors:
        top_v = repeat_visitors[0]
        insights.append(
            {
                "severity": "info",
                "title": "Most Frequent Vehicle",
                "message": (
                    f"{top_v['plate_number']} ({top_v['vehicle_brand']}) recorded {top_v['entry_count']} entries "
                    f"& {top_v['exit_count']} exits in the last {hours}h."
                ),
            }
        )
    if inside_vehicles:
        insights.append(
            {
                "severity": "success",
                "title": "Estimated Vehicles Inside",
                "message": f"{len(inside_vehicles)} vehicle(s) entered without a matching exit scan in this {hours}h window.",
            }
        )
    known_brands = [b for b in brand_data["brands"] if b["brand"] != "Unknown"]
    if known_brands:
        top_b = known_brands[0]
        insights.append(
            {
                "severity": "info",
                "title": "Top Car Make",
                "message": (
                    f"{top_b['brand']}: {top_b['registered_vehicles']} registered in society, "
                    f"{top_b['scans_in_window']} gate movements ({hours}h)."
                ),
            }
        )
    if peak_hour is not None:
        hr, cnt = peak_hour
        insights.append(
            {
                "severity": "info",
                "title": "Peak Gate Hour",
                "message": f"Busiest window around {hr:02d}:00 IST ({cnt} scans).",
            }
        )

    return {
        "hours": hours,
        "generated_at": to_iso_utc(_utc_now()),
        "totals": {
            "total_scans": len(scans),
            "entry_scans": entry_total,
            "exit_scans": exit_total,
            "denied_scans": denied_total,
            "pending_confirm": pending_total,
            "unique_plates": len(movements),
            "estimated_inside": len(inside_vehicles),
        },
        "plate_movements": movements,
        "brand_breakdown": brand_data["brands"][:12],
        "top_models": brand_data["top_models"],
        "insights": insights,
        "health_issues": diag["detected_issues"],
    }


def ask_agent(question: str, db: Session, *, default_hours: int = 24) -> dict[str, Any]:
    """Run local deterministic NLP planner + read-only DB tool execution for Admin/Guard queries."""
    q_raw = (question or "").strip()
    if not q_raw:
        return {
            "question": "",
            "intent": "EMPTY",
            "answer": "Please ask a question about vehicle entry/exit counts, car brands, flats, or camera health.",
            "highlights": [],
            "rows": [],
            "tool_trace": [],
            "suggestions": [
                "Show entry and exit count for each vehicle today",
                "How many Maruti Suzuki, Tata, and BMW cars are in society?",
                "Which vehicles are currently inside?",
                "Why are no scans appearing or are any cameras offline?",
            ],
        }

    q = q_raw.lower()
    hours = _parse_hours_from_question(q_raw, default_hours=default_hours)
    tool_trace: list[dict[str, Any]] = []

    # Detect explicit plate candidate in question
    plate_cand = None
    for m in PLATE_FIND_RE.finditer(q_raw.upper()):
        cand = normalize_plate_text(m.group(1))
        if len(cand) >= 5 and any(c.isdigit() for c in cand) and any(c.isalpha() for c in cand):
            plate_cand = cand
            break

    # Detect explicit brand mentioned
    brand_cand = None
    for b in KNOWN_BRANDS:
        if b.lower() in q:
            brand_cand = _canon_brand(b)
            break

    # 1. System / Camera / Barrier / Tunnel Diagnostics
    if any(k in q for k in ("why", "not working", "no scan", "offline", "stopped", "stop", "error", "health", "diagnos", "tunnel", "barrier")):
        diag = diagnose_system_health(db)
        tool_trace.append({"tool": "diagnose_system_and_cameras", "args": {}, "matched": len(diag["cameras"])})
        issues = diag["detected_issues"]
        online_n = sum(1 for c in diag["cameras"] if c["runtime_status"] == "ONLINE")
        mon_n = sum(1 for c in diag["cameras"] if c["monitor_only"])
        answer_lines = [
            f"Service is {diag['service'].get('service_state')} | {online_n}/{len(diag['cameras'])} camera(s) ONLINE ({mon_n} monitor-only ANPR without barrier) | {diag['scans_last_24h']} scans in last 24h.",
        ]
        if issues:
            answer_lines.append("Detected issues: " + " ; ".join(issues))
        else:
            answer_lines.append("No active faults detected across service, cameras, or tunnel.")
        return {
            "question": q_raw,
            "intent": "SYSTEM_DIAGNOSTICS",
            "answer": " ".join(answer_lines),
            "highlights": [
                {"label": "Service", "value": str(diag["service"].get("service_state"))},
                {"label": "Cameras Online", "value": f"{online_n}/{len(diag['cameras'])}"},
                {"label": "24h Scans", "value": str(diag["scans_last_24h"])},
                {"label": "Issues", "value": str(len(issues))},
            ],
            "rows": diag["cameras"],
            "tool_trace": tool_trace,
            "suggestions": [
                "Show entry and exit count for all vehicles in last 24h",
                "Show denied or unverified scans",
            ],
        }

    # 2. Specific Plate Inquiry (Entry count, Exit count, Owner, Brand)
    if plate_cand:
        movements = compute_plate_movement_stats(db, hours=hours, plate_filter=plate_cand, limit=15)
        veh = db.query(Vehicle).filter(Vehicle.plate_number.contains(plate_cand)).first()
        tool_trace.append({"tool": "query_plate_movements", "args": {"plate": plate_cand, "hours": hours}, "matched": len(movements)})
        if not movements and veh is None:
            return {
                "question": q_raw,
                "intent": "PLATE_LOOKUP",
                "answer": f"No scans in the last {hours}h and no registered vehicle matching '{plate_cand}'.",
                "highlights": [{"label": "Plate", "value": plate_cand}, {"label": "24h Scans", "value": "0"}],
                "rows": [],
                "tool_trace": tool_trace,
                "suggestions": ["Try searching over 30 days: Check plate over 30 days", "Show all vehicle movements today"],
            }
        top = movements[0] if movements else {
            "plate_number": veh.plate_number,
            "entry_count": 0,
            "exit_count": 0,
            "total_scans": 0,
            "vehicle_brand": _canon_brand(veh.vehicle_brand or veh.company_name),
            "vehicle_model": veh.vehicle_model,
            "member_name": veh.owner_name,
            "flat_number": veh.flat_number,
            "status_badge": "REGISTERED_NO_RECENT_SCAN",
        }
        owner_txt = (
            f"Member {top.get('member_name') or 'Resident'} (Flat {top.get('flat_number') or '-'})"
            if top.get("flat_number") or top.get("is_member")
            else "Unregistered / Non-Member"
        )
        ans = (
            f"Plate {top['plate_number']} ({owner_txt}, {top.get('vehicle_brand', 'Unknown')}): "
            f"{top['entry_count']} ENTRY and {top['exit_count']} EXIT scans ({top['total_scans']} total) in the last {hours}h. Current state: {top['status_badge']}."
        )
        return {
            "question": q_raw,
            "intent": "PLATE_LOOKUP",
            "answer": ans,
            "highlights": [
                {"label": "Plate", "value": top["plate_number"]},
                {"label": "Entries", "value": str(top["entry_count"])},
                {"label": "Exits", "value": str(top["exit_count"])},
                {"label": "Brand", "value": str(top.get("vehicle_brand") or "Unknown")},
            ],
            "rows": movements,
            "tool_trace": tool_trace,
            "suggestions": ["Who lives in Flat " + str(top.get("flat_number") or "A-101") + "?"],
        }

    # 3. Vehicle Brand / Model / Make Analytics
    if brand_cand or any(k in q for k in ("brand", "make", "model", "company", "car", "maruti", "bmw", "tata", "hyundai", "mahindra", "kia", "honda", "toyota")):
        bdata = compute_brand_breakdown(db, hours=hours)
        tool_trace.append({"tool": "get_brand_model_breakdown", "args": {"hours": hours, "brand": brand_cand}, "matched": len(bdata["brands"])})
        rows = bdata["brands"]
        if brand_cand:
            matched_rows = [r for r in rows if r["brand"].lower() == brand_cand.lower()]
            b_row = matched_rows[0] if matched_rows else {"brand": brand_cand, "registered_vehicles": 0, "scans_in_window": 0, "entry_scans": 0, "exit_scans": 0}
            ans = (
                f"{b_row['brand']}: {b_row['registered_vehicles']} registered vehicle(s) in the society database, "
                f"with {b_row['scans_in_window']} gate scan(s) ({b_row['entry_scans']} entry, {b_row['exit_scans']} exit) in the last {hours}h."
            )
            return {
                "question": q_raw,
                "intent": "BRAND_ANALYTICS",
                "answer": ans,
                "highlights": [
                    {"label": "Brand", "value": b_row["brand"]},
                    {"label": "Registered", "value": str(b_row["registered_vehicles"])},
                    {"label": "Entries", "value": str(b_row["entry_scans"])},
                    {"label": "Exits", "value": str(b_row["exit_scans"])},
                ],
                "rows": matched_rows or rows[:8],
                "tool_trace": tool_trace,
                "suggestions": ["Show all car brands in the society", "Show vehicle entry and exit counts"],
            }
        top_known = [r for r in rows if r["brand"] != "Unknown"][:5]
        top_txt = ", ".join(f"{r['brand']} ({r['registered_vehicles']} reg / {r['scans_in_window']} scans)" for r in top_known)
        ans = (
            f"Found {bdata['total_registered_vehicles']} active registered vehicles and {bdata['total_scans_in_window']} scans ({hours}h). "
            + (f"Top brands: {top_txt}." if top_txt else "Brand tags are still learning from live camera scans.")
        )
        return {
            "question": q_raw,
            "intent": "BRAND_ANALYTICS",
            "answer": ans,
            "highlights": [
                {"label": "Registered Fleet", "value": str(bdata["total_registered_vehicles"])},
                {"label": "Distinct Brands", "value": str(len([r for r in rows if r["brand"] != "Unknown"]))},
                {"label": f"{hours}h Scans", "value": str(bdata["total_scans_in_window"])},
            ],
            "rows": rows[:15],
            "tool_trace": tool_trace,
            "suggestions": ["Show entry and exit counts for today", "Which vehicles are currently inside?"],
        }

    # 4. Flat / Resident Lookup
    flat_match = re.search(r"(?:flat|unit|house|apt)\s*[:#-]?\s*([A-Z0-9\-]{1,12})", q_raw, re.I)
    if flat_match or any(k in q for k in ("flat", "resident", "member", "owner")):
        flat_q = flat_match.group(1).strip() if flat_match else ""
        tool_trace.append({"tool": "lookup_resident_or_flat_activity", "args": {"flat": flat_q, "hours": hours}})
        veh_q = db.query(Vehicle).filter(Vehicle.is_active.is_(True))
        if flat_q:
            veh_q = veh_q.filter(Vehicle.flat_number.ilike(f"%{flat_q}%"))
        vehs = veh_q.limit(25).all()
        cutoff = _utc_now() - timedelta(hours=hours)
        scan_q = db.query(ScanLog).filter(ScanLog.timestamp >= cutoff)
        if flat_q:
            scan_q = scan_q.filter(ScanLog.flat_number.ilike(f"%{flat_q}%"))
        recent = scan_q.order_by(ScanLog.id.desc()).limit(25).all()
        ans = (
            f"Flat filter '{flat_q or 'ALL'}': {len(vehs)} registered vehicle(s) and {len(recent)} scan event(s) in the last {hours}h."
        )
        return {
            "question": q_raw,
            "intent": "FLAT_RESIDENT_LOOKUP",
            "answer": ans,
            "highlights": [
                {"label": "Flat Filter", "value": flat_q or "All"},
                {"label": "Vehicles", "value": str(len(vehs))},
                {"label": f"{hours}h Scans", "value": str(len(recent))},
            ],
            "rows": [
                {
                    "plate_number": v.plate_number,
                    "flat_number": v.flat_number,
                    "owner_name": v.owner_name,
                    "vehicle_type": v.vehicle_type,
                    "vehicle_brand": _canon_brand(v.vehicle_brand or v.company_name),
                    "vehicle_model": v.vehicle_model,
                }
                for v in vehs
            ],
            "tool_trace": tool_trace,
            "suggestions": ["Show vehicles currently inside", "Show denied scans today"],
        }

    # 5. Denied / Unverified / Pending Guard Alerts
    if any(k in q for k in ("denied", "unverified", "pending", "unknown", "non-member", "visitor", "alert")):
        cutoff = _utc_now() - timedelta(hours=hours)
        rows = (
            db.query(ScanLog)
            .filter(
                ScanLog.timestamp >= cutoff,
                ScanLog.scan_status.in_(["DENIED", "PENDING_GUARD_CONFIRM", "REVERSE_UNVERIFIED"]),
            )
            .order_by(ScanLog.id.desc())
            .limit(30)
            .all()
        )
        tool_trace.append({"tool": "get_scan_logs", "args": {"status_filter": "ALERTS", "hours": hours}, "matched": len(rows)})
        return {
            "question": q_raw,
            "intent": "ALERT_LOGS",
            "answer": f"Found {len(rows)} denied / pending-confirm / unverified event(s) in the last {hours}h.",
            "highlights": [{"label": "Alert Events", "value": str(len(rows))}, {"label": "Window", "value": f"{hours}h"}],
            "rows": [
                {
                    "id": r.id,
                    "timestamp": to_iso_utc(r.timestamp),
                    "plate": r.detected_text or "UNREADABLE",
                    "direction": r.camera_type,
                    "camera": r.camera_name,
                    "status": r.scan_status,
                    "confidence": round((r.confidence or 0.0) * 100),
                }
                for r in rows
            ],
            "tool_trace": tool_trace,
            "suggestions": ["Show entry & exit counts today", "Check camera & system health"],
        }

    # 6. Default / Inside Premise / Entry & Exit Counts Summary
    summary = build_dashboard_ai_summary(db, hours=hours)
    tool_trace.append({"tool": "get_gate_ai_summary", "args": {"hours": hours}, "matched": len(summary["plate_movements"])})
    only_inside = any(k in q for k in ("inside", "still in", "not exited", "parked"))
    rows = [m for m in summary["plate_movements"] if m["net_inside"]] if only_inside else summary["plate_movements"]
    t = summary["totals"]
    ans = (
        f"In the last {hours}h: {t['total_scans']} total scans ({t['entry_scans']} entries, {t['exit_scans']} exits) "
        f"across {t['unique_plates']} unique plate(s). Currently {t['estimated_inside']} vehicle(s) show more entries than exits."
    )
    return {
        "question": q_raw,
        "intent": "INSIDE_VEHICLES" if only_inside else "MOVEMENT_SUMMARY",
        "answer": ans,
        "highlights": [
            {"label": "Entries", "value": str(t["entry_scans"])},
            {"label": "Exits", "value": str(t["exit_scans"])},
            {"label": "Unique Plates", "value": str(t["unique_plates"])},
            {"label": "Est. Inside", "value": str(t["estimated_inside"])},
        ],
        "rows": rows[:25],
        "tool_trace": tool_trace,
        "suggestions": [
            "How many cars per brand (Maruti Suzuki, Tata, BMW)?",
            "Which vehicles are currently inside?",
            "Check camera and barrier health diagnostics",
        ],
    }
