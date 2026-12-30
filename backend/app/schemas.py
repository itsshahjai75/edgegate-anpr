"""Pydantic v2 schemas for API requests and responses."""

from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


PLATE_NORMALIZE_RE = re.compile(r"[^A-Z0-9]")


def normalize_plate_text(plate: str) -> str:
    """Normalize license plate text to uppercase alphanumeric."""
    return PLATE_NORMALIZE_RE.sub("", (plate or "").upper())


def validate_plate_syntax(raw_plate: str) -> tuple[bool, str, str]:
    """Open license plate validator supporting central, state, BH, and custom alphanumeric plates.

    Returns (is_valid, normalized_plate, reason).
    """
    raw = (raw_plate or "").strip()
    if not raw:
        return False, "", "Plate number is empty"
    if re.search(r"[^A-Za-z0-9\s\-/]", raw):
        return False, normalize_plate_text(raw), f"Plate '{raw}' contains invalid symbols (use only letters, numbers, spaces, or hyphens)"
    norm = normalize_plate_text(raw)
    if len(norm) < 2 or len(norm) > 32:
        return False, norm, f"Plate '{raw}' length ({len(norm)} chars) must be 2-32 alphanumeric characters"
    return True, norm, ""


# --- Auth & Setup ---


class SetupStatusOut(BaseModel):
    needs_setup: bool
    user_count: int


class SetupRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=64)
    password: str = Field(..., min_length=6, max_length=128)

    @field_validator("username")
    @classmethod
    def clean_username(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Username cannot be blank")
        return cleaned


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=64)
    password: str = Field(..., min_length=1, max_length=128)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(..., min_length=1, max_length=128)
    new_password: str = Field(..., min_length=6, max_length=128)


class ForgotPasswordRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=120)


class ResetPasswordWithOtpRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=120)
    otp: str = Field(..., min_length=4, max_length=12)
    new_password: str = Field(..., min_length=6, max_length=128)


class AdminResetUserPasswordRequest(BaseModel):
    user_id: int
    new_password: str = Field(..., min_length=6, max_length=128)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    role: str
    resident_id: Optional[int] = None
    is_active: bool
    created_at: datetime


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


# --- Residents / Members ---


class ResidentBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    flat_number: Optional[str] = Field(default="", max_length=64)
    mobile_number: Optional[str] = Field(default="", max_length=32)
    email: Optional[str] = Field(default=None, max_length=160)
    is_active: bool = True
    notes: Optional[str] = None


class ResidentCreate(ResidentBase):
    plate_number: Optional[str] = Field(default=None, max_length=32)
    vehicle_type: Optional[str] = Field(default="4-Wheeler", max_length=48)
    app_username: Optional[str] = Field(default=None, max_length=64)
    app_password: Optional[str] = Field(default=None, min_length=4, max_length=128)


class ResidentUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    flat_number: Optional[str] = Field(default=None, min_length=1, max_length=64)
    mobile_number: Optional[str] = Field(default=None, min_length=6, max_length=32)
    email: Optional[str] = Field(default=None, max_length=160)
    is_active: Optional[bool] = None
    notes: Optional[str] = None
    app_username: Optional[str] = Field(default=None, max_length=64)
    app_password: Optional[str] = Field(default=None, min_length=4, max_length=128)


class ResidentVehicleSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    plate_number: str
    vehicle_type: Optional[str] = None
    is_active: bool


class ResidentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    flat_number: str
    mobile_number: str
    email: Optional[str] = None
    app_username: Optional[str] = None
    is_active: bool
    notes: Optional[str] = None
    vehicles: list[ResidentVehicleSummary] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


# --- Vehicles ---


class VehicleBase(BaseModel):
    plate_number: str = Field(..., min_length=2, max_length=32)
    owner_name: Optional[str] = Field(default=None, max_length=120)
    resident_id: Optional[int] = None
    flat_number: Optional[str] = Field(default=None, max_length=64)
    mobile_number: Optional[str] = Field(default=None, max_length=32)
    email: Optional[str] = Field(default=None, max_length=160)
    company_name: Optional[str] = Field(default=None, max_length=120)
    vehicle_type: Optional[str] = Field(default="Car", max_length=48)
    vehicle_brand: Optional[str] = Field(default=None, max_length=64)
    vehicle_model: Optional[str] = Field(default=None, max_length=64)
    is_member: bool = True
    notes: Optional[str] = None
    is_active: bool = True

    @field_validator("plate_number")
    @classmethod
    def normalize_plate(cls, v: str) -> str:
        norm = normalize_plate_text(v)
        if len(norm) < 2:
            raise ValueError("Plate number must contain at least 2 alphanumeric characters")
        return norm


