"""IP & Hardware-Locked AMC License Endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.security import get_current_user
from app.services.license_manager import license_manager


router = APIRouter(prefix="/api/system/license", tags=["Licensing & AMC"])


class LicenseActivateRequest(BaseModel):
    license_key: str = Field(..., min_length=10)


@router.get("", dependencies=[Depends(get_current_user)])
def get_license_status() -> dict:
    """Return hardware Machine ID and current AMC license status."""
    return license_manager.get_status()


@router.post("/activate", dependencies=[Depends(get_current_user)])
def activate_license_key(payload: LicenseActivateRequest) -> dict:
    """Activate or renew a signed hardware-locked AMC license key."""
    try:
        return license_manager.activate_license(payload.license_key)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
