"""Lightweight OpenCV ROI motion & background-presence detector for reliable 24x7 ANPR."""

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
    """Detects fast, slow, and stationary vehicles inside plate_roi using dual-reference diff."""

    def __init__(self, diff_threshold: int = 20, min_changed_ratio: float = 0.014) -> None:
        self.diff_threshold = diff_threshold
        self.min_changed_ratio = min_changed_ratio
        self._prev_gray: dict[int, np.ndarray] = {}
        self._bg_gray: dict[int, np.ndarray] = {}
        self._osd_mask_applied: bool = True

    def reset(self, camera_id: int) -> None:
        self._prev_gray.pop(camera_id, None)
        self._bg_gray.pop(camera_id, None)

    def clear_all(self) -> None:
        self._prev_gray.clear()
        self._bg_gray.clear()

    @staticmethod
    def compute_vehicle_focus_score(plate_crop: np.ndarray) -> float:
        """Estimate plate sharpness & horizontal character-edge energy inside plate ROI."""
        if plate_crop is None or plate_crop.size == 0:
            return 0.0
        h, w = plate_crop.shape[:2]
        if w > 480:
            plate_crop = cv2.resize(plate_crop, (480, max(1, int(h * 480.0 / w))), interpolation=cv2.INTER_AREA)
        gray = cv2.cvtColor(plate_crop, cv2.COLOR_BGR2GRAY)
        lap = float(cv2.Laplacian(gray, cv2.CV_32F).var())
        sobel_x = float(np.mean(np.abs(cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3))))
        return lap * 0.4 + sobel_x * 3.0

    @staticmethod
    def _is_vehicle_like_motion(
        thresh_plate: np.ndarray, changed_ratio: float, gray_plate: np.ndarray | None = None
    ) -> bool:
        """Accept 2W/3W/4W/Heavy vehicles (fast or slow) while rejecting thin isolated pedestrian silhouettes."""
        if changed_ratio < 0.012:
            return False

        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (7, 3))
        dilated = cv2.dilate(thresh_plate, kernel, iterations=1)
        contours, _ = cv2.findContours(dilated, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not contours:
            return False

        roi_h, roi_w = thresh_plate.shape[:2]
        roi_area = float(max(1, roi_h * roi_w))
        has_vehicle_blob = False
        tall_human_only = False

        for cnt in contours:
            cx, cy, bw, bh = cv2.boundingRect(cnt)
            area_frac = (bw * bh) / roi_area
            if area_frac < 0.008:
                continue
            aspect = bw / float(max(1, bh))
            # Reject only clearly thin upright human silhouette without wider bumper/plate width
            if aspect < 0.65 and bh >= roi_h * 0.60 and bw < roi_w * 0.20:
                tall_human_only = True
                continue
            if aspect >= 0.90 or bw >= roi_w * 0.22 or area_frac >= 0.04:
                has_vehicle_blob = True
                break
            if 0.65 <= aspect < 0.90 and area_frac >= 0.014 and gray_plate is not None:
                patch = gray_plate[cy : cy + bh, cx : cx + bw]
                if patch.size > 0:
                    edges_x = float(np.mean(np.abs(cv2.Sobel(patch, cv2.CV_32F, 1, 0, ksize=3))))
                    edges_y = float(np.mean(np.abs(cv2.Sobel(patch, cv2.CV_32F, 0, 1, ksize=3))))
                    if edges_x >= 10.0 and edges_y >= 9.0:
                        has_vehicle_blob = True
                        break

        if has_vehicle_blob:
            return True
        if changed_ratio >= 0.20 and not tall_human_only:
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
        """Detect vehicle arrival/presence using both frame-to-frame diff and adaptive background diff."""
        plate_crop = crop_normalized_roi(frame, plate_roi)
        p_small = cv2.resize(cv2.cvtColor(plate_crop, cv2.COLOR_BGR2GRAY), (192, 96))

        # Mask camera OSD clock strips at outer top/bottom edges if plate_roi covers full height
        ry = float(plate_roi.get("y", 0.0))
        rh = float(plate_roi.get("h", 1.0))
        if ry <= 0.06 and rh >= 0.70:
            p_small[:10, :] = 128
        if (ry + rh) >= 0.94 and rh >= 0.70:
            p_small[-10:, :] = 128

        if include_windshield:
            wind_crop = crop_normalized_roi(frame, windshield_roi)
            w_small = cv2.resize(cv2.cvtColor(wind_crop, cv2.COLOR_BGR2GRAY), (192, 64))
            combined = np.vstack([p_small, w_small])
        else:
            combined = p_small

        blurred = cv2.GaussianBlur(combined, (7, 7), 0)

        prev = self._prev_gray.get(camera_id)
        bg = self._bg_gray.get(camera_id)
        self._prev_gray[camera_id] = blurred

        if prev is None or prev.shape != blurred.shape or bg is None or bg.shape != blurred.shape:
            self._bg_gray[camera_id] = blurred.astype(np.float32)
            return False, 0.0

        delta_prev = cv2.absdiff(prev, blurred)
        bg_u8 = cv2.convertScaleAbs(bg)
        delta_bg = cv2.absdiff(bg_u8, blurred)
        delta = cv2.max(delta_prev, delta_bg)

        _, thresh = cv2.threshold(delta, self.diff_threshold, 255, cv2.THRESH_BINARY)
        changed_ratio = float(np.count_nonzero(thresh)) / float(thresh.size)

        if changed_ratio < self.min_changed_ratio:
            # Idle gate: gradually adapt background model for day/night lighting transitions
            cv2.accumulateWeighted(blurred.astype(np.float32), bg, 0.04)
            return False, changed_ratio

        plate_thresh = thresh[:96, :]
        plate_ratio = float(np.count_nonzero(plate_thresh)) / float(plate_thresh.size)
        if not self._is_vehicle_like_motion(plate_thresh, plate_ratio, gray_plate=p_small):
            cv2.accumulateWeighted(blurred.astype(np.float32), bg, 0.02)
            return False, changed_ratio

        # Very slowly blend background only if lighting shifted globally (prevents stuck foreground after >30s)
        cv2.accumulateWeighted(blurred.astype(np.float32), bg, 0.004)
        return True, changed_ratio