class VehicleCreate(VehicleBase):
    pass


class VehicleUpdate(BaseModel):
    plate_number: Optional[str] = Field(default=None, min_length=2, max_length=32)
    owner_name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    resident_id: Optional[int] = None
    flat_number: Optional[str] = Field(default=None, max_length=64)
    mobile_number: Optional[str] = Field(default=None, max_length=32)
    email: Optional[str] = Field(default=None, max_length=160)
    company_name: Optional[str] = Field(default=None, max_length=120)
    vehicle_type: Optional[str] = Field(default=None, max_length=48)
    vehicle_brand: Optional[str] = Field(default=None, max_length=64)
    vehicle_model: Optional[str] = Field(default=None, max_length=64)
    is_member: Optional[bool] = None
    notes: Optional[str] = None
    is_active: Optional[bool] = None

    @field_validator("plate_number")
    @classmethod
    def normalize_plate(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        norm = normalize_plate_text(v)
        if len(norm) < 2:
            raise ValueError("Plate number must contain at least 2 alphanumeric characters")
        return norm


class VehicleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    plate_number: str
    owner_name: str
    resident_id: Optional[int] = None
    flat_number: Optional[str] = None
    mobile_number: Optional[str] = None
    email: Optional[str] = None
    company_name: Optional[str] = None
    vehicle_type: Optional[str] = None
    vehicle_brand: Optional[str] = None
    vehicle_model: Optional[str] = None
    is_member: bool = True
    plate_syntax_valid: bool = True
    notes: Optional[str] = None
    is_active: bool
    created_at: datetime
    updated_at: datetime


class MapPlateToResidentRequest(BaseModel):
    plate_number: str = Field(..., min_length=2, max_length=32)
    vehicle_type: str = Field(default="Car", max_length=48)
    vehicle_brand: Optional[str] = Field(default=None, max_length=64)
    vehicle_model: Optional[str] = Field(default=None, max_length=64)
    resident_id: Optional[int] = None
    # Optional inline new resident creation
    name: Optional[str] = Field(default=None, max_length=120)
    flat_number: Optional[str] = Field(default=None, max_length=64)
    mobile_number: Optional[str] = Field(default=None, max_length=32)
    email: Optional[str] = Field(default=None, max_length=160)
    app_username: Optional[str] = Field(default=None, max_length=64)
    app_password: Optional[str] = Field(default=None, max_length=128)
    notes: Optional[str] = None

    @field_validator("plate_number")
    @classmethod
    def normalize_plate(cls, v: str) -> str:
        norm = normalize_plate_text(v)
        if len(norm) < 2:
            raise ValueError("Plate number must contain at least 2 alphanumeric characters")
        return norm


# --- Companies & 5-Angle Logos ---


class CompanyLogoImageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    company_id: int
    slot_index: int
    angle_label: Optional[str] = None
    filename: str
    has_embedding: bool = False
    file_url: str
    created_at: datetime


class CompanyBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    description: Optional[str] = None
    is_active: bool = True

    @field_validator("name")
    @classmethod
    def clean_name(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Company name cannot be blank")
        return cleaned


class CompanyCreate(CompanyBase):
    pass


class CompanyUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    description: Optional[str] = None
    is_active: Optional[bool] = None


class CompanyOut(BaseModel):
    id: int
    name: str
    description: Optional[str] = None
    is_active: bool
    image_count: int
    images: list[CompanyLogoImageOut]
    created_at: datetime
    updated_at: datetime


# --- Cameras & ROIs ---


class ROIBox(BaseModel):
    x: float = Field(0.1, ge=0.0, le=1.0)
    y: float = Field(0.1, ge=0.0, le=1.0)
    w: float = Field(0.5, gt=0.0, le=1.0)
    h: float = Field(0.5, gt=0.0, le=1.0)


BarrierDriverType = Literal["NONE", "MOCK", "USB_RELAY", "HTTP_RELAY", "USB_AND_HTTP"]


def normalize_barrier_driver(value: Optional[str]) -> Optional[str]:
    """Normalize barrier driver aliases (including DUAL -> USB_AND_HTTP, MONITOR -> NONE)."""
    if value is None:
        return None
    cleaned = str(value).strip().upper().replace("-", "_").replace("+", "_")
    aliases = {
        "NONE": "NONE",
        "NO_BARRIER": "NONE",
        "MONITOR": "NONE",
        "MONITOR_ONLY": "NONE",
        "DUAL": "USB_AND_HTTP",
        "BOTH": "USB_AND_HTTP",
        "USB_HTTP": "USB_AND_HTTP",
        "USB_AND_HTTP": "USB_AND_HTTP",
        "USB": "USB_RELAY",
        "USB_RELAY": "USB_RELAY",
        "HTTP": "HTTP_RELAY",
        "HTTP_RELAY": "HTTP_RELAY",
        "MOCK": "MOCK",
    }
    return aliases.get(cleaned, cleaned)


CameraTypeLiteral = Literal["ENTRY", "EXIT"]
SpeedProfileLiteral = Literal["HIGH_SPEED_25KMH", "STANDARD"]
StreamModeLiteral = Literal["AUTO_BEST", "MAIN_STREAM", "SUB_STREAM"]


class CameraBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    source_url: str = Field(..., min_length=1, max_length=500)
    gate_name: str = Field(default="Main Gate", min_length=1, max_length=120)
    camera_type: CameraTypeLiteral = "ENTRY"
    speed_profile: SpeedProfileLiteral = "HIGH_SPEED_25KMH"
    stream_mode: StreamModeLiteral = "AUTO_BEST"
    windshield_enabled: bool = False
    is_active: bool = True
    plate_roi: ROIBox = Field(
        default_factory=lambda: ROIBox(x=0.1, y=0.5, w=0.8, h=0.4)
    )
    windshield_roi: ROIBox = Field(
        default_factory=lambda: ROIBox(x=0.2, y=0.1, w=0.6, h=0.35)
    )
    plate_confidence_threshold: float = Field(default=0.50, ge=0.1, le=1.0)
    logo_confidence_threshold: float = Field(default=0.72, ge=0.1, le=1.0)
    cooldown_seconds: int = Field(default=5, ge=1, le=300)
    barrier_driver: BarrierDriverType = "MOCK"
    barrier_config: dict[str, Any] = Field(default_factory=dict)

    @field_validator("camera_type", mode="before")
    @classmethod
    def _clean_cam_type(cls, v: Any) -> str:
        val = str(v or "ENTRY").strip().upper()
        return val if val in ("ENTRY", "EXIT") else "ENTRY"

    @field_validator("barrier_driver", mode="before")
    @classmethod
    def _clean_driver(cls, v: Any) -> Any:
        return normalize_barrier_driver(v)

    @field_validator("source_url")
    @classmethod
    def validate_source_url(cls, v: str) -> str:
        cleaned = v.strip()
        allowed_prefixes = ("rtsp://", "rtsps://", "http://", "https://", "webcam://", "file://")
        if not cleaned.startswith(allowed_prefixes):
            raise ValueError(
                "Camera source_url must start with rtsp://, rtsps://, http://, https://, webcam://, or file://"
            )
        return cleaned


class CameraCreate(CameraBase):
    pass


class CameraUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    source_url: Optional[str] = Field(default=None, min_length=1, max_length=500)
    gate_name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    camera_type: Optional[CameraTypeLiteral] = None
    speed_profile: Optional[SpeedProfileLiteral] = None
    stream_mode: Optional[StreamModeLiteral] = None
    windshield_enabled: Optional[bool] = None
    is_active: Optional[bool] = None
    plate_roi: Optional[ROIBox] = None
    windshield_roi: Optional[ROIBox] = None
    plate_confidence_threshold: Optional[float] = Field(default=None, ge=0.1, le=1.0)
    logo_confidence_threshold: Optional[float] = Field(default=None, ge=0.1, le=1.0)
    cooldown_seconds: Optional[int] = Field(default=None, ge=1, le=300)
    barrier_driver: Optional[BarrierDriverType] = None
    barrier_config: Optional[dict[str, Any]] = None

    @field_validator("camera_type", mode="before")
    @classmethod
    def _clean_cam_type(cls, v: Any) -> Optional[str]:
        if v is None:
            return None
        val = str(v).strip().upper()
        return val if val in ("ENTRY", "EXIT") else "ENTRY"

    @field_validator("barrier_driver", mode="before")
    @classmethod
    def _clean_driver(cls, v: Any) -> Any:
        return normalize_barrier_driver(v)


class CameraROIUpdate(BaseModel):
    plate_roi: Optional[ROIBox] = None
    windshield_roi: Optional[ROIBox] = None


class CameraOut(BaseModel):
    id: int
    name: str
    source_url: str
    gate_name: str
    camera_type: str = "ENTRY"
    speed_profile: str = "HIGH_SPEED_25KMH"
    stream_mode: str = "AUTO_BEST"
    windshield_enabled: bool = False
    is_active: bool
    plate_roi: ROIBox
    windshield_roi: ROIBox
    plate_confidence_threshold: float
    logo_confidence_threshold: float
    cooldown_seconds: int
    barrier_driver: str
    barrier_config: dict[str, Any]
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_orm_camera(cls, cam: Any) -> "CameraOut":
        return cls(
            id=cam.id,
            name=cam.name,
            source_url=cam.source_url,
            gate_name=cam.gate_name,
            camera_type=getattr(cam, "camera_type", None) or "ENTRY",
            speed_profile=getattr(cam, "speed_profile", None) or "HIGH_SPEED_25KMH",
            stream_mode=getattr(cam, "stream_mode", None) or "AUTO_BEST",
            windshield_enabled=bool(getattr(cam, "windshield_enabled", False)),
            is_active=cam.is_active,
            plate_roi=ROIBox(**json.loads(cam.plate_roi_json)),
            windshield_roi=ROIBox(**json.loads(cam.windshield_roi_json)),
            plate_confidence_threshold=cam.plate_confidence_threshold,
            logo_confidence_threshold=cam.logo_confidence_threshold,
            cooldown_seconds=cam.cooldown_seconds,
            barrier_driver=cam.barrier_driver,
            barrier_config=json.loads(cam.barrier_config_json or "{}"),
            created_at=cam.created_at,
            updated_at=cam.updated_at,
        )


# --- Settings ---


class BulkScanDeleteRequest(BaseModel):
    scan_ids: list[int] = Field(..., min_length=1, max_length=2000)


class SystemSettingsOut(BaseModel):
    service_enabled: bool = True
    service_disabled_reason: str = ""
    barrier_mode: BarrierDriverType = "MOCK"
    simulation_mode: bool = True
    default_cooldown_seconds: int = 5
    barrier_hold_seconds: float = 6.0
    camera_check_interval_minutes: int = 15
    auto_open_threshold: float = 0.50
    guard_confirm_threshold: float = 0.0
    low_accuracy_action: Literal["WAIT_GUARD_REMOTE", "AUTO_OPEN"] = "WAIT_GUARD_REMOTE"
    reverse_logging_enabled: bool = True
    vehicle_only_mode: bool = True
    retention_days: int = 30
    auto_restart_hours: int = 1
    webhook_url: str = ""
    fcm_enabled: bool = False
    http_relay_url: str = ""
    usb_relay_port: str = ""

    @field_validator("auto_restart_hours", mode="before")
    @classmethod
    def _clean_restart_hours(cls, v: Any) -> int:
        try:
            iv = int(v)
        except Exception:
            return 1
        return iv if iv in (0, 1, 3, 6, 9, 12) else 1

    @field_validator("barrier_mode", mode="before")
    @classmethod
    def _clean_mode(cls, v: Any) -> Any:
        return normalize_barrier_driver(v)


class SystemSettingsUpdate(BaseModel):
    service_enabled: Optional[bool] = None
    service_disabled_reason: Optional[str] = None
    barrier_mode: Optional[BarrierDriverType] = None
    simulation_mode: Optional[bool] = None
    default_cooldown_seconds: Optional[int] = Field(default=None, ge=1, le=300)
    barrier_hold_seconds: Optional[float] = Field(default=None, ge=1.0, le=120.0)
    camera_check_interval_minutes: Optional[int] = Field(default=None, ge=1, le=120)
    auto_open_threshold: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    guard_confirm_threshold: Optional[float] = Field(default=None, ge=0.0, le=0.95)
    low_accuracy_action: Optional[Literal["WAIT_GUARD_REMOTE", "AUTO_OPEN"]] = None
    reverse_logging_enabled: Optional[bool] = None
    vehicle_only_mode: Optional[bool] = None
    retention_days: Optional[int] = Field(default=None, ge=1, le=365)
    auto_restart_hours: Optional[Literal[0, 1, 3, 6, 9, 12]] = None
    webhook_url: Optional[str] = None
    fcm_enabled: Optional[bool] = None
    http_relay_url: Optional[str] = None
    usb_relay_port: Optional[str] = None

    @field_validator("barrier_mode", mode="before")
    @classmethod
    def _clean_mode(cls, v: Any) -> Any:
        return normalize_barrier_driver(v)
