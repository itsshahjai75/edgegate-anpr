"""Built-in Local MCP (Model Context Protocol) JSON-RPC 2.0 Server for EdgeGate ANPR.

Exposes live ANPR scan logs, per-plate entry/exit counts, society vehicle brands/models,
resident/flat lookups, and system health diagnostics over standard MCP JSON-RPC (both
HTTP `/api/mcp` and stdio `python -m app.mcp_server`).
"""

from __future__ import annotations

import json
import sys
from typing import Any

from app.database import SessionLocal
from app.models import AuditLog, ResidentProfile, ScanLog, Vehicle
from app.services.ai_agent import (
    ask_agent,
    build_dashboard_ai_summary,
    compute_brand_breakdown,
    compute_plate_movement_stats,
    diagnose_system_health,
)
from app.services.ws_hub import to_iso_utc


MCP_SERVER_INFO = {
    "name": "edgegate-anpr-local-mcp",
    "version": "1.0.0",
}

MCP_TOOLS: list[dict[str, Any]] = [
    {
        "name": "get_gate_ai_summary",
        "description": "Return gate AI KPIs, entry/exit totals, unique plates, inside premise vehicles, and top car brands.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "hours": {"type": "integer", "description": "Lookback window in hours (default 24)", "default": 24},
            },
        },
    },
    {
        "name": "query_plate_movements",
        "description": "Return entry count, exit count, total scans, brand/model, owner, and INSIDE/EXITED status per plate.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "plate": {"type": "string", "description": "Optional plate number filter (partial or full)"},
                "hours": {"type": "integer", "description": "Lookback window in hours (default 24)", "default": 24},
                "limit": {"type": "integer", "description": "Maximum rows to return", "default": 25},
            },
        },
    },
    {
        "name": "get_brand_model_breakdown",
        "description": "Return counts of society registered vehicles and live ANPR scans grouped by vehicle brand and model.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "hours": {"type": "integer", "description": "Lookback window in hours (default 24)", "default": 24},
            },
        },
    },
    {
        "name": "lookup_resident_or_flat_activity",
        "description": "Search resident vehicles and recent ANPR gate movements by flat number or member name.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "flat_number": {"type": "string", "description": "Flat number filter e.g. A-101"},
                "member_name": {"type": "string", "description": "Resident name filter"},
                "limit": {"type": "integer", "default": 25},
            },
        },
    },
    {
        "name": "get_scan_logs",
        "description": "Fetch raw ANPR scan logs with optional filters for camera_type (ENTRY/EXIT), scan_status, and limit.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "camera_type": {"type": "string", "description": "ENTRY or EXIT"},
                "scan_status": {"type": "string", "description": "e.g. AUTHORIZED_PLATE, DENIED, PENDING_GUARD_CONFIRM"},
                "plate": {"type": "string"},
                "limit": {"type": "integer", "default": 50},
            },
        },
    },
    {
        "name": "diagnose_system_and_cameras",
        "description": "Inspect EdgeGate runtime status, active/monitor-only cameras, recent scan/stream errors, and Cloudflare tunnel state.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "ask_edgegate_agent",
        "description": "Ask any natural-language question about vehicles, entry/exit counts, brands, or system issues.",
        "inputSchema": {
            "type": "object",
            "required": ["question"],
            "properties": {
                "question": {"type": "string", "description": "Natural language query"},
                "hours": {"type": "integer", "default": 24},
            },
        },
    },
]


