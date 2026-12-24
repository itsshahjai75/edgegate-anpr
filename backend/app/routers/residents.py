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
    normalize_plate_text,
    validate_plate_syntax,
)
from app.security import get_current_user, hash_password
from app.services.ws_hub import ws_hub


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


def _pick_unique_app_username(db: Session, base: str, exclude_res_id: Optional[int] = None) -> str:
    clean = "".join(ch for ch in (base or "").strip() if ch.isalnum() or ch in ("_", "-", ".")) or "resident"
    cand = clean
    idx = 1
    while True:
        res_q = db.query(ResidentProfile).filter(ResidentProfile.app_username == cand)
        if exclude_res_id is not None:
            res_q = res_q.filter(ResidentProfile.id != exclude_res_id)
        usr_q = db.query(User).filter(User.username == cand)
        if exclude_res_id is not None:
            usr_q = usr_q.filter(User.resident_id != exclude_res_id)
        if not res_q.first() and not usr_q.first():
            return cand
        idx += 1
        cand = f"{clean}_{idx}"


def _sync_resident_user_account(
    db: Session,
    resident: ResidentProfile,
    app_username: Optional[str],
    app_password: Optional[str],
) -> None:
    explicit_username = (app_username or "").strip()
    desired_username = explicit_username or resident.app_username or (resident.mobile_number or "").strip()
    if not app_password and not explicit_username and not desired_username:
        return
    if not desired_username:
        desired_username = _pick_unique_app_username(
            db, resident.flat_number or f"res{resident.id}", exclude_res_id=resident.id
        )

    existing_user = db.query(User).filter(User.resident_id == resident.id).first()
    if existing_user is None:
        conflict = db.query(User).filter(User.username == desired_username).first()
        if conflict or db.query(ResidentProfile).filter(
            ResidentProfile.app_username == desired_username, ResidentProfile.id != resident.id
        ).first():
            if explicit_username:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"App login username '{desired_username}' is already taken",
                )
            desired_username = _pick_unique_app_username(db, desired_username, exclude_res_id=resident.id)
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
                if explicit_username:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail=f"App login username '{desired_username}' is already taken",
                    )
                desired_username = _pick_unique_app_username(db, desired_username, exclude_res_id=resident.id)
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
    norm_plate = normalize_plate_text(payload.plate_number or "") if payload.plate_number else ""
    flat_val = (payload.flat_number or "").strip() or norm_plate or "N/A"
    mobile_val = (payload.mobile_number or "").strip()

    resident = ResidentProfile(
        name=payload.name.strip(),
        flat_number=flat_val,
        mobile_number=mobile_val,
        email=(payload.email or "").strip() or None,
        is_active=payload.is_active,
        notes=payload.notes,
    )
    db.add(resident)
    db.flush()

    base_login = (payload.app_username or "").strip() or mobile_val or norm_plate or f"{flat_val}_{resident.id}"
    uniq_login = _pick_unique_app_username(db, base_login, exclude_res_id=resident.id) if not payload.app_username else base_login
    _sync_resident_user_account(db, resident, uniq_login if payload.app_username else None, payload.app_password or "1234")
    if not resident.app_username:
        resident.app_username = uniq_login
        db.add(
            User(
                username=uniq_login,
                hashed_password=hash_password(payload.app_password or "1234"),
                role="resident",
                resident_id=resident.id,
                is_active=resident.is_active,
            )
        )

    if norm_plate and len(norm_plate) >= 2:
        existing_veh = db.query(Vehicle).filter(Vehicle.plate_number == norm_plate).first()
        syntax_ok, _, _ = validate_plate_syntax(norm_plate)
        if existing_veh:
            existing_veh.resident_id = resident.id
            existing_veh.owner_name = resident.name
            existing_veh.flat_number = resident.flat_number
            existing_veh.mobile_number = resident.mobile_number or None
            existing_veh.email = resident.email
            existing_veh.vehicle_type = payload.vehicle_type or existing_veh.vehicle_type
            existing_veh.is_member = True
            existing_veh.is_active = True
        else:
            db.add(
                Vehicle(
                    plate_number=norm_plate,
                    owner_name=resident.name,
                    resident_id=resident.id,
                    flat_number=resident.flat_number,
                    mobile_number=resident.mobile_number or None,
                    email=resident.email,
                    vehicle_type=payload.vehicle_type or "4-Wheeler",
                    is_member=True,
                    is_active=True,
                    plate_syntax_valid=syntax_ok,
                )
            )

    db.commit()
    db.refresh(resident)
    ws_hub.broadcast_sync("residents", "created", entity_id=resident.id, resident_id=resident.id)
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
    ws_hub.broadcast_sync("residents", "updated", entity_id=resident.id, resident_id=resident.id)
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
    ws_hub.broadcast_sync("residents", "deleted", entity_id=resident_id, resident_id=resident_id)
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
        if not (payload.name and payload.name.strip()):
            raise HTTPException(
                status_code=400,
                detail="Select an existing resident OR enter Resident Name",
            )
        norm_p = normalize_plate_text(payload.plate_number)
        flat_val = (payload.flat_number or "").strip() or norm_p or "N/A"
        mobile_val = (payload.mobile_number or "").strip()
        resident = ResidentProfile(
            name=payload.name.strip(),
            flat_number=flat_val,
            mobile_number=mobile_val,
            email=(payload.email or "").strip() or None,
            is_active=True,
        )
        db.add(resident)
        db.flush()
        base_user = (payload.app_username or "").strip() or mobile_val or norm_p
        uniq_user = _pick_unique_app_username(db, base_user, exclude_res_id=resident.id) if not payload.app_username else base_user
        _sync_resident_user_account(
            db,
            resident,
            uniq_user if payload.app_username else None,
            payload.app_password or "1234",
        )
        if not resident.app_username:
            resident.app_username = uniq_user
            db.add(
                User(
                    username=uniq_user,
                    hashed_password=hash_password(payload.app_password or "1234"),
                    role="resident",
                    resident_id=resident.id,
                    is_active=True,
                )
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
    ws_hub.broadcast_sync("vehicles", "mapped", entity_id=vehicle.id, resident_id=resident.id)
    ws_hub.broadcast_sync("residents", "updated", entity_id=resident.id, resident_id=resident.id)
    return VehicleOut.model_validate(vehicle)
