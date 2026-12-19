"""CRUD endpoints for authorized vehicle license plates."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import ResidentProfile, User, Vehicle
from app.schemas import VehicleCreate, VehicleOut, VehicleUpdate, validate_plate_syntax
from app.security import get_current_user


router = APIRouter(
    prefix="/api/vehicles",
    tags=["Vehicles"],
    dependencies=[Depends(get_current_user)],
)


@router.get("", response_model=list[VehicleOut])
def list_vehicles(
    search: Optional[str] = Query(default=None),
    active_only: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> list[VehicleOut]:
    """List authorized vehicles with optional search and active filter."""
    query = db.query(Vehicle)
    if active_only:
        query = query.filter(Vehicle.is_active.is_(True))
    if search:
        term = f"%{search.strip()}%"
        query = query.filter(
            or_(
                Vehicle.plate_number.ilike(term),
                Vehicle.owner_name.ilike(term),
                Vehicle.flat_number.ilike(term),
                Vehicle.mobile_number.ilike(term),
                Vehicle.company_name.ilike(term),
            )
        )
    vehicles = query.order_by(Vehicle.id.desc()).all()
    return [VehicleOut.model_validate(v) for v in vehicles]


@router.post("", response_model=VehicleOut, status_code=status.HTTP_201_CREATED)
def create_vehicle(
    payload: VehicleCreate,
    db: Session = Depends(get_db),
) -> VehicleOut:
    """Register a new authorized license plate (with optional ResidentProfile mapping)."""
    existing = (
        db.query(Vehicle)
        .filter(Vehicle.plate_number == payload.plate_number)
        .first()
    )
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Vehicle with plate {payload.plate_number} already exists",
        )

    data = payload.model_dump()
    if data.get("resident_id"):
        res = db.query(ResidentProfile).filter(ResidentProfile.id == data["resident_id"]).first()
        if not res:
            raise HTTPException(status_code=404, detail="Resident profile not found")
        data["owner_name"] = res.name
        data["flat_number"] = res.flat_number
        data["mobile_number"] = res.mobile_number
        data["email"] = res.email
    else:
        if not (data.get("owner_name") or "").strip():
            raise HTTPException(status_code=400, detail="owner_name or resident_id is required")
        # Auto-link/create resident profile when flat_number + mobile_number are supplied
        if data.get("flat_number") and data.get("mobile_number"):
            existing_res = (
                db.query(ResidentProfile)
                .filter(
                    ResidentProfile.flat_number == data["flat_number"].strip(),
                    ResidentProfile.mobile_number == data["mobile_number"].strip(),
                )
                .first()
            )
            if existing_res is None:
                existing_res = ResidentProfile(
                    name=data["owner_name"].strip(),
                    flat_number=data["flat_number"].strip(),
                    mobile_number=data["mobile_number"].strip(),
                    email=(data.get("email") or "").strip() or None,
                )
                db.add(existing_res)
                db.flush()
            data["resident_id"] = existing_res.id

    syntax_ok, _, _ = validate_plate_syntax(data["plate_number"])
    data["plate_syntax_valid"] = syntax_ok
    vehicle = Vehicle(**data)
    db.add(vehicle)
    db.commit()
    db.refresh(vehicle)
    return VehicleOut.model_validate(vehicle)


@router.get("/{vehicle_id}", response_model=VehicleOut)
def get_vehicle(vehicle_id: int, db: Session = Depends(get_db)) -> VehicleOut:
    """Fetch a single authorized vehicle by ID."""
    vehicle = db.query(Vehicle).filter(Vehicle.id == vehicle_id).first()
    if not vehicle:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Vehicle not found")
    return VehicleOut.model_validate(vehicle)


@router.put("/{vehicle_id}", response_model=VehicleOut)
def update_vehicle(
    vehicle_id: int,
    payload: VehicleUpdate,
    db: Session = Depends(get_db),
) -> VehicleOut:
    """Update an authorized vehicle."""
    vehicle = db.query(Vehicle).filter(Vehicle.id == vehicle_id).first()
    if not vehicle:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Vehicle not found")

    updates = payload.model_dump(exclude_unset=True)
    if "plate_number" in updates and updates["plate_number"] != vehicle.plate_number:
        duplicate = (
            db.query(Vehicle)
            .filter(
                Vehicle.plate_number == updates["plate_number"],
                Vehicle.id != vehicle_id,
            )
            .first()
        )
        if duplicate:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Plate {updates['plate_number']} already registered",
            )

    for key, value in updates.items():
        setattr(vehicle, key, value)

    db.commit()
    db.refresh(vehicle)
    return VehicleOut.model_validate(vehicle)


@router.patch("/{vehicle_id}/toggle", response_model=VehicleOut)
def toggle_vehicle(vehicle_id: int, db: Session = Depends(get_db)) -> VehicleOut:
    """Toggle active/inactive status of an authorized vehicle."""
    vehicle = db.query(Vehicle).filter(Vehicle.id == vehicle_id).first()
    if not vehicle:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Vehicle not found")
    vehicle.is_active = not vehicle.is_active
    db.commit()
    db.refresh(vehicle)
    return VehicleOut.model_validate(vehicle)


@router.delete("/{vehicle_id}", status_code=status.HTTP_200_OK)
def delete_vehicle(
    vehicle_id: int,
    _user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Delete an authorized vehicle."""
    vehicle = db.query(Vehicle).filter(Vehicle.id == vehicle_id).first()
    if not vehicle:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Vehicle not found")
    db.delete(vehicle)
    db.commit()
    return {"status": "deleted", "id": vehicle_id}
