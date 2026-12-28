"""Authenticated API endpoints for managing the optional Cloudflare Tunnel."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.security import get_current_user
from app.services.tunnel_manager import tunnel_manager


router = APIRouter(
    prefix="/api/tunnel",
    tags=["Cloudflare Tunnel"],
    dependencies=[Depends(get_current_user)],
)


class TunnelConfigUpdate(BaseModel):
    enabled: Optional[bool] = None
    public_hostname: Optional[str] = Field(default=None, max_length=255)
    tunnel_token: Optional[str] = Field(default=None, max_length=2048)
    clear_token: bool = False


@router.get("/status")
def get_tunnel_status() -> dict:
    """Return safe Cloudflare Tunnel state (never exposes raw tunnel token)."""
    return tunnel_manager.get_status()


@router.put("/config")
def update_tunnel_config(payload: TunnelConfigUpdate) -> dict:
    """Save Cloudflare Tunnel settings securely and apply start/stop."""
    try:
        return tunnel_manager.save_config(
            enabled=payload.enabled,
            public_hostname=payload.public_hostname,
            tunnel_token=payload.tunnel_token,
            clear_token=payload.clear_token,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/install")
def install_tunnel_binary() -> dict:
    """Download and install the official cloudflared binary locally for instant remote internet access."""
    try:
        return tunnel_manager.install_binary()
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/quick-start")
def start_quick_tunnel() -> dict:
    """Start a zero-config public HTTPS tunnel (trycloudflare.com) for instant anywhere mobile/web access."""
    try:
        return tunnel_manager.start_quick()
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/start")
def start_tunnel() -> dict:
    """Start the outbound Cloudflare Tunnel to 127.0.0.1:<active_port>."""
    try:
        return tunnel_manager.start()
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/stop")
def stop_tunnel() -> dict:
    """Stop the Cloudflare Tunnel without interrupting local edge gate operation."""
    return tunnel_manager.stop()
