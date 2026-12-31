"""Unified Fast-Scan Dual-Verification AI, 3-Angle Snapshot, Per-Plate Cooldown, Barrier & WS Pipeline."""

from __future__ import annotations

import hashlib
import json
import threading
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

import cv2
import numpy as np
from sqlalchemy.orm import Session, selectinload

from app.config import SNAPSHOTS_DIR
from app.database import SessionLocal
from app.models import Camera, Company, ResidentProfile, ScanLog, SystemSetting, Vehicle
from app.services.alert_dispatcher import alert_dispatcher
from app.services.barrier_controller import barrier_controller
from app.services.brand_recognizer import brand_recognizer
from app.services.logo_matcher import logo_matcher, parse_embedding_json
from app.services.motion_detector import crop_normalized_roi
from app.services.plate_recognizer import plate_recognizer
from app.services.service_control import is_service_enabled
from app.services.trace_logger import trace_logger
from app.services.vehicle_classifier import classify_vehicle_type
from app.services.ws_hub import iso_utc_now, ist_now, to_iso_utc, ws_hub


def classify_verification_tier(confidence: float) -> tuple[str, bool]:
    """Classify OCR accuracy into Green (>80%), Yellow (50-80%), or Red (<50%)."""
    if confidence > 0.80:
        return "GREEN_AUTO", True
    if confidence >= 0.50:
        return "YELLOW_GUARD", True
    return "RED_DENIED", False