def call_mcp_tool(tool_name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
    """Execute a registered MCP tool read-only against the local EdgeGate SQLite DB."""
    args = arguments or {}
    with SessionLocal() as db:
        if tool_name == "get_gate_ai_summary":
            hours = max(1, min(2160, int(args.get("hours", 24))))
            return build_dashboard_ai_summary(db, hours=hours)

        if tool_name == "query_plate_movements":
            hours = max(1, min(2160, int(args.get("hours", 24))))
            limit = max(1, min(200, int(args.get("limit", 25))))
            plate = str(args.get("plate") or "").strip() or None
            return {
                "hours": hours,
                "plate_filter": plate,
                "movements": compute_plate_movement_stats(db, hours=hours, plate_filter=plate, limit=limit),
            }

        if tool_name == "get_brand_model_breakdown":
            hours = max(1, min(2160, int(args.get("hours", 24))))
            return compute_brand_breakdown(db, hours=hours)

        if tool_name == "lookup_resident_or_flat_activity":
            flat_q = str(args.get("flat_number") or "").strip()
            name_q = str(args.get("member_name") or "").strip()
            limit = max(1, min(100, int(args.get("limit", 25))))
            vq = db.query(Vehicle).filter(Vehicle.is_active.is_(True))
            if flat_q:
                vq = vq.filter(Vehicle.flat_number.ilike(f"%{flat_q}%"))
            if name_q:
                vq = vq.filter(Vehicle.owner_name.ilike(f"%{name_q}%"))
            vehicles = vq.limit(limit).all()

            rq = db.query(ResidentProfile).filter(ResidentProfile.is_active.is_(True))
            if flat_q:
                rq = rq.filter(ResidentProfile.flat_number.ilike(f"%{flat_q}%"))
            if name_q:
                rq = rq.filter(ResidentProfile.name.ilike(f"%{name_q}%"))
            residents = rq.limit(limit).all()

            return {
                "vehicles": [
                    {
                        "plate_number": v.plate_number,
                        "owner_name": v.owner_name,
                        "flat_number": v.flat_number,
                        "vehicle_type": v.vehicle_type,
                        "vehicle_brand": getattr(v, "vehicle_brand", None) or v.company_name,
                        "vehicle_model": getattr(v, "vehicle_model", None),
                    }
                    for v in vehicles
                ],
                "residents": [
                    {
                        "id": r.id,
                        "name": r.name,
                        "flat_number": r.flat_number,
                        "mobile_number": r.mobile_number,
                    }
                    for r in residents
                ],
            }

        if tool_name == "get_scan_logs":
            limit = max(1, min(200, int(args.get("limit", 50))))
            sq = db.query(ScanLog)
            if args.get("camera_type"):
                sq = sq.filter(ScanLog.camera_type == str(args["camera_type"]).upper())
            if args.get("scan_status"):
                sq = sq.filter(ScanLog.scan_status == str(args["scan_status"]).upper())
            if args.get("plate"):
                sq = sq.filter(ScanLog.detected_text.contains(str(args["plate"]).strip().upper()))
            rows = sq.order_by(ScanLog.id.desc()).limit(limit).all()
            return {
                "count": len(rows),
                "scans": [
                    {
                        "id": s.id,
                        "timestamp": to_iso_utc(s.timestamp),
                        "camera_name": s.camera_name,
                        "camera_type": s.camera_type,
                        "detected_text": s.detected_text,
                        "scan_status": s.scan_status,
                        "vehicle_brand": s.vehicle_brand,
                        "vehicle_model": s.vehicle_model,
                        "flat_number": s.flat_number,
                        "member_name": s.member_name,
                        "confidence": round(float(s.confidence or 0.0), 3),
                        "barrier_action": s.barrier_action,
                    }
                    for s in rows
                ],
            }

        if tool_name == "diagnose_system_and_cameras":
            diag = diagnose_system_health(db)
            recent_audit = db.query(AuditLog).order_by(AuditLog.id.desc()).limit(10).all()
            diag["recent_audit_logs"] = [
                {
                    "timestamp": to_iso_utc(a.created_at),
                    "username": a.username,
                    "action": a.action,
                    "details": a.details,
                }
                for a in recent_audit
            ]
            return diag

        if tool_name == "ask_edgegate_agent":
            question = str(args.get("question") or "")
            hours = max(1, min(2160, int(args.get("hours", 24))))
            return ask_agent(question, db, default_hours=hours)

    raise ValueError(f"Unknown MCP tool: {tool_name}")


def handle_mcp_jsonrpc(req: dict[str, Any]) -> dict[str, Any] | None:
    """Process a single JSON-RPC 2.0 MCP message (initialize, tools/list, tools/call, ping)."""
    req_id = req.get("id")
    method = req.get("method", "")
    params = req.get("params") or {}

    if method == "notifications/initialized":
        return None
    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}
    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": MCP_SERVER_INFO,
            },
        }
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": MCP_TOOLS}}

    if method == "tools/call":
        t_name = str(params.get("name") or "")
        t_args = params.get("arguments") or {}
        try:
            payload = call_mcp_tool(t_name, t_args)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(payload, indent=2, default=str)}],
                    "structuredContent": payload,
                    "isError": False,
                },
            }
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": f"Tool error: {exc}"}],
                    "isError": True,
                },
            }

    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def main() -> None:
    """Run EdgeGate ANPR MCP server over newline-delimited JSON-RPC stdio."""
    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
            resp = handle_mcp_jsonrpc(req)
            if resp is not None:
                sys.stdout.write(json.dumps(resp) + "\n")
                sys.stdout.flush()
        except Exception as exc:
            err_resp = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": f"Parse error: {exc}"},
            }
            sys.stdout.write(json.dumps(err_resp) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
