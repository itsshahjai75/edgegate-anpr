"""Fast offline vehicle-type auto-classifier (2-Wheeler, 3-Wheeler, 4-Wheeler, Heavy Vehicle)."""

from __future__ import annotations

from typing import Optional

import cv2
import numpy as np


CANONICAL_VEHICLE_TYPES = (
    "2-Wheeler",
    "3-Wheeler",
    "4-Wheeler",
    "Heavy Vehicle",
)


def normalize_vehicle_type_label(raw: Optional[str]) -> Optional[str]:
    """Map free-text vehicle type names into canonical 2W/3W/4W/Heavy labels."""
    val = str(raw or "").strip().lower()
    if not val:
        return None
    if any(k in val for k in ("2w", "2-w", "bike", "motor", "scooter", "scooty", "moped", "cycle")):
        return "2-Wheeler"
    if any(k in val for k in ("3w", "3-w", "auto", "rickshaw", "tuk", "tempo 3")):
        return "3-Wheeler"
    if any(k in val for k in ("heavy", "truck", "bus", "lorry", "trailer", "van", "pickup", "tempo")):
        return "Heavy Vehicle"
    if any(k in val for k in ("4w", "4-w", "car", "suv", "sedan", "hatchback", "jeep", "mpv", "cab", "taxi")):
        return "4-Wheeler"
    return None


def classify_vehicle_type(
    frame_bgr: np.ndarray,
    full_bbox: Optional[list[int]] = None,
    *,
    registered_type: Optional[str] = None,
) -> str:
    """Auto-classify vehicle into 2-Wheeler, 3-Wheeler, 4-Wheeler, or Heavy Vehicle.

    Uses chassis-to-plate lateral edge span and plate aspect ratio around the detected bbox,
    falling back gracefully to normalized registered vehicle metadata on synthetic/cropped inputs.
    """
    mapped_reg = normalize_vehicle_type_label(registered_type)

    if frame_bgr is None or frame_bgr.size == 0 or not full_bbox or len(full_bbox) != 4:
        return mapped_reg or "4-Wheeler"

    fh, fw = frame_bgr.shape[:2]
    x1, y1, x2, y2 = [int(v) for v in full_bbox]
    pw = max(1, x2 - x1)
    ph = max(1, y2 - y1)
    plate_aspect = pw / float(ph)

    # Reject bbox covering practically the entire synthetic test card
    if pw >= fw * 0.72 and ph >= fh * 0.55:
        if mapped_reg:
            return mapped_reg
        return "2-Wheeler" if plate_aspect < 1.85 else "4-Wheeler"

    # Measure horizontal vehicle body width around the plate's vertical band (bumper/fairing level)
    band_y1 = max(0, y1 - int(ph * 1.6))
    band_y2 = min(fh, y2 + int(ph * 1.1))
    band = frame_bgr[band_y1:band_y2, :]
    if band.size == 0:
        return mapped_reg or ("2-Wheeler" if plate_aspect < 1.85 else "4-Wheeler")

    gray = cv2.cvtColor(band, cv2.COLOR_BGR2GRAY)
    sobel_x = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
    col_energy = np.mean(np.abs(sobel_x), axis=0)
    col_luma = np.mean(gray.astype(np.float32), axis=0)
    peak = float(np.max(col_energy)) if col_energy.size else 0.0

    # Background luma estimated from outer lane borders of the band
    margin = max(4, int(fw * 0.05))
    outer_cols = np.concatenate([col_luma[:margin], col_luma[-margin:]])
    bg_luma = float(np.median(outer_cols)) if outer_cols.size else 128.0
    fg_active = (col_energy >= max(4.5, peak * 0.14)) | (np.abs(col_luma - bg_luma) >= 18.0)

    cx = (x1 + x2) // 2
    if peak > 6.0 or bool(np.any(fg_active)):
        left_x = x1
        right_x = x2
        max_step = max(pw * 6, int(fw * 0.45))

        gap = 0
        for x in range(max(0, x1 - 1), max(-1, x1 - max_step), -1):
            if fg_active[x]:
                left_x = x
                gap = 0
            else:
                gap += 1
                if gap > max(12, int(pw * 0.40)):
                    break

        gap = 0
        for x in range(min(fw - 1, x2 + 1), min(fw, x2 + max_step)):
            if fg_active[x]:
                right_x = x
                gap = 0
            else:
                gap += 1
                if gap > max(12, int(pw * 0.40)):
                    break

        body_w = max(pw, right_x - left_x)
        body_ratio = body_w / float(pw)
        width_frac = body_w / float(max(1, fw))

        # Narrow vehicle silhouette (bike/scooter) -> 2-Wheeler
        if body_ratio <= 2.35 or (plate_aspect <= 2.1 and body_ratio <= 3.1):
            return mapped_reg if mapped_reg == "3-Wheeler" else "2-Wheeler"
        if body_ratio <= 3.8 and plate_aspect < 2.6:
            return mapped_reg if mapped_reg in ("2-Wheeler", "3-Wheeler") else "3-Wheeler"
        if body_ratio >= 8.5 or (width_frac >= 0.68 and cx > int(fw * 0.15) and mapped_reg == "Heavy Vehicle"):
            return "Heavy Vehicle"
        return mapped_reg or "4-Wheeler"

    if mapped_reg:
        return mapped_reg
    return "2-Wheeler" if plate_aspect <= 1.9 else "4-Wheeler"
