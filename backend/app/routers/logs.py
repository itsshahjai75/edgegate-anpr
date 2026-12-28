"""Unified System, Trace, Audit, Barrier, Camera, and Error Logs API."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import AuditLog
from app.security import get_current_user
from app.services.maintenance_scheduler import maintenance_scheduler
from app.services.service_control import get_service_status
from app.services.trace_logger import trace_logger
from app.services.ws_hub import to_iso_utc


router = APIRouter(
    prefix="/api/logs",
    tags=["System Logs"],
    dependencies=[Depends(get_current_user)],
)

# Format: [2026-12-20 19:00:00.123] [INFO ] [CATEGORY] [TRACE-ID] message
TRACE_LINE_RE = re.compile(
    r"^\[(?P<ts>\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2}(?:\.\d+)?)\]\s+"
    r"\[(?P<level>[A-Z]+)\s*\]\s+\[(?P<cat>[A-Z0-9_]+)\]\s*"
    r"(?:\[(?P<trace>[A-Z0-9\-]+)\]\s*)?(?P<msg>.*)$"
)


def _parse_iso_dt(val: Optional[str], end_of_day: bool = False) -> Optional[datetime]:
    if not val:
        return None
    raw = val.strip()
    try:
        dt = datetime.fromisoformat(raw.replace("Z", ""))
        if len(raw) <= 10 and end_of_day:
            dt = dt.replace(hour=23, minute=59, second=59, microsecond=999999)
        return dt
    except ValueError:
        return None


def _map_audit_category(action: str) -> str:
    act = (action or "").upper()
    if "BARRIER" in act or "GUARD" in act or "REVERSE" in act:
        return "BARRIER"
    if "BULK" in act:
        return "BULK_IMPORT"
    if "DELETE" in act or "PURGE" in act:
        return "RETENTION"
    if "DEADLOCK" in act or "CAMERA" in act:
        return "CAMERA"
    if "AUTH" in act or "LOGIN" in act or "PASSWORD" in act:
        return "AUTH"
    return "SYSTEM"


@router.get("/system")
def query_system_logs(
    source: str = Query(default="all"),  # all | trace | audit
    category: Optional[str] = Query(default=None),
    level: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    date_from: Optional[str] = Query(default=None),
    date_to: Optional[str] = Query(default=None),
    time_from: Optional[str] = Query(default=None),
    time_to: Optional[str] = Query(default=None),
    sort: str = Query(default="recent"),  # recent | oldest
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict:
    """Return unified, filterable, sortable, paginated system/trace/audit logs."""
    entries: list[dict] = []

    if source in ("all", "trace"):
        raw_lines = trace_logger.read_tail(2000)
        last_dt_utc = datetime.now(timezone.utc)
        for idx, line in enumerate(raw_lines):
            m = TRACE_LINE_RE.match(line)
            if m:
                ts_str = m.group("ts").strip()
                dt_utc = last_dt_utc
                for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S"):
                    try:
                        dt_local = datetime.strptime(ts_str, fmt)
                        dt_utc = dt_local.astimezone(timezone.utc)
                        last_dt_utc = dt_utc
                        break
                    except ValueError:
                        continue
                entries.append(
                    {
                        "id": f"trace-{idx}",
                        "source": "TRACE",
                        "timestamp": dt_utc.isoformat(),
                        "level": m.group("level").strip(),
                        "category": m.group("cat").strip(),
                        "trace_id": m.group("trace") or None,
                        "actor": "SYSTEM",
                        "message": m.group("msg").strip(),
                    }
                )
            elif line.strip():
                entries.append(
                    {
                        "id": f"trace-{idx}",
                        "source": "TRACE",
                        "timestamp": last_dt_utc.isoformat(),
                        "level": "INFO",
                        "category": "SYSTEM",
                        "trace_id": None,
                        "actor": "SYSTEM",
                        "message": line.strip(),
                    }
                )

    if source in ("all", "audit"):
        audit_rows = db.query(AuditLog).order_by(AuditLog.id.desc()).limit(1000).all()
        for row in audit_rows:
            act_upper = (row.action or "").upper()
            lvl = "ERROR" if ("ERROR" in act_upper or "DEADLOCK" in act_upper or "FAILED" in act_upper) else "INFO"
            entries.append(
                {
                    "id": f"audit-{row.id}",
                    "source": "AUDIT",
                    "timestamp": to_iso_utc(row.created_at),
                    "level": lvl,
                    "category": _map_audit_category(row.action),
                    "trace_id": f"CAM-{row.camera_id}" if row.camera_id else None,
                    "actor": row.username,
                    "message": f"{row.action}: {row.details or ''}".strip(),
                }
            )

    dt_from = _parse_iso_dt(date_from, end_of_day=False)
    dt_to = _parse_iso_dt(date_to, end_of_day=True)
    cat_filter = category.strip().upper() if category and category.strip().lower() != "all" else None
    lvl_filter = level.strip().upper() if level and level.strip().lower() != "all" else None
    term = search.strip().lower() if search and search.strip() else None
    tf = time_from.strip() if time_from and time_from.strip() else None
    tt = time_to.strip() if time_to and time_to.strip() else None

    categories_seen = sorted({e["category"] for e in entries})
    filtered: list[dict] = []
    for e in entries:
        if cat_filter and e["category"] != cat_filter:
            continue
        if lvl_filter and e["level"] != lvl_filter:
            continue
        if term:
            blob = f"{e['category']} {e['level']} {e['actor']} {e['trace_id'] or ''} {e['message']}".lower()
            if term not in blob:
                continue
        try:
            edt = datetime.fromisoformat(e["timestamp"].replace("Z", "+00:00"))
            if edt.tzinfo is not None:
                edt_local = edt.astimezone().replace(tzinfo=None)
            else:
                edt_local = edt
        except ValueError:
            edt_local = None
        if edt_local is not None:
            if dt_from and edt_local < dt_from:
                continue
            if dt_to and edt_local > dt_to:
                continue
            if tf or tt:
                hhmm = edt_local.strftime("%H:%M")
                if hhmm < (tf or "00:00") or hhmm > (tt or "23:59"):
                    continue
        filtered.append(e)

    reverse_sort = sort not in ("oldest", "asc")
    filtered.sort(key=lambda item: item["timestamp"], reverse=reverse_sort)

    total = len(filtered)
    sliced = filtered[offset : offset + limit]
    return {
        "total": total,
        "categories": categories_seen,
        "items": sliced,
        "runtime": {
            **get_service_status(),
            **maintenance_scheduler.get_status(),
        },
    }
