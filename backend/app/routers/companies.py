"""CRUD endpoints for companies and up to 5 angled windshield logo images."""

from __future__ import annotations

import io
import json
import shutil
import uuid
from pathlib import Path
from typing import Optional

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    UploadFile,
    status,
)
from fastapi.responses import FileResponse
from PIL import Image, UnidentifiedImageError
from sqlalchemy.orm import Session, selectinload

from app.config import LOGOS_DIR, settings
from app.database import get_db
from app.models import Company, CompanyLogoImage
from app.schemas import (
    CompanyCreate,
    CompanyLogoImageOut,
    CompanyOut,
    CompanyUpdate,
)
from app.security import get_current_user, get_current_user_media
from app.services.logo_matcher import logo_matcher
from app.services.ws_hub import ws_hub


router = APIRouter(
    prefix="/api/companies",
    tags=["Companies & Logos"],
)


def _serialize_logo_image(img: CompanyLogoImage) -> CompanyLogoImageOut:
    return CompanyLogoImageOut(
        id=img.id,
        company_id=img.company_id,
        slot_index=img.slot_index,
        angle_label=img.angle_label,
        filename=img.filename,
        has_embedding=bool(img.embedding_json),
        file_url=f"/api/companies/{img.company_id}/images/{img.id}/file",
        created_at=img.created_at,
    )


def _serialize_company(company: Company) -> CompanyOut:
    images = [_serialize_logo_image(img) for img in company.images]
    return CompanyOut(
        id=company.id,
        name=company.name,
        description=company.description,
        is_active=company.is_active,
        image_count=len(images),
        images=images,
        created_at=company.created_at,
        updated_at=company.updated_at,
    )


def _validate_image_bytes(raw_bytes: bytes) -> str:
    """Verify uploaded bytes form a valid image and return normalized extension."""
    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            fmt = (img.format or "PNG").lower()
            img.verify()
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is not a valid image",
        ) from exc
    if fmt == "jpeg":
        return ".jpg"
    if fmt in ("png", "webp", "bmp"):
        return f".{fmt}"
    return ".png"


@router.get(
    "",
    response_model=list[CompanyOut],
    dependencies=[Depends(get_current_user)],
)
def list_companies(db: Session = Depends(get_db)) -> list[CompanyOut]:
    """List all registered companies and their logo reference images."""
    companies = (
        db.query(Company)
        .options(selectinload(Company.images))
        .order_by(Company.id.desc())
        .all()
    )
    return [_serialize_company(c) for c in companies]


@router.post(
    "",
    response_model=CompanyOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(get_current_user)],
)
def create_company(
    payload: CompanyCreate,
    db: Session = Depends(get_db),
) -> CompanyOut:
    """Create a new company profile for windshield logo matching."""
    existing = db.query(Company).filter(Company.name == payload.name).first()
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Company '{payload.name}' already exists",
        )

    company = Company(**payload.model_dump())
    db.add(company)
    db.commit()
    db.refresh(company)
    ws_hub.broadcast_sync("companies", "created", entity_id=company.id)
    return _serialize_company(company)


@router.get(
    "/{company_id}",
    response_model=CompanyOut,
    dependencies=[Depends(get_current_user)],
)
def get_company(company_id: int, db: Session = Depends(get_db)) -> CompanyOut:
    """Retrieve a company and its up-to-5 logo images."""
    company = (
        db.query(Company)
        .options(selectinload(Company.images))
        .filter(Company.id == company_id)
        .first()
    )
    if not company:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Company not found")
    return _serialize_company(company)


@router.put(
    "/{company_id}",
    response_model=CompanyOut,
    dependencies=[Depends(get_current_user)],
)
def update_company(
    company_id: int,
    payload: CompanyUpdate,
    db: Session = Depends(get_db),
) -> CompanyOut:
    """Update company metadata."""
    company = (
        db.query(Company)
        .options(selectinload(Company.images))
        .filter(Company.id == company_id)
        .first()
    )
    if not company:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Company not found")

    updates = payload.model_dump(exclude_unset=True)
    if "name" in updates and updates["name"] != company.name:
        dup = (
            db.query(Company)
            .filter(Company.name == updates["name"], Company.id != company_id)
            .first()
        )
        if dup:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Company '{updates['name']}' already exists",
            )

    for key, value in updates.items():
        setattr(company, key, value)

    db.commit()
    db.refresh(company)
    ws_hub.broadcast_sync("companies", "updated", entity_id=company.id)
    return _serialize_company(company)


