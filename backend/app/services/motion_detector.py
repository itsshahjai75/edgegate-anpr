"""Lightweight OpenCV ROI motion detector to avoid unnecessary AI inference."""

from __future__ import annotations

from typing import Any

import cv2
import numpy as np


def crop_normalized_roi(frame: np.ndarray, roi: dict[str, Any]) -> np.ndarray:
    """Crop a normalized (0..1) ROI box from a BGR image safely."""
    h, w = frame.shape[:2]
    x1 = max(0, min(w - 1, int(float(roi.get("x", 0.0)) * w)))
    y1 = max(0, min(h - 1, int(float(roi.get("y", 0.0)) * h)))
    rw = max(1, int(float(roi.get("w", 1.0)) * w))
    rh = max(1, int(float(roi.get("h", 1.0)) * h))
    x2 = max(x1 + 1, min(w, x1 + rw))
    y2 = max(y1 + 1, min(h, y1 + rh))
    return frame[y1:y2, x1:x2]


class ROIMotionDetector:
    """Detects vehicle-shaped motion inside focused plate_roi (and optional windshield_roi)."""

    def __init__(self, diff_threshold: int = 24, min_changed_ratio: float = 0.020) -> None:
        self.diff_threshold = diff_threshold
        self.min_changed_ratio = min_changed_ratio
        self._prev_gray: dict[int, np.ndarray] = {}

    def reset(self, camera_id: int) -> None:
        self._prev_gray.pop(camera_id, None)

    @staticmethod
    def _is_vehicle_like_motion(
        thresh_plate: np.ndarray, changed_ratio: float, gray_plate: np.ndarray | None = None
    ) -> bool:
        """Accept 2W/3W/4W/Heavy vehicles while rejecting thin human silhouettes and shadows."""
        if changed_ratio < 0.012:
            return False
        # Large close-up vehicle front/rear filling ROI
        if changed_ratio >= 0.22:
            return True

        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (7, 3))
        dilated = cv2.dilate(thresh_plate, kernel, iterations=1)
        contours, _ = cv2.findContours(dilated, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not contours:
            return False

        roi_h, roi_w = thresh_plate.shape[:2]
        roi_area = float(max(1, roi_h * roi_w))
        for cnt in contours:
            cx, cy, bw, bh = cv2.boundingRect(cnt)
            area_frac = (bw * bh) / roi_area
            if area_frac < 0.008:
                continue
            aspect = bw / float(max(1, bh))
            # 3-Wheeler / 4-Wheeler / Heavy vehicles: wider horizontal profile
            if aspect >= 1.0 or (bw >= roi_w * 0.25 and aspect >= 0.72):
                return True
            # 2-Wheeler (bike/scooter) front/rear profile: compact, with plate/headlight edge structure
            if 0.55 <= aspect < 1.0 and area_frac >= 0.012:
                if gray_plate is not None:
                    patch = gray_plate[cy : cy + bh, cx : cx + bw]
                    if patch.size > 0:
                        edges_y = cv2.Sobel(patch, cv2.CV_32F, 0, 1, ksize=3)
                        if float(np.mean(np.abs(edges_y))) >= 10.0:
                            return True
                else:
                    return True
        return False

    def has_motion(
        self,
        camera_id: int,
        frame: np.ndarray,
        plate_roi: dict[str, Any],
        windshield_roi: dict[str, Any],
        *,
        include_windshield: bool = False,
    ) -> tuple[bool, float]:
        """Return (vehicle_motion_detected, changed_ratio) focusing on plate ROI for 2W/3W/4W/Heavy."""
        plate_crop = crop_normalized_roi(frame, plate_roi)
        p_small = cv2.resize(cv2.cvtColor(plate_crop, cv2.COLOR_BGR2GRAY), (192, 96))

        if include_windshield:
            wind_crop = crop_normalized_roi(frame, windshield_roi)
            w_small = cv2.resize(cv2.cvtColor(wind_crop, cv2.COLOR_BGR2GRAY), (192, 64))
            combined = np.vstack([p_small, w_small])
        else:
            combined = p_small

        blurred = cv2.GaussianBlur(combined, (9, 9), 0)

        prev = self._prev_gray.get(camera_id)
        self._prev_gray[camera_id] = blurred
        if prev is None or prev.shape != blurred.shape:
            return False, 0.0

        delta = cv2.absdiff(prev, blurred)
        _, thresh = cv2.threshold(delta, self.diff_threshold, 255, cv2.THRESH_BINARY)
        changed_ratio = float(np.count_nonzero(thresh)) / float(thresh.size)
        if changed_ratio < self.min_changed_ratio:
            return False, changed_ratio

        plate_thresh = thresh[:96, :]
        plate_ratio = float(np.count_nonzero(plate_thresh)) / float(plate_thresh.size)
        if not self._is_vehicle_like_motion(plate_thresh, plate_ratio, gray_plate=p_small):
            return False, changed_ratio
        return True, changed_ratio
