"""First-Time Setup Wizard, JWT Authentication, OTP & Admin-Authorized Password Recovery."""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import threading
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.config import DATA_DIR, ensure_directories
from app.database import get_db
from app.models import (
    AuditLog,
    PasswordResetRequest,
    ResidentProfile,
    SystemSetting,
    User,
    utcnow,
)
from app.rate_limit import enforce_login_rate_limit
from app.schemas import (
    AdminResetUserPasswordRequest,
    ChangePasswordRequest,
    ForgotPasswordRequest,
    LoginRequest,
    ResetPasswordWithOtpRequest,
    SetupRequest,
    SetupStatusOut,
    TokenResponse,
    UserOut,
)
from app.security import (
    create_access_token,
    get_current_user,
    hash_password,
    verify_password,
)
from app.services.trace_logger import trace_logger
from app.services.ws_hub import to_iso_utc


router = APIRouter(tags=["Authentication"])


@router.get("/setup-status", response_model=SetupStatusOut)
def get_setup_status(db: Session = Depends(get_db)) -> SetupStatusOut:
    """Check whether the initial admin account has been configured."""
    count = db.query(User).count()
    return SetupStatusOut(needs_setup=count == 0, user_count=count)


@router.post(
    "/setup",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
)
def first_time_setup(
    payload: SetupRequest,
    db: Session = Depends(get_db),
) -> TokenResponse:
    """Create the initial Admin account only when no users exist."""
    existing_count = db.query(User).count()
    if existing_count > 0:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="First-time setup has already been completed",
        )

    admin = User(
        username=payload.username,
        hashed_password=hash_password(payload.password),
        role="admin",
        is_active=True,
    )
    db.add(admin)
    db.flush()

    db.add(
        AuditLog(
            user_id=admin.id,
            username=admin.username,
            action="FIRST_TIME_SETUP",
            details="Initial admin account created via Setup Wizard",
        )
    )
    db.commit()
    db.refresh(admin)

    token = create_access_token(subject=admin.username, user_id=admin.id, role=admin.role)
    return TokenResponse(
        access_token=token,
        user=UserOut.model_validate(admin),
    )


@router.post(
    "/login",
    response_model=TokenResponse,
    dependencies=[Depends(enforce_login_rate_limit)],
)
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> TokenResponse:
    """Authenticate an admin/operator and issue a JWT bearer token."""
    user = db.query(User).filter(User.username == payload.username.strip()).first()
    if not user or not verify_password(payload.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is disabled",
        )

    token = create_access_token(subject=user.username, user_id=user.id, role=user.role)
    return TokenResponse(
        access_token=token,
        user=UserOut.model_validate(user),
    )


@router.get("/me", response_model=UserOut)
def get_me(current_user: User = Depends(get_current_user)) -> UserOut:
    """Return the authenticated user's profile."""
    return UserOut.model_validate(current_user)