class ScanProcessor:
    """Runs fast plate + 5-angle logo verification, 3-angle capture, per-plate cooldown, and barrier control."""

    def __init__(self) -> None:
        self._plate_cooldowns: dict[tuple[int, str], float] = {}
        self._frame_cooldowns: dict[tuple[int, str], float] = {}
        self._empty_cooldowns: dict[int, float] = {}
        self._gate_plate_cooldowns: dict[tuple[str, str], tuple[float, int]] = {}
        self._lock = threading.Lock()

    @staticmethod
    def _gate_key(gate_name: Optional[str]) -> str:
        return (gate_name or "").strip().lower()

    @staticmethod
    def _frame_signature(frame_bgr: np.ndarray) -> str:
        tiny = cv2.resize(frame_bgr, (32, 18), interpolation=cv2.INTER_AREA)
        return hashlib.md5(tiny.tobytes()).hexdigest()

    def is_in_cooldown(
        self,
        camera_id: int,
        cooldown_seconds: int,
        gate_name: Optional[str] = None,
        plate_text: Optional[str] = None,
        frame_sig: Optional[str] = None,
    ) -> tuple[bool, float]:
        """Per-plate / per-frame cooldown so back-to-back cars are never blocked while barrier is open."""
        now = time.monotonic()
        with self._lock:
            if plate_text:
                last_p = self._plate_cooldowns.get((camera_id, plate_text))
                if last_p is not None and (now - last_p) < cooldown_seconds:
                    return True, round(cooldown_seconds - (now - last_p), 2)
                g_key = self._gate_key(gate_name)
                if g_key and (g_key, plate_text) in self._gate_plate_cooldowns:
                    g_last, g_cd = self._gate_plate_cooldowns[(g_key, plate_text)]
                    eff_cd = min(cooldown_seconds, g_cd) if g_cd > 0 else cooldown_seconds
                    if (now - g_last) < eff_cd:
                        return True, round(eff_cd - (now - g_last), 2)
            elif frame_sig:
                last_f = self._frame_cooldowns.get((camera_id, frame_sig))
                if last_f is not None and (now - last_f) < cooldown_seconds:
                    return True, round(cooldown_seconds - (now - last_f), 2)
            else:
                last_e = self._empty_cooldowns.get(camera_id)
                empty_cd = min(0.5, float(cooldown_seconds))
                if last_e is not None and (now - last_e) < empty_cd:
                    return True, round(empty_cd - (now - last_e), 2)
        return False, 0.0

    def reset_cooldown(self, camera_id: int, gate_name: Optional[str] = None) -> None:
        with self._lock:
            for k in [k for k in self._plate_cooldowns if k[0] == camera_id]:
                self._plate_cooldowns.pop(k, None)
            for k in [k for k in self._frame_cooldowns if k[0] == camera_id]:
                self._frame_cooldowns.pop(k, None)
            self._empty_cooldowns.pop(camera_id, None)
            g_key = self._gate_key(gate_name)
            if not g_key:
                with SessionLocal() as db:
                    cam = db.query(Camera).filter(Camera.id == camera_id).first()
                    if cam and cam.gate_name:
                        g_key = self._gate_key(cam.gate_name)
            if g_key:
                for k in [k for k in self._gate_plate_cooldowns if k[0] == g_key]:
                    self._gate_plate_cooldowns.pop(k, None)

    def clear_caches(self) -> None:
        """Clear all in-memory scan cooldown & signature caches during scheduled fresh restarts."""
        with self._lock:
            self._plate_cooldowns.clear()
            self._frame_cooldowns.clear()
            self._empty_cooldowns.clear()
            self._gate_plate_cooldowns.clear()

    def _mark_cooldown(
        self,
        camera_id: int,
        gate_name: Optional[str] = None,
        cooldown_seconds: int = 5,
        plate_text: Optional[str] = None,
        frame_sig: Optional[str] = None,
    ) -> None:
        now = time.monotonic()
        g_key = self._gate_key(gate_name)
        with self._lock:
            if plate_text:
                self._plate_cooldowns[(camera_id, plate_text)] = now
                if g_key:
                    self._gate_plate_cooldowns[(g_key, plate_text)] = (now, cooldown_seconds)
            else:
                self._empty_cooldowns[camera_id] = now
            if frame_sig:
                self._frame_cooldowns[(camera_id, frame_sig)] = now

    @staticmethod
    def _save_snapshot(frame_bgr: np.ndarray, camera_id: int, tag: str) -> str:
        SNAPSHOTS_DIR.mkdir(parents=True, exist_ok=True)
        stamp = ist_now().strftime("%Y%m%d_%H%M%S")
        filename = f"cam{camera_id}_{stamp}_{tag}_{uuid.uuid4().hex[:6]}.jpg"
        dest = SNAPSHOTS_DIR / filename
        cv2.imwrite(str(dest), frame_bgr, [int(cv2.IMWRITE_JPEG_QUALITY), 92])
        return filename

    @staticmethod
    def _map_roi_bbox_to_frame(
        frame_bgr: np.ndarray,
        plate_roi: dict[str, Any],
        bbox: Optional[list[int]],
        apply_rois: bool = True,
    ) -> Optional[list[int]]:
        """Map plate_crop_region-relative bbox back to full-frame pixel coordinates."""
        if not bbox or len(bbox) != 4:
            return None
        fh, fw = frame_bgr.shape[:2]
        if apply_rois:
            rx1 = max(0, min(fw - 1, int(float(plate_roi.get("x", 0.0)) * fw)))
            ry1 = max(0, min(fh - 1, int(float(plate_roi.get("y", 0.0)) * fh)))
        else:
            rx1, ry1 = 0, 0
        x1 = max(0, min(fw - 1, rx1 + int(bbox[0])))
        y1 = max(0, min(fh - 1, ry1 + int(bbox[1])))
        x2 = max(x1 + 1, min(fw, rx1 + int(bbox[2])))
        y2 = max(y1 + 1, min(fh, ry1 + int(bbox[3])))
        return [x1, y1, x2, y2]

    @staticmethod
    def _render_marked_frame(
        frame_bgr: np.ndarray,
        full_bbox: Optional[list[int]],
        *,
        plate_text: Optional[str],
        confidence: float,
        scan_status: str,
        is_verified: bool,
        fallback_roi: Optional[dict[str, Any]] = None,
    ) -> np.ndarray:
        """Render Image 2: full scene with highlight plate border, plate label above, and status below."""
        out = frame_bgr.copy()
        fh, fw = out.shape[:2]
        if full_bbox and len(full_bbox) == 4:
            x1, y1, x2, y2 = full_bbox
        elif fallback_roi:
            rx1 = max(0, min(fw - 1, int(float(fallback_roi.get("x", 0.25)) * fw)))
            ry1 = max(0, min(fh - 1, int(float(fallback_roi.get("y", 0.40)) * fh)))
            rw = max(40, int(float(fallback_roi.get("w", 0.50)) * fw))
            rh = max(24, int(float(fallback_roi.get("h", 0.25)) * fh))
            x1, y1 = rx1, ry1
            x2, y2 = min(fw - 1, rx1 + rw), min(fh - 1, ry1 + rh)
        else:
            x1, y1, x2, y2 = int(fw * 0.30), int(fh * 0.45), int(fw * 0.70), int(fh * 0.65)

        if is_verified and scan_status in ("AUTHORIZED_PLATE", "AUTHORIZED_LOGO"):
            color = (34, 197, 94) if confidence > 0.80 else (0, 200, 255)
            status_label = "VERIFIED"
        elif scan_status == "PENDING_GUARD_CONFIRM":
            color = (0, 200, 255)
            status_label = "PENDING_CONFIRM"
        else:
            color = (48, 48, 239)
            status_label = "NOT_VERIFIED"

        thickness = max(2, min(5, int(round(fw / 380.0))))
        cv2.rectangle(out, (x1, y1), (x2, y2), color, thickness)

        font = cv2.FONT_HERSHEY_SIMPLEX
        fscale = max(0.55, min(1.0, fw / 1280.0 * 0.85))
        fthick = max(1, min(3, int(round(fscale * 2.2))))
        conf_pct = round(float(confidence or 0.0) * 100.0)
        top_text = f"{plate_text or 'UNREADABLE'} ({conf_pct}%)"

        def _draw_tag(txt: str, tx: int, ty: int, above: bool) -> None:
            (tw, th), baseline = cv2.getTextSize(txt, font, fscale, fthick)
            pad = 4
            if above:
                by2 = max(th + baseline + pad * 2, ty - 2)
                by1 = max(0, by2 - th - baseline - pad * 2)
            else:
                by1 = min(fh - th - baseline - pad * 2, ty + 2)
                by2 = min(fh - 1, by1 + th + baseline + pad * 2)
            bx1 = max(0, min(fw - tw - pad * 2 - 1, tx))
            bx2 = min(fw - 1, bx1 + tw + pad * 2)
            cv2.rectangle(out, (bx1, by1), (bx2, by2), (12, 16, 24), -1)
            cv2.rectangle(out, (bx1, by1), (bx2, by2), color, 1)
            cv2.putText(out, txt, (bx1 + pad, by2 - baseline - pad), font, fscale, color, fthick, cv2.LINE_AA)

        _draw_tag(top_text, x1, y1, above=True)
        _draw_tag(status_label, x1, y2, above=False)
        return out

    @staticmethod
    def _extract_pure_plate_crop(
        plate_region_bgr: np.ndarray,
        bbox: Optional[list[int]],
    ) -> np.ndarray:
        """Return Image 3: pure cropped number plate without text overlays."""
        if plate_region_bgr is None or plate_region_bgr.size == 0:
            return np.full((64, 220, 3), 240, dtype=np.uint8)
        crop = plate_region_bgr
        if bbox and len(bbox) == 4:
            h, w = plate_region_bgr.shape[:2]
            x1, y1, x2, y2 = [int(v) for v in bbox]
            x1 = max(0, min(w - 1, x1 - 4))
            y1 = max(0, min(h - 1, y1 - 3))
            x2 = max(x1 + 1, min(w, x2 + 4))
            y2 = max(y1 + 1, min(h, y2 + 3))
            sub = plate_region_bgr[y1:y2, x1:x2]
            if sub.size > 0:
                crop = sub
        # Normalize very small plate crops slightly so UI thumbnails stay sharp
        ch, cw = crop.shape[:2]
        if cw < 180 or ch < 48:
            scale = min(3.0, max(180.0 / max(1, cw), 48.0 / max(1, ch)))
            crop = cv2.resize(crop, (int(cw * scale), int(ch * scale)), interpolation=cv2.INTER_CUBIC)
        return crop

    @staticmethod
    def _save_plate_crop(
        plate_region_bgr: np.ndarray,
        bbox: Optional[list[int]],
        camera_id: int,
        tier: str,
    ) -> Optional[str]:
        crop = ScanProcessor._extract_pure_plate_crop(plate_region_bgr, bbox)
        return ScanProcessor._save_snapshot(crop, camera_id, "plate")

    @staticmethod
    def _load_company_templates(db: Session) -> list[dict[str, Any]]:
        companies = (
            db.query(Company)
            .options(selectinload(Company.images))
            .filter(Company.is_active.is_(True))
            .all()
        )
        templates: list[dict[str, Any]] = []
        for comp in companies:
            imgs = []
            for img in comp.images:
                emb = parse_embedding_json(img.embedding_json)
                if emb is not None:
                    imgs.append({"id": img.id, "embedding": emb})
            if imgs:
                templates.append(
                    {
                        "id": comp.id,
                        "name": comp.name,
                        "is_active": comp.is_active,
                        "images": imgs,
                    }
                )
        return templates

    @staticmethod
    def _load_gate_thresholds(db: Session) -> tuple[float, float]:
        """Load dynamic auto-open (>=50% default) and guard-confirm (>=0% default) thresholds."""
        auto_open = 0.50
        guard_min = 0.0
        rows = (
            db.query(SystemSetting)
            .filter(
                SystemSetting.key.in_(
                    [
                        "auto_open_threshold",
                        "guard_confirm_threshold",
                        "low_accuracy_action",
                        "barrier_hold_seconds",
                    ]
                )
            )
            .all()
        )
        for row in rows:
            try:
                val = json.loads(row.value)
            except Exception:
                continue
            if row.key == "auto_open_threshold":
                auto_open = max(0.0, min(1.0, float(val)))
            elif row.key == "guard_confirm_threshold":
                guard_min = max(0.0, min(0.95, float(val)))
        if guard_min > auto_open:
            guard_min = max(0.0, auto_open - 0.05)
        return auto_open, guard_min

    @staticmethod
    def _load_gate_behavior(db: Session) -> tuple[str, float]:
        """Load configurable low-accuracy gate action & barrier hold-open seconds."""
        low_action = "WAIT_GUARD_REMOTE"
        hold_secs = 6.0
        rows = (
            db.query(SystemSetting)
            .filter(SystemSetting.key.in_(["low_accuracy_action", "barrier_hold_seconds"]))
            .all()
        )
        for row in rows:
            try:
                val = json.loads(row.value)
            except Exception:
                continue
            if row.key == "low_accuracy_action" and str(val).upper() in ("WAIT_GUARD_REMOTE", "AUTO_OPEN"):
                low_action = str(val).upper()
            elif row.key == "barrier_hold_seconds":
                hold_secs = max(1.0, min(120.0, float(val)))
        return low_action, hold_secs

    @staticmethod
    def _load_vehicle_only_mode(db: Session) -> bool:
        row = (
            db.query(SystemSetting)
            .filter(SystemSetting.key == "vehicle_only_mode")
            .first()
        )
        if row is None:
            return True
        try:
            return bool(json.loads(row.value))
        except Exception:
            return True

    @staticmethod
    def is_reverse_logging_enabled(db: Session) -> bool:
        row = (
            db.query(SystemSetting)
            .filter(SystemSetting.key == "reverse_logging_enabled")
            .first()
        )
        if row is None:
            return True
        try:
            return bool(json.loads(row.value))
        except Exception:
            return True

    def process_frame(
        self,
        frame_bgr: np.ndarray,
        camera: Camera,
        *,
        apply_rois: bool = True,
        bypass_cooldown: bool = False,
        source_label: str = "LIVE_CAMERA",
        extra_frames: Optional[list[np.ndarray]] = None,
    ) -> dict[str, Any]:
        """Run fast dual-verification, 3-angle capture, 3-tier accuracy decision, DB log, and WS push."""
        t_start = time.perf_counter()
        trace_id = f"SCAN-{uuid.uuid4().hex[:8].upper()}"
        cam_type = getattr(camera, "camera_type", None) or "ENTRY"

        if not is_service_enabled():
            barrier_state = barrier_controller.get_state(camera.id)
            return {
                "cooldown_blocked": False,
                "service_paused": True,
                "camera_id": camera.id,
                "camera_name": camera.name,
                "camera_type": cam_type,
                "scan_status": "SERVICE_PAUSED",
                "match_type": "NONE",
                "detected_text": None,
                "matched_company": None,
                "confidence": 0.0,
                "barrier_action": barrier_state["status"],
                "barrier_status": barrier_state["status"],
                "scan_log_id": None,
                "snapshot_url": None,
            }

        frame_sig = self._frame_signature(frame_bgr)
        if not bypass_cooldown:
            in_cd, remaining = self.is_in_cooldown(
                camera.id,
                camera.cooldown_seconds,
                gate_name=camera.gate_name,
                frame_sig=frame_sig,
            )
            if in_cd:
                barrier_state = barrier_controller.get_state(camera.id)
                return {
                    "cooldown_blocked": True,
                    "cooldown_remaining_seconds": remaining,
                    "camera_id": camera.id,
                    "camera_name": camera.name,
                    "camera_type": cam_type,
                    "scan_status": "COOLDOWN",
                    "match_type": "NONE",
                    "detected_text": None,
                    "matched_company": None,
                    "confidence": 0.0,
                    "barrier_action": barrier_state["status"],
                    "barrier_status": barrier_state["status"],
                    "scan_log_id": None,
                    "snapshot_url": None,
                }

        ws_hub.broadcast_threadsafe(
            "scan_status",
            {
                "camera_id": camera.id,
                "camera_name": camera.name,
                "scan_status": "SCANNING",
            },
        )

        plate_roi = json.loads(camera.plate_roi_json)
        windshield_roi = json.loads(camera.windshield_roi_json)
        barrier_cfg = json.loads(camera.barrier_config_json or "{}")

        windshield_enabled = bool(getattr(camera, "windshield_enabled", False))
        plate_crop_region = crop_normalized_roi(frame_bgr, plate_roi) if apply_rois else frame_bgr
        windshield_crop = (
            crop_normalized_roi(frame_bgr, windshield_roi)
            if (apply_rois and windshield_enabled)
            else frame_bgr
        )

        with SessionLocal() as db:
            vehicle_only_mode = self._load_vehicle_only_mode(db)
            company_templates = self._load_company_templates(db) if windshield_enabled else []

            # Skip only completely flat/blank ROI frames (e.g. lens covered or solid black/white frame)
            # Never reject via brittle Canny pre-checks before PaddleOCR gets a chance to read night/angled plates!
            if (
                source_label in ("ROI_MOTION_TRIGGER", "HEARTBEAT_SCAN")
                and plate_crop_region is not None
                and plate_crop_region.size > 0
                and float(np.std(plate_crop_region)) < 5.0
            ):
                self._mark_cooldown(
                    camera.id,
                    gate_name=camera.gate_name,
                    cooldown_seconds=min(1, max(1, camera.cooldown_seconds)),
                )
                barrier_state = barrier_controller.get_state(camera.id)
                skip_reason = f"flat_or_blank_roi(std={round(float(np.std(plate_crop_region)), 1)})"
                return {
                    "cooldown_blocked": False,
                    "skipped_non_vehicle": True,
                    "skip_reason": skip_reason,
                    "camera_id": camera.id,
                    "camera_name": camera.name,
                    "camera_type": cam_type,
                    "scan_status": "IGNORED_NON_VEHICLE",
                    "match_type": "NONE",
                    "detected_text": None,
                    "matched_company": None,
                    "confidence": 0.0,
                    "barrier_action": barrier_state["status"],
                    "barrier_status": barrier_state["status"],
                    "scan_log_id": None,
                    "snapshot_url": None,
                }

            active_vehicles = (
                db.query(Vehicle)
                .options(selectinload(Vehicle.resident))
                .filter(Vehicle.is_active.is_(True), Vehicle.is_member.is_(True))
                .all()
            )
            plate_map = {v.plate_number: v for v in active_vehicles}
            authorized_plates = set(plate_map.keys())

            # 1. Plate Detection + Lightweight Mobile PaddleOCR
            t_ocr0 = time.perf_counter()
            plate_res = plate_recognizer.recognize_plate(
                plate_crop_region, authorized_plates=authorized_plates
            )
            ocr_ms = round((time.perf_counter() - t_ocr0) * 1000.0, 2)

            # Per-plate deduplication check (allows back-to-back different cars even while barrier is open)
            if not bypass_cooldown and plate_res.detected and plate_res.plate_text:
                in_p_cd, p_rem = self.is_in_cooldown(
                    camera.id,
                    camera.cooldown_seconds,
                    gate_name=camera.gate_name,
                    plate_text=plate_res.plate_text,
                )
                if in_p_cd:
                    barrier_state = barrier_controller.get_state(camera.id)
                    return {
                        "cooldown_blocked": True,
                        "cooldown_remaining_seconds": p_rem,
                        "camera_id": camera.id,
                        "camera_name": camera.name,
                        "camera_type": cam_type,
                        "scan_status": "COOLDOWN",
                        "match_type": "NONE",
                        "detected_text": plate_res.plate_text,
                        "matched_company": None,
                        "confidence": round(float(plate_res.confidence), 4),
                        "barrier_action": barrier_state["status"],
                        "barrier_status": barrier_state["status"],
                        "scan_log_id": None,
                        "snapshot_url": None,
                    }

            auto_open_thr, guard_confirm_thr = self._load_gate_thresholds(db)
            low_accuracy_action, global_hold_seconds = self._load_gate_behavior(db)

            # 2. 5-Angle Company Logo Matcher (optional; disabled by default unless windshield_enabled=True)
            t_logo0 = time.perf_counter()
            if (
                not windshield_enabled
                or (plate_res.detected and plate_res.plate_text in plate_map and plate_res.confidence >= auto_open_thr)
                or not company_templates
            ):
                from app.services.logo_matcher import LogoMatchResult

                logo_res = LogoMatchResult(
                    matched=False,
                    company_id=None,
                    company_name=None,
                    image_id=None,
                    confidence=0.0,
                    scores=[],
                )
            else:
                logo_res = logo_matcher.match_windshield(
                    windshield_crop,
                    company_templates,
                    threshold=camera.logo_confidence_threshold,
                )
            logo_ms = round((time.perf_counter() - t_logo0) * 1000.0, 2)

            # Vehicle-only filter on live ROI motion/heartbeat triggers:
            # Skip empty frames, pedestrians, and noisy glare reads (too short or very low conf when unregistered)
            plate_has_digits = bool(plate_res.plate_text and any(c.isdigit() for c in plate_res.plate_text))
            plausible_plate = (
                plate_res.detected
                and (
                    plate_res.plate_text in plate_map
                    or (
                        len(plate_res.plate_text) >= 4
                        and (plate_has_digits or float(plate_res.confidence or 0.0) >= 0.45)
                        and float(plate_res.confidence or 0.0) >= 0.22
                    )
                )
            )
            if (
                source_label in ("ROI_MOTION_TRIGGER", "HEARTBEAT_SCAN")
                and vehicle_only_mode
                and not plausible_plate
                and not logo_res.matched
            ):
                # Short 0.5s throttle only (never block frame_sig for 3s) so entering cars are retried smoothly
                self._mark_cooldown(
                    camera.id,
                    gate_name=camera.gate_name,
                    cooldown_seconds=1,
                )
                barrier_state = barrier_controller.get_state(camera.id)
                skip_reason = (
                    f"ocr_empty(roi={plate_crop_region.shape[1]}x{plate_crop_region.shape[0]})"
                    if not plate_res.detected
                    else f"rejected_unplausible(raw='{plate_res.raw_text}' norm='{plate_res.plate_text}' conf={round(float(plate_res.confidence or 0.0), 2)} roi={plate_crop_region.shape[1]}x{plate_crop_region.shape[0]})"
                )
                return {
                    "cooldown_blocked": False,
                    "skipped_non_vehicle": True,
                    "skip_reason": skip_reason,
                    "camera_id": camera.id,
                    "camera_name": camera.name,
                    "camera_type": cam_type,
                    "scan_status": "IGNORED_NON_VEHICLE",
                    "match_type": "NONE",
                    "detected_text": None,
                    "matched_company": None,
                    "confidence": 0.0,
                    "barrier_action": barrier_state["status"],
                    "barrier_status": barrier_state["status"],
                    "scan_log_id": None,
                    "snapshot_url": None,
                }

            # 3. Dynamic Accuracy & Barrier Decision
            # Default: >= 50% (auto_open_thr) opens gate automatically; < 50% (>= guard_confirm_thr) holds CLOSED for Guard Confirmation
            matched_vehicle: Optional[Vehicle] = (
                plate_map.get(plate_res.plate_text) if plate_res.detected else None
            )
            matched_resident: Optional[ResidentProfile] = (
                matched_vehicle.resident if matched_vehicle else None
            )
            is_member_matched = bool(matched_vehicle is not None)
            resident_id = matched_resident.id if matched_resident else (matched_vehicle.resident_id if matched_vehicle else None)
            member_name = (
                matched_resident.name
                if matched_resident
                else (matched_vehicle.owner_name if matched_vehicle else None)
            )
            flat_number = (
                matched_resident.flat_number
                if matched_resident
                else (matched_vehicle.flat_number if matched_vehicle else None)
            )

            plate_conf = plate_res.confidence if plate_res.detected else 0.0
            plate_tier, plate_verified = classify_verification_tier(plate_conf)
            barrier_res: dict[str, Any] | None = None
            has_barrier = str(camera.barrier_driver or "MOCK").strip().upper() != "NONE"
            eff_hold = float(barrier_cfg.get("hold_seconds") or global_hold_seconds)
            t_bar0 = time.perf_counter()

            member_auto_open = is_member_matched and (
                plate_conf >= auto_open_thr or low_accuracy_action == "AUTO_OPEN"
            )
            if member_auto_open:
                # >= auto_open_threshold OR admin low_accuracy_action == AUTO_OPEN -> Auto-open boom barrier if configured
                scan_status = "AUTHORIZED_PLATE"
                match_type = "PLATE"
                matched_company = matched_vehicle.company_name
                confidence = plate_conf
                verification_tier = plate_tier
                is_verified = True
                guard_action = "AUTO_OPEN" if has_barrier else "MONITOR_ONLY"
                barrier_res = barrier_controller.open_barrier(
                    camera_id=camera.id,
                    driver=camera.barrier_driver,
                    config=barrier_cfg,
                    camera_name=camera.name,
                    reason=f"PLATE:{plate_res.plate_text}",
                    hold_seconds=eff_hold,
                    trace_id=trace_id,
                )
                barrier_action = barrier_res["status"]
            elif logo_res.matched and (
                logo_res.confidence >= auto_open_thr or low_accuracy_action == "AUTO_OPEN"
            ):
                scan_status = "AUTHORIZED_LOGO"
                match_type = "LOGO"
                matched_company = logo_res.company_name
                confidence = logo_res.confidence
                verification_tier = "GREEN_AUTO" if confidence > 0.80 else "YELLOW_GUARD"
                is_verified = True
                guard_action = "AUTO_OPEN" if has_barrier else "MONITOR_ONLY"
                barrier_res = barrier_controller.open_barrier(
                    camera_id=camera.id,
                    driver=camera.barrier_driver,
                    config=barrier_cfg,
                    camera_name=camera.name,
                    reason=f"LOGO:{logo_res.company_name}",
                    hold_seconds=eff_hold,
                    trace_id=trace_id,
                )
                barrier_action = barrier_res["status"]
            elif plate_res.detected and guard_confirm_thr <= plate_conf < auto_open_thr:
                # Below auto_open_threshold (default <50%) -> Hold CLOSED for Guard Confirmation (or Monitor Only)
                scan_status = "PENDING_GUARD_CONFIRM"
                match_type = "PLATE" if is_member_matched else "NONE"
                matched_company = matched_vehicle.company_name if matched_vehicle else None
                confidence = plate_conf
                verification_tier = plate_tier
                is_verified = plate_verified
                guard_action = "PENDING_CONFIRM"
                if has_barrier:
                    current_b = barrier_controller.get_state(camera.id)
                    if current_b["status"] != "CLOSED" and source_label != "ROI_MOTION_TRIGGER":
                        barrier_controller.close_barrier(
                            camera_id=camera.id,
                            driver=camera.barrier_driver,
                            config=barrier_cfg,
                            camera_name=camera.name,
                            reason="GUARD_CONFIRM_HOLD_CLOSED",
                            trace_id=trace_id,
                        )
                    barrier_action = "CLOSED"
                else:
                    barrier_action = "NO_BARRIER"
            else:
                scan_status = "DENIED"
                match_type = "NONE"
                matched_company = None
                confidence = max(plate_conf, logo_res.confidence)
                verification_tier = plate_tier
                is_verified = plate_verified
                guard_action = "UNREGISTERED" if (plate_res.detected and is_verified) else "DENIED"
                if has_barrier:
                    current_b = barrier_controller.get_state(camera.id)
                    if current_b["status"] != "CLOSED" and source_label != "ROI_MOTION_TRIGGER":
                        barrier_res = barrier_controller.close_barrier(
                            camera_id=camera.id,
                            driver=camera.barrier_driver,
                            config=barrier_cfg,
                            camera_name=camera.name,
                            reason="DENIED_ENSURE_CLOSED",
                            trace_id=trace_id,
                        )
                        barrier_action = "CLOSED"
                    else:
                        barrier_action = "CLOSED" if source_label != "ROI_MOTION_TRIGGER" else current_b["status"]
                else:
                    barrier_action = "NO_BARRIER"

            bar_ms = round((time.perf_counter() - t_bar0) * 1000.0, 2)
            driver_results = (barrier_res or {}).get("driver_results", [])
            current_bar_state = barrier_controller.get_state(camera.id)
            barrier_error: Optional[str] = (barrier_res or {}).get("error") or (
                current_bar_state.get("last_error") if barrier_action == "ERROR" else None
            )
            if barrier_action == "ERROR":
                status_reason = (
                    f"Barrier Relay Error: {barrier_error or 'Relay/COM port unreachable or misconfigured'}"
                )
            elif scan_status == "AUTHORIZED_PLATE":
                status_reason = (
                    f"Verified Member ({member_name or 'Resident'}, Flat {flat_number or '-'}) — Auto Opened"
                    if has_barrier
                    else "Verified Member — Monitor Only"
                )
            elif scan_status == "AUTHORIZED_LOGO":
                status_reason = f"Verified Company Logo ({matched_company}) — Auto Opened"
            elif scan_status == "PENDING_GUARD_CONFIRM":
                status_reason = (
                    f"Confidence {round(confidence * 100)}% below auto-open threshold — Waiting for guard/remote confirm"
                )
            elif plate_res.detected and not is_member_matched:
                status_reason = (
                    f"Plate {plate_res.plate_text} detected ({round(confidence * 100)}%) — Non-Member (not in Vehicles list)"
                )
            else:
                status_reason = "No readable number plate detected in frame"

            self._mark_cooldown(
                camera.id,
                gate_name=camera.gate_name,
                cooldown_seconds=camera.cooldown_seconds,
                plate_text=plate_res.plate_text or None,
                frame_sig=frame_sig,
            )

            # Save 3 evidence image types + classify vehicle type (2W / 3W / 4W / Heavy)
            full_bbox = self._map_roi_bbox_to_frame(
                frame_bgr, plate_roi, plate_res.bbox, apply_rois=apply_rois
            )
            detected_vehicle_type = classify_vehicle_type(
                frame_bgr,
                full_bbox,
                registered_type=(matched_vehicle.vehicle_type if matched_vehicle else None),
            )
            brand_res = brand_recognizer.detect_brand(
                frame_bgr,
                full_bbox,
                ocr_candidates=plate_res.candidates,
                registered_brand=(
                    getattr(matched_vehicle, "vehicle_brand", None)
                    or getattr(matched_vehicle, "company_name", None)
                    if matched_vehicle
                    else None
                ),
                registered_model=(getattr(matched_vehicle, "vehicle_model", None) if matched_vehicle else None),
                logo_company_name=logo_res.company_name,
                plate_text=plate_res.plate_text or None,
                allow_badge_ocr=True,
            )
            if (
                matched_vehicle is not None
                and not getattr(matched_vehicle, "vehicle_brand", None)
                and brand_res.brand != "Unknown"
                and brand_res.confidence >= 0.70
            ):
                matched_vehicle.vehicle_brand = brand_res.brand
                if brand_res.model and not getattr(matched_vehicle, "vehicle_model", None):
                    matched_vehicle.vehicle_model = brand_res.model
            marked_frame = self._render_marked_frame(
                frame_bgr,
                full_bbox,
                plate_text=plate_res.plate_text or None,
                confidence=confidence,
                scan_status=scan_status,
                is_verified=is_verified,
                fallback_roi=plate_roi if apply_rois else None,
            )
            pure_plate_img = self._extract_pure_plate_crop(plate_crop_region, plate_res.bbox)

            snapshot_file_1 = self._save_snapshot(frame_bgr, camera.id, "main")
            snapshot_file_2 = self._save_snapshot(marked_frame, camera.id, "marked")
            snapshot_file_3 = self._save_snapshot(pure_plate_img, camera.id, "plate")
            plate_crop_file = snapshot_file_3

            total_ms = round((time.perf_counter() - t_start) * 1000.0, 2)
            details = {
                "trace_id": trace_id,
                "source": source_label,
                "camera_type": cam_type,
                "vehicle_type": detected_vehicle_type,
                "vehicle_brand": brand_res.brand,
                "vehicle_model": brand_res.model,
                "brand_source": brand_res.source,
                "brand_confidence": brand_res.confidence,
                "apply_rois": apply_rois,
                "plate_bbox": plate_res.bbox,
                "plate_raw_text": plate_res.raw_text,
                "plate_candidates": plate_res.candidates,
                "logo_scores": logo_res.scores,
                "barrier_driver_results": driver_results,
                "verification_tier": verification_tier,
                "is_verified": is_verified,
                "is_member_matched": is_member_matched,
                "guard_action": guard_action,
                "barrier_error": barrier_error,
                "status_reason": status_reason,
                "thresholds": {
                    "auto_open_threshold": auto_open_thr,
                    "guard_confirm_threshold": guard_confirm_thr,
                },
                "timings_ms": {
                    "ocr_ms": ocr_ms,
                    "logo_ms": logo_ms,
                    "barrier_ms": bar_ms,
                    "total_ms": total_ms,
                },
            }

            scan_log = ScanLog(
                camera_id=camera.id,
                camera_name=camera.name,
                camera_type=cam_type,
                scan_status=scan_status,
                match_type=match_type,
                detected_text=plate_res.plate_text or None,
                vehicle_type=detected_vehicle_type,
                vehicle_brand=brand_res.brand,
                vehicle_model=brand_res.model,
                matched_company=matched_company,
                resident_id=resident_id,
                member_name=member_name,
                flat_number=flat_number,
                confidence=round(float(confidence), 4),
                verification_tier=verification_tier,
                is_verified=is_verified,
                is_member_matched=is_member_matched,
                guard_action=guard_action,
                response_time_ms=total_ms,
                barrier_action=barrier_action,
                snapshot_path=snapshot_file_1,
                snapshot_path_2=snapshot_file_2,
                snapshot_path_3=snapshot_file_3,
                plate_crop_path=plate_crop_file,
                details_json=json.dumps(details),
            )
            db.add(scan_log)
            db.commit()
            db.refresh(scan_log)

            snapshot_url = f"/api/scans/{scan_log.id}/snapshot"
            event_payload = {
                "cooldown_blocked": False,
                "trace_id": trace_id,
                "scan_log_id": scan_log.id,
                "camera_id": camera.id,
                "camera_name": camera.name,
                "camera_type": cam_type,
                "gate_name": camera.gate_name,
                "scan_status": scan_status,
                "match_type": match_type,
                "detected_text": plate_res.plate_text or None,
                "vehicle_type": detected_vehicle_type,
                "vehicle_brand": brand_res.brand,
                "vehicle_model": brand_res.model,
                "matched_company": matched_company,
                "resident_id": resident_id,
                "member_name": member_name,
                "flat_number": flat_number,
                "confidence": round(float(confidence), 4),
                "verification_tier": verification_tier,
                "is_verified": is_verified,
                "is_member_matched": is_member_matched,
                "guard_action": guard_action,
                "barrier_error": barrier_error,
                "status_reason": status_reason,
                "thresholds": {
                    "auto_open_threshold": auto_open_thr,
                    "guard_confirm_threshold": guard_confirm_thr,
                },
                "response_time_ms": total_ms,
                "barrier_action": barrier_action,
                "barrier_status": barrier_action,
                "snapshot_url": snapshot_url,
                "snapshot_urls": [
                    f"/api/scans/{scan_log.id}/snapshot/1",
                    f"/api/scans/{scan_log.id}/snapshot/2",
                    f"/api/scans/{scan_log.id}/snapshot/3",
                ],
                "plate_crop_url": f"/api/scans/{scan_log.id}/snapshot/plate" if plate_crop_file else None,
                "details": details,
                "timestamp": to_iso_utc(scan_log.timestamp) or iso_utc_now(),
            }

            alert_dispatcher.enqueue_scan_alert(db, event_payload)

        ws_hub.broadcast_threadsafe("scan_event", event_payload)
        trace_logger.log(
            "SCAN_COMPLETE",
            f"STAGE 6/6 [NOTIFY] scan_log_id={scan_log.id} plate={plate_res.plate_text or '-'} "
            f"tier={verification_tier} status={scan_status} total_pipeline={total_ms}ms",
            trace_id=trace_id,
        )
        return event_payload

    def record_reverse_log(
        self,
        frame_bgr: np.ndarray,
        camera: Camera,
        *,
        trigger_source: str = "IR_REMOTE",
        operator: str = "IR_REMOTE",
        extra_frames: Optional[list[np.ndarray]] = None,
    ) -> dict[str, Any]:
        """Reverse Logging: on IR remote or manual barrier open, snap 3 angles, try OCR, or store as REVERSE_UNVERIFIED."""
        t_start = time.perf_counter()
        trace_id = f"REV-{uuid.uuid4().hex[:8].upper()}"
        cam_type = getattr(camera, "camera_type", None) or "ENTRY"

        plate_roi = json.loads(camera.plate_roi_json)
        plate_crop_region = crop_normalized_roi(frame_bgr, plate_roi)

        with SessionLocal() as db:
            active_vehicles = (
                db.query(Vehicle)
                .options(selectinload(Vehicle.resident))
                .filter(Vehicle.is_active.is_(True), Vehicle.is_member.is_(True))
                .all()
            )
            plate_map = {v.plate_number: v for v in active_vehicles}
            authorized_plates = set(plate_map.keys())
            auto_open_thr, _ = self._load_gate_thresholds(db)

            plate_res = plate_recognizer.recognize_plate(
                plate_crop_region, authorized_plates=authorized_plates
            )
            plate_conf = plate_res.confidence if plate_res.detected else 0.0
            plate_tier, plate_verified = classify_verification_tier(plate_conf)

            matched_vehicle = plate_map.get(plate_res.plate_text) if plate_res.detected else None
            matched_resident = matched_vehicle.resident if matched_vehicle else None
            is_member_matched = bool(matched_vehicle is not None)
            resident_id = matched_resident.id if matched_resident else (matched_vehicle.resident_id if matched_vehicle else None)
            member_name = (
                matched_resident.name
                if matched_resident
                else (matched_vehicle.owner_name if matched_vehicle else None)
            )
            flat_number = (
                matched_resident.flat_number
                if matched_resident
                else (matched_vehicle.flat_number if matched_vehicle else None)
            )

            if is_member_matched and plate_conf >= auto_open_thr:
                scan_status = "AUTHORIZED_PLATE"
                is_verified = True
                verification_tier = plate_tier
            else:
                scan_status = "REVERSE_UNVERIFIED"
                is_verified = False
                verification_tier = plate_tier if plate_res.detected else "RED_DENIED"

            guard_action = f"REVERSE_{trigger_source.upper()}"

            # Save 3 evidence image types + classify vehicle type (2W / 3W / 4W / Heavy)
            full_bbox = self._map_roi_bbox_to_frame(
                frame_bgr, plate_roi, plate_res.bbox, apply_rois=True
            )
            detected_vehicle_type = classify_vehicle_type(
                frame_bgr,
                full_bbox,
                registered_type=(matched_vehicle.vehicle_type if matched_vehicle else None),
            )
            rev_brand = brand_recognizer.detect_brand(
                frame_bgr,
                full_bbox,
                ocr_candidates=plate_res.candidates,
                registered_brand=(
                    getattr(matched_vehicle, "vehicle_brand", None)
                    or getattr(matched_vehicle, "company_name", None)
                    if matched_vehicle
                    else None
                ),
                registered_model=(getattr(matched_vehicle, "vehicle_model", None) if matched_vehicle else None),
                plate_text=plate_res.plate_text or None,
                allow_badge_ocr=True,
            )
            marked_frame = self._render_marked_frame(
                frame_bgr,
                full_bbox,
                plate_text=plate_res.plate_text or None,
                confidence=plate_conf,
                scan_status=scan_status,
                is_verified=is_verified,
                fallback_roi=plate_roi,
            )
            pure_plate_img = self._extract_pure_plate_crop(plate_crop_region, plate_res.bbox)

            snapshot_file_1 = self._save_snapshot(frame_bgr, camera.id, "rev_main")
            snapshot_file_2 = self._save_snapshot(marked_frame, camera.id, "rev_marked")
            snapshot_file_3 = self._save_snapshot(pure_plate_img, camera.id, "rev_plate")
            plate_crop_file = snapshot_file_3

            total_ms = round((time.perf_counter() - t_start) * 1000.0, 2)
            details = {
                "trace_id": trace_id,
                "source": f"REVERSE_LOG:{trigger_source}",
                "operator": operator,
                "camera_type": cam_type,
                "vehicle_type": detected_vehicle_type,
                "vehicle_brand": rev_brand.brand,
                "vehicle_model": rev_brand.model,
                "brand_source": rev_brand.source,
                "plate_bbox": plate_res.bbox,
                "plate_raw_text": plate_res.raw_text,
                "reverse_log": True,
                "timings_ms": {"total_ms": total_ms},
            }

            scan_log = ScanLog(
                camera_id=camera.id,
                camera_name=camera.name,
                camera_type=cam_type,
                scan_status=scan_status,
                match_type="PLATE" if plate_res.detected else "NONE",
                detected_text=plate_res.plate_text or None,
                vehicle_type=detected_vehicle_type,
                vehicle_brand=rev_brand.brand,
                vehicle_model=rev_brand.model,
                matched_company=matched_vehicle.company_name if matched_vehicle else None,
                resident_id=resident_id,
                member_name=member_name,
                flat_number=flat_number,
                confidence=round(float(plate_conf), 4),
                verification_tier=verification_tier,
                is_verified=is_verified,
                is_member_matched=is_member_matched,
                guard_action=guard_action,
                response_time_ms=total_ms,
                barrier_action="OPEN",
                snapshot_path=snapshot_file_1,
                snapshot_path_2=snapshot_file_2,
                snapshot_path_3=snapshot_file_3,
                plate_crop_path=plate_crop_file,
                details_json=json.dumps(details),
            )
            db.add(scan_log)
            db.commit()
            db.refresh(scan_log)

            event_payload = {
                "cooldown_blocked": False,
                "trace_id": trace_id,
                "scan_log_id": scan_log.id,
                "camera_id": camera.id,
                "camera_name": camera.name,
                "camera_type": cam_type,
                "gate_name": camera.gate_name,
                "scan_status": scan_status,
                "match_type": scan_log.match_type,
                "detected_text": plate_res.plate_text or None,
                "vehicle_type": detected_vehicle_type,
                "vehicle_brand": rev_brand.brand,
                "vehicle_model": rev_brand.model,
                "matched_company": scan_log.matched_company,
                "resident_id": resident_id,
                "member_name": member_name,
                "flat_number": flat_number,
                "confidence": round(float(plate_conf), 4),
                "verification_tier": verification_tier,
                "is_verified": is_verified,
                "is_member_matched": is_member_matched,
                "guard_action": guard_action,
                "response_time_ms": total_ms,
                "barrier_action": "OPEN",
                "barrier_status": "OPEN",
                "snapshot_url": f"/api/scans/{scan_log.id}/snapshot",
                "snapshot_urls": [
                    f"/api/scans/{scan_log.id}/snapshot/1",
                    f"/api/scans/{scan_log.id}/snapshot/2",
                    f"/api/scans/{scan_log.id}/snapshot/3",
                ],
                "plate_crop_url": f"/api/scans/{scan_log.id}/snapshot/plate" if plate_crop_file else None,
                "details": details,
                "timestamp": to_iso_utc(scan_log.timestamp) or iso_utc_now(),
            }
            alert_dispatcher.enqueue_scan_alert(db, event_payload)

        ws_hub.broadcast_threadsafe("scan_event", event_payload)
        trace_logger.log(
            "REVERSE_LOG",
            f"Cam#{camera.id} ({camera.name}) source={trigger_source} operator='{operator}' "
            f"scan_log_id={scan_log.id} plate={plate_res.plate_text or 'UNREAD'} status={scan_status}",
            trace_id=trace_id,
        )
        return event_payload


scan_processor = ScanProcessor()
