"""First-Time Setup Wizard, JWT Authentication, and Password Management."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import AuditLog, User
from app.rate_limit import enforce_login_rate_limit
from app.schemas import (
    ChangePasswordRequest,
    LoginRequest,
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
