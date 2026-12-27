"""System settings persistence endpoints."""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import SystemSetting, User
from app.schemas import SystemSettingsOut, SystemSettingsUpdate
from app.security import get_current_user
from app.services.maintenance_scheduler import maintenance_scheduler
from app.services.service_control import set_service_enabled
from app.services.ws_hub import ws_hub


router = APIRouter(
    prefix="/api/settings",
    tags=["Settings"],
    dependencies=[Depends(get_current_user)],
)

DEFAULT_SETTINGS = SystemSettingsOut().model_dump()


def _load_settings(db: Session) -> SystemSettingsOut:
    rows = db.query(SystemSetting).all()
    data = dict(DEFAULT_SETTINGS)
    for row in rows:
        if row.key in data:
            try:
                data[row.key] = json.loads(row.value)
            except json.JSONDecodeError:
                data[row.key] = row.value
    return SystemSettingsOut(**data)


@router.get("", response_model=SystemSettingsOut)
def get_settings(db: Session = Depends(get_db)) -> SystemSettingsOut:
    """Retrieve persisted edge system settings."""
    return _load_settings(db)


@router.put("", response_model=SystemSettingsOut)
def update_settings(
    payload: SystemSettingsUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SystemSettingsOut:
    """Update persisted edge system settings."""
    updates = payload.model_dump(exclude_unset=True)
    svc_enabled = updates.pop("service_enabled", None)
    svc_reason = updates.pop("service_disabled_reason", None)
    for key, value in updates.items():
        serialized = json.dumps(value)
        row = db.query(SystemSetting).filter(SystemSetting.key == key).first()
        if row:
            row.value = serialized
        else:
            db.add(SystemSetting(key=key, value=serialized))
    db.commit()
    if svc_enabled is not None:
        set_service_enabled(
            bool(svc_enabled),
            reason=str(svc_reason or ""),
            actor_user_id=current_user.id,
            actor_username=current_user.username,
        )
    if "auto_restart_hours" in updates:
        maintenance_scheduler.notify_schedule_updated()
    latest = _load_settings(db)
    ws_hub.broadcast_threadsafe("settings_updated", latest.model_dump())
    ws_hub.broadcast_sync("settings", "updated")
    return latest