@router.post("/change-password")
def change_password(
    payload: ChangePasswordRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Update the authenticated user's password."""
    if not verify_password(payload.current_password, current_user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect",
        )
    current_user.hashed_password = hash_password(payload.new_password)
    db.add(
        AuditLog(
            user_id=current_user.id,
            username=current_user.username,
            action="CHANGE_PASSWORD",
            details="Admin password updated",
        )
    )
    db.commit()
    return {"status": "ok", "message": "Password updated successfully"}


def _hash_otp(user_id: int, otp: str) -> str:
    raw = f"edgegate-otp:{user_id}:{otp.strip()}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _resolve_user_for_reset(db: Session, identifier: str) -> Optional[User]:
    cleaned = (identifier or "").strip()
    if not cleaned:
        return None
    user = db.query(User).filter(User.username == cleaned).first()
    if user is not None:
        return user
    # Allow residents/members to identify via registered mobile number or email
    res = (
        db.query(ResidentProfile)
        .filter(
            (ResidentProfile.mobile_number == cleaned)
            | (ResidentProfile.email == cleaned)
            | (ResidentProfile.app_username == cleaned)
        )
        .first()
    )
    if res is not None:
        return db.query(User).filter(User.resident_id == res.id).first()
    return None


def _dispatch_otp_webhook(username: str, role: str, otp: str) -> None:
    try:
        from app.database import SessionLocal

        webhook_url = ""
        with SessionLocal() as db:
            row = db.query(SystemSetting).filter(SystemSetting.key == "webhook_url").first()
            if row and row.value:
                webhook_url = str(json.loads(row.value) or "").strip()
        if not webhook_url.startswith(("http://", "https://")):
            return
        import httpx

        httpx.post(
            webhook_url,
            json={
                "event": "password_reset_otp",
                "username": username,
                "role": role,
                "otp": otp,
                "expires_minutes": 10,
                "message": f"EdgeGate ANPR OTP for '{username}': {otp} (valid 10 min)",
            },
            timeout=5.0,
        )
    except Exception:
        pass


@router.post("/forgot-password", dependencies=[Depends(enforce_login_rate_limit)])
def request_password_reset_otp(
    payload: ForgotPasswordRequest,
    db: Session = Depends(get_db),
) -> dict:
    """Issue a 10-minute 6-digit authorization OTP for forgotten passwords (Admin, Guard, or Member)."""
    user = _resolve_user_for_reset(db, payload.username)
    if user is not None and user.is_active:
        now = utcnow()
        # Invalidate prior active OTPs for this user
        (
            db.query(PasswordResetRequest)
            .filter(
                PasswordResetRequest.user_id == user.id,
                PasswordResetRequest.used_at.is_(None),
            )
            .update({"used_at": now})
        )
        otp = f"{secrets.randbelow(900000) + 100000:06d}"
        expires = now + timedelta(minutes=10)
        reset_row = PasswordResetRequest(
            user_id=user.id,
            username=user.username,
            role=user.role,
            otp_hash=_hash_otp(user.id, otp),
            # Guard/Member OTPs can be read by an authorized Admin inside Settings; Admin OTP requires server file/webhook
            admin_visible_otp=None if user.role == "admin" else otp,
            attempts=0,
            expires_at=expires,
        )
        db.add(reset_row)
        db.add(
            AuditLog(
                user_id=user.id,
                username=user.username,
                action="PASSWORD_RESET_OTP_REQUESTED",
                details=f"Issued 10-min authorization OTP for role={user.role}",
            )
        )
        db.commit()

        # Write local Gate PC authorization OTP file (strictly on server disk, never returned over HTTP)
        try:
            ensure_directories()
            local_exp = datetime.now().astimezone() + timedelta(minutes=10)
            otp_file = DATA_DIR / "password_reset_otp.txt"
            otp_file.write_text(
                "==================================================\n"
                "EdgeGate ANPR - Password Reset Authorization OTP\n"
                "==================================================\n"
                f"Username : {user.username}\n"
                f"Role     : {user.role}\n"
                f"6-Digit OTP : {otp}\n"
                f"Valid Until : {local_exp.strftime('%d-%m-%Y %I:%M:%S %p %Z')}\n"
                "==================================================\n",
                encoding="utf-8",
            )
        except OSError:
            pass

        trace_logger.log("AUTH", f"Password reset OTP requested for user='{user.username}' role={user.role}")
        threading.Thread(
            target=_dispatch_otp_webhook,
            args=(user.username, user.role, otp),
            name="otp-webhook",
            daemon=True,
        ).start()

    return {
        "status": "ok",
        "message": (
            "If the account exists, a 6-digit OTP (valid 10 min) has been issued. "
            "Guards/Members: ask your Admin in Settings -> Password Recovery. "
            "Admin: check configured Webhook or 'password_reset_otp.txt' on the Gate Server PC."
        ),
    }


@router.post("/reset-password", dependencies=[Depends(enforce_login_rate_limit)])
def reset_password_with_otp(
    payload: ResetPasswordWithOtpRequest,
    db: Session = Depends(get_db),
) -> dict:
    """Verify the 6-digit authorization OTP and reset password."""
    user = _resolve_user_for_reset(db, payload.username)
    if user is None or not user.is_active:
        raise HTTPException(status_code=400, detail="Invalid username or OTP")

    now = utcnow()
    req_row = (
        db.query(PasswordResetRequest)
        .filter(
            PasswordResetRequest.user_id == user.id,
            PasswordResetRequest.used_at.is_(None),
            PasswordResetRequest.expires_at >= now,
        )
        .order_by(PasswordResetRequest.id.desc())
        .first()
    )
    if req_row is None:
        raise HTTPException(status_code=400, detail="OTP expired or not requested. Please request a new OTP.")

    if req_row.attempts >= 5:
        req_row.used_at = now
        req_row.admin_visible_otp = None
        db.commit()
        raise HTTPException(status_code=400, detail="Too many wrong OTP attempts. Please request a new OTP.")

    cand_hash = _hash_otp(user.id, payload.otp)
    if not hmac.compare_digest(req_row.otp_hash, cand_hash):
        req_row.attempts = int(req_row.attempts or 0) + 1
        if req_row.attempts >= 5:
            req_row.used_at = now
            req_row.admin_visible_otp = None
        db.commit()
        remaining = max(0, 5 - req_row.attempts)
        raise HTTPException(
            status_code=400,
            detail=f"Incorrect OTP ({remaining} attempt(s) remaining).",
        )

    user.hashed_password = hash_password(payload.new_password)
    req_row.used_at = now
    req_row.admin_visible_otp = None
    db.add(
        AuditLog(
            user_id=user.id,
            username=user.username,
            action="PASSWORD_RESET_VIA_OTP",
            details=f"Password reset authorized via 6-digit OTP for '{user.username}'",
        )
    )
    db.commit()

    try:
        (DATA_DIR / "password_reset_otp.txt").unlink(missing_ok=True)
    except OSError:
        pass

    trace_logger.log("AUTH", f"Password successfully reset via OTP for user='{user.username}'")
    return {"status": "ok", "message": f"Password reset successfully for {user.username}. Please sign in."}


@router.get("/users")
def list_users_and_recovery_requests(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Admin-only view of portal/mobile accounts and active non-admin OTP recovery requests."""
    if str(current_user.role).lower() != "admin":
        raise HTTPException(status_code=403, detail="Admin privileges required")

    users = db.query(User).order_by(User.id.asc()).all()
    now = utcnow()
    active_otps = (
        db.query(PasswordResetRequest)
        .filter(
            PasswordResetRequest.used_at.is_(None),
            PasswordResetRequest.expires_at >= now,
        )
        .order_by(PasswordResetRequest.id.desc())
        .all()
    )
    return {
        "users": [
            {
                "id": u.id,
                "username": u.username,
                "role": u.role,
                "is_active": u.is_active,
                "resident_name": u.resident.name if u.resident else None,
                "flat_number": u.resident.flat_number if u.resident else None,
                "mobile_number": u.resident.mobile_number if u.resident else None,
                "created_at": to_iso_utc(u.created_at),
            }
            for u in users
        ],
        "active_otp_requests": [
            {
                "id": r.id,
                "username": r.username,
                "role": r.role,
                "otp": r.admin_visible_otp,
                "expires_at": to_iso_utc(r.expires_at),
                "created_at": to_iso_utc(r.created_at),
            }
            for r in active_otps
        ],
    }


@router.post("/admin-reset-password")
def admin_authorized_password_reset(
    payload: AdminResetUserPasswordRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Allow an authenticated Admin to directly reset a forgotten user/guard/member password."""
    if str(current_user.role).lower() != "admin":
        raise HTTPException(status_code=403, detail="Admin privileges required")

    target = db.query(User).filter(User.id == payload.user_id).first()
    if target is None:
        raise HTTPException(status_code=404, detail="User account not found")

    target.hashed_password = hash_password(payload.new_password)
    now = utcnow()
    (
        db.query(PasswordResetRequest)
        .filter(
            PasswordResetRequest.user_id == target.id,
            PasswordResetRequest.used_at.is_(None),
        )
        .update({"used_at": now, "admin_visible_otp": None})
    )
    db.add(
        AuditLog(
            user_id=current_user.id,
            username=current_user.username,
            action="ADMIN_AUTHORIZED_PASSWORD_RESET",
            details=f"Admin '{current_user.username}' authorized password reset for '{target.username}'",
        )
    )
    db.commit()
    trace_logger.log(
        "AUTH",
        f"Admin '{current_user.username}' reset password for '{target.username}' (role={target.role})",
    )
    return {
        "status": "ok",
        "message": f"Password updated cleanly for '{target.username}'.",
    }
