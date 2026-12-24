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
from app.services.ws_hub import ws_hub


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
        data["flat_number"] = (data.get("flat_number") or res.flat_number or "").strip() or None
        data["mobile_number"] = (data.get("mobile_number") or res.mobile_number or "").strip() or None
        data["email"] = (data.get("email") or res.email or "").strip() or None
        if not data.get("flat_number"):
            raise HTTPException(status_code=400, detail="Flat Number is required for vehicle entry.")
    else:
        flat_val = (data.get("flat_number") or "").strip()
        if not flat_val:
            raise HTTPException(status_code=400, detail="Flat Number and Number Plate are required for vehicle entry.")
        data["flat_number"] = flat_val
        owner_val = (data.get("owner_name") or "").strip() or f"Flat {flat_val}"
        data["owner_name"] = owner_val
        mob_val = (data.get("mobile_number") or "").strip()
        data["mobile_number"] = mob_val or None
        data["email"] = (data.get("email") or "").strip() or None
        # Auto-link/create resident profile safely without duplicate app_username conflicts
        res_query = db.query(ResidentProfile).filter(ResidentProfile.flat_number == flat_val)
        existing_res = (
            res_query.filter(ResidentProfile.mobile_number == mob_val).first()
            if mob_val
            else res_query.first()
        )
        if existing_res is None:
            existing_res = ResidentProfile(
                name=owner_val,
                flat_number=flat_val,
                mobile_number=mob_val,
                email=data["email"],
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
    ws_hub.broadcast_sync(
        "vehicles",
        "created",
        entity_id=vehicle.id,
        resident_id=vehicle.resident_id,
        extra={"plate_number": vehicle.plate_number},
    )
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
    ws_hub.broadcast_sync(
        "vehicles",
        "updated",
        entity_id=vehicle.id,
        resident_id=vehicle.resident_id,
        extra={"plate_number": vehicle.plate_number, "is_active": vehicle.is_active},
    )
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
    ws_hub.broadcast_sync(
        "vehicles",
        "toggled",
        entity_id=vehicle.id,
        resident_id=vehicle.resident_id,
        extra={"plate_number": vehicle.plate_number, "is_active": vehicle.is_active},
    )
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
    res_id = vehicle.resident_id
    db.delete(vehicle)
    db.commit()
    ws_hub.broadcast_sync("vehicles", "deleted", entity_id=vehicle_id, resident_id=res_id)
    return {"status": "deleted", "id": vehicle_id}