@router.delete(
    "/{company_id}",
    dependencies=[Depends(get_current_user)],
)
def delete_company(company_id: int, db: Session = Depends(get_db)) -> dict:
    """Delete a company and clean up its stored logo files."""
    company = (
        db.query(Company)
        .options(selectinload(Company.images))
        .filter(Company.id == company_id)
        .first()
    )
    if not company:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Company not found")

    company_dir = LOGOS_DIR / f"company_{company_id}"
    db.delete(company)
    db.commit()

    if company_dir.exists():
        shutil.rmtree(company_dir, ignore_errors=True)

    ws_hub.broadcast_sync("companies", "deleted", entity_id=company_id)
    return {"status": "deleted", "id": company_id}


@router.post(
    "/{company_id}/images",
    response_model=CompanyOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(get_current_user)],
)
async def upload_company_logos(
    company_id: int,
    files: list[UploadFile] = File(...),
    angle_label: Optional[str] = Form(default=None),
    db: Session = Depends(get_db),
) -> CompanyOut:
    """Upload up to 5 reference logo images (different angles/lighting) for a company."""
    company = (
        db.query(Company)
        .options(selectinload(Company.images))
        .filter(Company.id == company_id)
        .first()
    )
    if not company:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Company not found")

    if not files:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="At least one image file is required",
        )

    current_count = len(company.images)
    if current_count + len(files) > settings.MAX_LOGOS_PER_COMPANY:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Maximum {settings.MAX_LOGOS_PER_COMPANY} logo images allowed per company "
                f"(currently {current_count}, attempted to add {len(files)})"
            ),
        )

    used_slots = {img.slot_index for img in company.images}
    available_slots = [
        idx for idx in range(settings.MAX_LOGOS_PER_COMPANY) if idx not in used_slots
    ]

    company_dir = LOGOS_DIR / f"company_{company_id}"
    company_dir.mkdir(parents=True, exist_ok=True)

    default_angles = ["front", "left_angle", "right_angle", "night_glare", "closeup"]

    for upload in files:
        raw_bytes = await upload.read()
        ext = _validate_image_bytes(raw_bytes)
        slot_index = available_slots.pop(0) if available_slots else len(company.images)
        unique_name = f"slot_{slot_index}_{uuid.uuid4().hex[:10]}{ext}"
        dest_path = company_dir / unique_name
        dest_path.write_bytes(raw_bytes)

        rel_path = dest_path.relative_to(LOGOS_DIR).as_posix()
        embedding = logo_matcher.compute_embedding_from_file(dest_path)
        record = CompanyLogoImage(
            company_id=company_id,
            slot_index=slot_index,
            angle_label=angle_label or default_angles[slot_index % len(default_angles)],
            filename=upload.filename or unique_name,
            image_path=rel_path,
            embedding_json=json.dumps(embedding),
        )
        db.add(record)

    db.commit()
    db.refresh(company)
    ws_hub.broadcast_sync("companies", "images_updated", entity_id=company_id)
    return _serialize_company(company)


@router.get("/{company_id}/images/{image_id}/file")
def get_company_logo_file(
    company_id: int,
    image_id: int,
    _user=Depends(get_current_user_media),
    db: Session = Depends(get_db),
) -> FileResponse:
    """Serve a stored company logo image to authenticated clients."""
    image = (
        db.query(CompanyLogoImage)
        .filter(
            CompanyLogoImage.id == image_id,
            CompanyLogoImage.company_id == company_id,
        )
        .first()
    )
    if not image:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Logo image not found")

    file_path = (LOGOS_DIR / image.image_path).resolve()
    if not str(file_path).startswith(str(LOGOS_DIR.resolve())) or not file_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Image file missing")

    return FileResponse(path=Path(file_path))


@router.delete(
    "/{company_id}/images/{image_id}",
    dependencies=[Depends(get_current_user)],
)
def delete_company_logo_image(
    company_id: int,
    image_id: int,
    db: Session = Depends(get_db),
) -> dict:
    """Delete a specific company logo reference image."""
    image = (
        db.query(CompanyLogoImage)
        .filter(
            CompanyLogoImage.id == image_id,
            CompanyLogoImage.company_id == company_id,
        )
        .first()
    )
    if not image:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Logo image not found")

    file_path = (LOGOS_DIR / image.image_path).resolve()
    db.delete(image)
    db.commit()

    if str(file_path).startswith(str(LOGOS_DIR.resolve())) and file_path.exists():
        file_path.unlink(missing_ok=True)

    ws_hub.broadcast_sync("companies", "images_updated", entity_id=company_id)
    return {"status": "deleted", "company_id": company_id, "image_id": image_id}
