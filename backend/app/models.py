"""SQLAlchemy ORM models for the Autonomous Edge ANPR & Barrier System."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import relationship

from app.database import Base


def utcnow() -> datetime:
    """Return timezone-naive UTC datetime for consistent SQLite storage."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class User(Base):
    """Local administrator/operator or resident account."""

    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    username = Column(String(64), unique=True, nullable=False, index=True)
    hashed_password = Column(String(255), nullable=False)
    role = Column(String(32), nullable=False, default="admin")
    resident_id = Column(
        Integer,
        ForeignKey("resident_profiles.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)

    resident = relationship("ResidentProfile", foreign_keys=[resident_id])


class ResidentProfile(Base):
    """Resident/Member profile linked to one or more authorized vehicles."""

    __tablename__ = "resident_profiles"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(120), nullable=False, index=True)
    flat_number = Column(String(64), nullable=False, index=True)
    mobile_number = Column(String(32), nullable=False, index=True)
    email = Column(String(160), nullable=True)
    app_username = Column(String(64), nullable=True, unique=True, index=True)
    is_active = Column(Boolean, nullable=False, default=True)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)
    updated_at = Column(DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    vehicles = relationship("Vehicle", back_populates="resident")


class Vehicle(Base):
    """Authorized or tracked vehicle license plates mapped to a resident/member."""

    __tablename__ = "authorized_vehicles"

    id = Column(Integer, primary_key=True, index=True)
    plate_number = Column(String(32), unique=True, nullable=False, index=True)
    owner_name = Column(String(120), nullable=False)
    resident_id = Column(
        Integer,
        ForeignKey("resident_profiles.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    flat_number = Column(String(64), nullable=True, index=True)
    mobile_number = Column(String(32), nullable=True)
    email = Column(String(160), nullable=True)
    company_name = Column(String(120), nullable=True)
    vehicle_type = Column(String(48), nullable=True, default="Car")
    vehicle_brand = Column(String(64), nullable=True)
    vehicle_model = Column(String(64), nullable=True)
    is_member = Column(Boolean, nullable=False, default=True)
    plate_syntax_valid = Column(Boolean, nullable=False, default=True)
    notes = Column(Text, nullable=True)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)
    updated_at = Column(DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    resident = relationship("ResidentProfile", back_populates="vehicles")


class Company(Base):
    """Company entity owning up to 5 reference windshield logo images."""

    __tablename__ = "companies"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(120), unique=True, nullable=False, index=True)
    description = Column(Text, nullable=True)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)
    updated_at = Column(DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    images = relationship(
        "CompanyLogoImage",
        back_populates="company",
        cascade="all, delete-orphan",
        order_by="CompanyLogoImage.slot_index",
    )


class CompanyLogoImage(Base):
    """Up to 5 angled/lighting logo reference images per company."""

    __tablename__ = "company_logo_images"

    id = Column(Integer, primary_key=True, index=True)
    company_id = Column(
        Integer,
        ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    slot_index = Column(Integer, nullable=False, default=0)
    angle_label = Column(String(64), nullable=True, default="front")
    filename = Column(String(255), nullable=False)
    image_path = Column(String(500), nullable=False)
    embedding_json = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)

    company = relationship("Company", back_populates="images")


class Camera(Base):
    """Gate camera and ROI / barrier configuration."""

    __tablename__ = "cameras"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(120), unique=True, nullable=False, index=True)
    source_url = Column(String(500), nullable=False)
    gate_name = Column(String(120), nullable=False, default="Main Gate")
    camera_type = Column(String(16), nullable=False, default="ENTRY")  # ENTRY | EXIT
    speed_profile = Column(String(32), nullable=False, default="HIGH_SPEED_25KMH")
    stream_mode = Column(String(24), nullable=False, default="AUTO_BEST")  # AUTO_BEST | MAIN_STREAM | SUB_STREAM
    windshield_enabled = Column(Boolean, nullable=False, default=False)
    is_active = Column(Boolean, nullable=False, default=True)
    plate_roi_json = Column(
        Text,
        nullable=False,
        default='{"x": 0.1, "y": 0.5, "w": 0.8, "h": 0.4}',
    )
    windshield_roi_json = Column(
        Text,
        nullable=False,
        default='{"x": 0.2, "y": 0.1, "w": 0.6, "h": 0.35}',
    )
    plate_confidence_threshold = Column(Float, nullable=False, default=0.50)
    logo_confidence_threshold = Column(Float, nullable=False, default=0.72)
    cooldown_seconds = Column(Integer, nullable=False, default=5)
    barrier_driver = Column(String(32), nullable=False, default="MOCK")
    barrier_config_json = Column(Text, nullable=False, default="{}")
    created_at = Column(DateTime, nullable=False, default=utcnow)
    updated_at = Column(DateTime, nullable=False, default=utcnow, onupdate=utcnow)


class ScanLog(Base):
    """Local edge audit log of every ANPR/logo scan event (90-day FIFO retention)."""

    __tablename__ = "scan_logs"

    id = Column(Integer, primary_key=True, index=True)
    camera_id = Column(
        Integer, ForeignKey("cameras.id", ondelete="SET NULL"), nullable=True
    )
    camera_name = Column(String(120), nullable=False)
    camera_type = Column(String(16), nullable=False, default="ENTRY")
    timestamp = Column(DateTime, nullable=False, default=utcnow, index=True)
    scan_status = Column(String(32), nullable=False)
    match_type = Column(String(32), nullable=False)
    detected_text = Column(String(64), nullable=True, index=True)
    vehicle_type = Column(String(32), nullable=False, default="Unknown", index=True)
    vehicle_brand = Column(String(64), nullable=False, default="Unknown", index=True)
    vehicle_model = Column(String(64), nullable=True)
    matched_company = Column(String(120), nullable=True)
    resident_id = Column(
        Integer,
        ForeignKey("resident_profiles.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    member_name = Column(String(120), nullable=True)
    flat_number = Column(String(64), nullable=True, index=True)
    confidence = Column(Float, nullable=False, default=0.0)
    verification_tier = Column(String(24), nullable=False, default="RED_DENIED")
    is_verified = Column(Boolean, nullable=False, default=False)
    is_member_matched = Column(Boolean, nullable=False, default=False)
    guard_action = Column(String(32), nullable=False, default="DENIED")
    response_time_ms = Column(Float, nullable=False, default=0.0)
    barrier_action = Column(String(32), nullable=False, default="CLOSED")
    snapshot_path = Column(String(500), nullable=True)
    snapshot_path_2 = Column(String(500), nullable=True)
    snapshot_path_3 = Column(String(500), nullable=True)
    plate_crop_path = Column(String(500), nullable=True)
    details_json = Column(Text, nullable=True)


class BulkUploadBatch(Base):
    """Tracks Excel bulk vehicle/resident upload batches."""

    __tablename__ = "bulk_upload_batches"

    id = Column(Integer, primary_key=True, index=True)
    filename = Column(String(255), nullable=False)
    total_rows = Column(Integer, nullable=False, default=0)
    imported_count = Column(Integer, nullable=False, default=0)
    duplicate_count = Column(Integer, nullable=False, default=0)
    invalid_syntax_count = Column(Integer, nullable=False, default=0)
    missing_fields_count = Column(Integer, nullable=False, default=0)
    uploaded_by = Column(String(64), nullable=False, default="admin")
    created_at = Column(DateTime, nullable=False, default=utcnow, index=True)

    items = relationship(
        "BulkUploadItem",
        back_populates="batch",
        cascade="all, delete-orphan",
        order_by="BulkUploadItem.row_number",
    )


class BulkUploadItem(Base):
    """Individual row validation record for bulk Excel upload (duplicates / invalid / non-member)."""

    __tablename__ = "bulk_upload_items"

    id = Column(Integer, primary_key=True, index=True)
    batch_id = Column(
        Integer,
        ForeignKey("bulk_upload_batches.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    row_number = Column(Integer, nullable=False)
    raw_plate = Column(String(64), nullable=True)
    normalized_plate = Column(String(32), nullable=True)
    member_name = Column(String(120), nullable=True)
    flat_number = Column(String(64), nullable=True)
    mobile_number = Column(String(32), nullable=True)
    email = Column(String(160), nullable=True)
    vehicle_type = Column(String(48), nullable=True, default="Car")
    validation_status = Column(String(32), nullable=False, index=True)
    error_reason = Column(Text, nullable=True)
    is_non_member = Column(Boolean, nullable=False, default=True)
    resolved = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime, nullable=False, default=utcnow)

    batch = relationship("BulkUploadBatch", back_populates="items")


class SystemSetting(Base):
    """Persistent key-value edge configuration."""

    __tablename__ = "system_settings"

    key = Column(String(120), primary_key=True)
    value = Column(Text, nullable=False)
    updated_at = Column(DateTime, nullable=False, default=utcnow, onupdate=utcnow)


class AlertQueue(Base):
    """Offline-resilient queue for optional internet webhook/FCM alerts."""

    __tablename__ = "alert_queue"

    id = Column(Integer, primary_key=True, index=True)
    target_type = Column(String(32), nullable=False, default="webhook")
    payload_json = Column(Text, nullable=False)
    status = Column(String(32), nullable=False, default="PENDING", index=True)
    attempts = Column(Integer, nullable=False, default=0)
    last_error = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)
    sent_at = Column(DateTime, nullable=True)


class AuditLog(Base):
    """Audit trail for manual barrier overrides and administrative actions."""

    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    username = Column(String(64), nullable=False)
    action = Column(String(64), nullable=False)
    camera_id = Column(
        Integer, ForeignKey("cameras.id", ondelete="SET NULL"), nullable=True
    )
    details = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow, index=True)


class PasswordResetRequest(Base):
    """Short-lived 6-digit OTP & Admin-authorized password reset tokens."""

    __tablename__ = "password_reset_requests"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    username = Column(String(64), nullable=False, index=True)
    role = Column(String(32), nullable=False, default="admin")
    otp_hash = Column(String(128), nullable=False)
    admin_visible_otp = Column(String(16), nullable=True)
    attempts = Column(Integer, nullable=False, default=0)
    expires_at = Column(DateTime, nullable=False)
    used_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow)
