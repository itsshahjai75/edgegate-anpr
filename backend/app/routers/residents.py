"""CRUD for Resident/Member Profiles and 1-Click Plate-to-Resident Mapping."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import or_
from sqlalchemy.orm import Session, selectinload

from app.database import get_db
from app.models import ResidentProfile, User, Vehicle
from app.schemas import (
    MapPlateToResidentRequest,
    ResidentCreate,
    ResidentOut,
    ResidentUpdate,
    VehicleOut,
    validate_plate_syntax,
)
from app.security import get_current_user, hash_password


router = APIRouter(
    prefix="/api/residents",
    tags=["Residents"],
    dependencies=[Depends(get_current_user)],
)


def _require_admin(user: User) -> None:
    if user.role == "resident":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin or guard privileges required",
        )


def _sync_resident_user_account(
    db: Session,
    resident: ResidentProfile,
    app_username: Optional[str],
    app_password: Optional[str],
) -> None:
    desired_username = (app_username or "").strip() or resident.app_username or resident.mobile_number.strip()
    if not app_password and not app_username:
        return
    if not desired_username:
        return

    existing_user = db.query(User).filter(User.resident_id == resident.id).first()
    if existing_user is None:
        conflict = db.query(User).filter(User.username == desired_username).first()
        if conflict:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"App login username '{desired_username}' is already taken",
            )
        pwd = app_password or "123456"
        user = User(
            username=desired_username,
            hashed_password=hash_password(pwd),
            role="resident",
            resident_id=resident.id,
            is_active=resident.is_active,
        )
        db.add(user)
        resident.app_username = desired_username
    else:
        if desired_username != existing_user.username:
            conflict = (
                db.query(User)
                .filter(User.username == desired_username, User.id != existing_user.id)
                .first()
            )
            if conflict:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"App login username '{desired_username}' is already taken",
                )
            existing_user.username = desired_username
            resident.app_username = desired_username
        if app_password:
            existing_user.hashed_password = hash_password(app_password)
        existing_user.is_active = resident.is_active


@router.get("", response_model=list[ResidentOut])
def list_residents(
    search: Optional[str] = Query(default=None),
    flat: Optional[str] = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ResidentOut]:
    _require_admin(current_user)
    query = db.query(ResidentProfile).options(selectinload(ResidentProfile.vehicles))
    if flat:
        query = query.filter(ResidentProfile.flat_number.ilike(f"%{flat.strip()}%"))
    if search:
        term = f"%{search.strip()}%"
        query = query.filter(
            or_(
                ResidentProfile.name.ilike(term),
                ResidentProfile.flat_number.ilike(term),
                ResidentProfile.mobile_number.ilike(term),
                ResidentProfile.email.ilike(term),
            )
        )
    rows = query.order_by(ResidentProfile.flat_number.asc(), ResidentProfile.name.asc()).all()
    return [ResidentOut.model_validate(r) for r in rows]


@router.post("", response_model=ResidentOut, status_code=status.HTTP_201_CREATED)
def create_resident(
    payload: ResidentCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ResidentOut:
    _require_admin(current_user)
    resident = ResidentProfile(
        name=payload.name.strip(),
        flat_number=payload.flat_number.strip(),
        mobile_number=payload.mobile_number.strip(),
        email=(payload.email or "").strip() or None,
        is_active=payload.is_active,
        notes=payload.notes,
    )
    db.add(resident)
    db.flush()

    # Automatically provision Resident App credentials if username or password given (or default mobile+1234)
    app_user = (payload.app_username or "").strip() or payload.mobile_number.strip()
    app_pwd = payload.app_password or "1234"
    _sync_resident_user_account(db, resident, app_user, app_pwd)

    db.commit()
    db.refresh(resident)
    return ResidentOut.model_validate(resident)


@router.put("/{resident_id}", response_model=ResidentOut)
def update_resident(
    resident_id: int,
    payload: ResidentUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ResidentOut:
    _require_admin(current_user)
    resident = (
        db.query(ResidentProfile)
        .options(selectinload(ResidentProfile.vehicles))
        .filter(ResidentProfile.id == resident_id)
        .first()
    )
    if not resident:
        raise HTTPException(status_code=404, detail="Resident not found")

    updates = payload.model_dump(exclude_unset=True)
    app_username = updates.pop("app_username", None)
    app_password = updates.pop("app_password", None)
    for k, v in updates.items():
        if isinstance(v, str):
            v = v.strip()
        setattr(resident, k, v)

    _sync_resident_user_account(db, resident, app_username, app_password)

    # Keep linked vehicles metadata synchronized
    for veh in resident.vehicles:
        veh.owner_name = resident.name
        veh.flat_number = resident.flat_number
        veh.mobile_number = resident.mobile_number
        veh.email = resident.email

    db.commit()
    db.refresh(resident)
    return ResidentOut.model_validate(resident)


@router.delete("/{resident_id}")
def delete_resident(
    resident_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    _require_admin(current_user)
    resident = db.query(ResidentProfile).filter(ResidentProfile.id == resident_id).first()
    if not resident:
        raise HTTPException(status_code=404, detail="Resident not found")
    db.query(User).filter(User.resident_id == resident_id).delete(synchronize_session=False)
    db.delete(resident)
    db.commit()
    return {"status": "deleted", "id": resident_id}


@router.post("/map-plate", response_model=VehicleOut)
def map_plate_to_resident(
    payload: MapPlateToResidentRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> VehicleOut:
    """Link a detected or new vehicle plate to an existing resident or create a new resident inline."""
    _require_admin(current_user)

    resident: Optional[ResidentProfile] = None
    if payload.resident_id:
        resident = db.query(ResidentProfile).filter(ResidentProfile.id == payload.resident_id).first()
        if not resident:
            raise HTTPException(status_code=404, detail="Selected resident not found")
    else:
        if not (payload.name and payload.flat_number and payload.mobile_number):
            raise HTTPException(
                status_code=400,
                detail="Select an existing resident OR enter Name, Flat Number, and Mobile Number",
            )
        resident = ResidentProfile(
            name=payload.name.strip(),
            flat_number=payload.flat_number.strip(),
            mobile_number=payload.mobile_number.strip(),
            email=(payload.email or "").strip() or None,
            is_active=True,
        )
        db.add(resident)
        db.flush()
        _sync_resident_user_account(
            db,
            resident,
            (payload.app_username or "").strip() or resident.mobile_number,
            payload.app_password or "1234",
        )

    syntax_ok, norm_plate, _ = validate_plate_syntax(payload.plate_number)
    vehicle = db.query(Vehicle).filter(Vehicle.plate_number == payload.plate_number).first()
    if vehicle:
        vehicle.resident_id = resident.id
        vehicle.owner_name = resident.name
        vehicle.flat_number = resident.flat_number
        vehicle.mobile_number = resident.mobile_number
        vehicle.email = resident.email
        vehicle.vehicle_type = payload.vehicle_type or vehicle.vehicle_type
        vehicle.is_member = True
        vehicle.is_active = True
        vehicle.plate_syntax_valid = syntax_ok
        if payload.notes:
            vehicle.notes = payload.notes
    else:
        vehicle = Vehicle(
            plate_number=payload.plate_number,
            owner_name=resident.name,
            resident_id=resident.id,
            flat_number=resident.flat_number,
            mobile_number=resident.mobile_number,
            email=resident.email,
            vehicle_type=payload.vehicle_type or "Car",
            is_member=True,
            is_active=True,
            plate_syntax_valid=syntax_ok,
            notes=payload.notes,
        )
        db.add(vehicle)

    db.commit()
    db.refresh(vehicle)
    return VehicleOut.model_validate(vehicle)
