"""Local AI Agent Insights, NLP Query API, and Built-In MCP JSON-RPC Endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database import get_db
from app.mcp_server import MCP_SERVER_INFO, MCP_TOOLS, call_mcp_tool, handle_mcp_jsonrpc
from app.models import User
from app.security import get_current_user
from app.services.ai_agent import ask_agent, build_dashboard_ai_summary


router = APIRouter(tags=["AI Agent & Local MCP"])


class AgentAskRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=500)
    hours: int = Field(default=24, ge=1, le=2160)


class McpToolCallRequest(BaseModel):
    name: str = Field(..., min_length=1)
    arguments: dict[str, Any] = Field(default_factory=dict)


@router.get("/api/agent/insights")
def get_ai_dashboard_insights(
    hours: int = Query(default=24, ge=1, le=2160),
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Return AI gate insights, per-plate Entry/Exit counters, brand/model breakdown, and health diagnostics."""
    return build_dashboard_ai_summary(db, hours=hours)


@router.post("/api/agent/ask")
def ask_local_ai_agent(
    payload: AgentAskRequest,
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Run local NLP planner + read-only DB/diagnostic tools to answer Admin/Guard questions."""
    return ask_agent(payload.question, db, default_hours=payload.hours)


@router.get("/api/mcp/tools")
def list_mcp_tools(_user: User = Depends(get_current_user)) -> dict:
    """List local MCP server metadata and registered ANPR/database/diagnostic tools."""
    return {
        "server": MCP_SERVER_INFO,
        "stdio_command": "python -m app.mcp_server",
        "tools": MCP_TOOLS,
    }


@router.post("/api/mcp/call")
def execute_mcp_tool(
    payload: McpToolCallRequest,
    _user: User = Depends(get_current_user),
) -> dict:
    """Execute a local MCP tool directly from the web UI or automation client."""
    try:
        return {"tool": payload.name, "result": call_mcp_tool(payload.name, payload.arguments)}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/api/mcp")
def mcp_jsonrpc_endpoint(
    payload: dict[str, Any],
    _user: User = Depends(get_current_user),
) -> dict:
    """HTTP JSON-RPC 2.0 endpoint matching the stdio MCP server protocol."""
    resp = handle_mcp_jsonrpc(payload)
    return resp or {"jsonrpc": "2.0", "result": None}
