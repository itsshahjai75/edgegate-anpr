"""5-Angle Company Windshield Logo Matcher with pre-computed feature embeddings."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

import cv2
import numpy as np

from app.config import BASE_DIR


logger = logging.getLogger(__name__)

MOBILENET_ONNX_PATH = BASE_DIR / "models" / "mobilenetv3.onnx"


@dataclass
class LogoMatchResult:
    matched: bool
    company_id: Optional[int]
    company_name: Optional[str]
    image_id: Optional[int]
    confidence: float
    scores: list[dict[str, Any]]


class LogoMatcher:
    """Computes L2-normalized visual embeddings and matches logos via cosine similarity."""

    def __init__(self) -> None:
        self._ort_session = None
        self._ort_input_name: Optional[str] = None
        self._load_optional_onnx()

    def _load_optional_onnx(self) -> None:
        if MOBILENET_ONNX_PATH.exists():
            try:
                import onnxruntime as ort

                self._ort_session = ort.InferenceSession(
                    str(MOBILENET_ONNX_PATH),
                    providers=["CPUExecutionProvider"],
                )
                self._ort_input_name = self._ort_session.get_inputs()[0].name
                logger.info("Loaded MobileNetV3 ONNX logo embedder from %s", MOBILENET_ONNX_PATH)
            except Exception as exc:
                logger.warning("Failed to load MobileNetV3 ONNX model, using CV descriptor: %s", exc)
                self._ort_session = None

    def compute_embedding(self, image_bgr: np.ndarray) -> list[float]:
        """Compute an L2-normalized feature embedding for a logo crop."""
        if image_bgr is None or image_bgr.size == 0:
            raise ValueError("Empty image provided for logo embedding")

        if self._ort_session is not None and self._ort_input_name is not None:
            vec = self._compute_mobilenet_embedding(image_bgr)
        else:
            vec = self._compute_cv_descriptor(image_bgr)

        norm = float(np.linalg.norm(vec))
        if norm > 1e-8:
            vec = vec / norm
        return [round(float(x), 6) for x in vec.tolist()]

    def compute_embedding_from_file(self, path: Path) -> list[float]:
        img = cv2.imread(str(path))
        if img is None:
            raise ValueError(f"Could not read image at {path}")
        return self.compute_embedding(img)

    def _compute_mobilenet_embedding(self, image_bgr: np.ndarray) -> np.ndarray:
        rgb = cv2.cvtColor(cv2.resize(image_bgr, (224, 224)), cv2.COLOR_BGR2RGB)
        arr = rgb.astype(np.float32) / 255.0
        mean = np.array([0.485, 0.456, 0.406], dtype=np.float32)
        std = np.array([0.229, 0.224, 0.225], dtype=np.float32)
        arr = (arr - mean) / std
        tensor = np.transpose(arr, (2, 0, 1))[None, ...]
        out = self._ort_session.run(None, {self._ort_input_name: tensor})[0]
        return out.reshape(-1).astype(np.float32)

    def _compute_cv_descriptor(self, image_bgr: np.ndarray) -> np.ndarray:
        """
        Lightweight deterministic visual embedding combining:
        1. Global + 2x2 spatial HSV color histograms (captures brand palette)
        2. Spatial edge orientation histogram (8 bins across 3x3 grid, captures shape/angle)
        3. Downsampled normalized luminance structure (12x12)
        """
        resized = cv2.resize(image_bgr, (96, 96), interpolation=cv2.INTER_AREA)
        hsv = cv2.cvtColor(resized, cv2.COLOR_BGR2HSV)
        gray = cv2.cvtColor(resized, cv2.COLOR_BGR2GRAY)

        # 1. Global + 2x2 HSV histograms
        features: list[np.ndarray] = []
        global_hist = cv2.calcHist([hsv], [0, 1], None, [12, 4], [0, 180, 0, 256]).flatten()
        global_hist = global_hist / (np.linalg.norm(global_hist) + 1e-8)
        features.append(global_hist * 1.2)

        for gy in range(2):
            for gx in range(2):
                cell = hsv[gy * 48 : (gy + 1) * 48, gx * 48 : (gx + 1) * 48]
                h_cell = cv2.calcHist([cell], [0, 1], None, [8, 3], [0, 180, 0, 256]).flatten()
                h_cell = h_cell / (np.linalg.norm(h_cell) + 1e-8)
                features.append(h_cell * 0.8)

        # 2. Gradient orientation histogram on 3x3 cells
        gx_grad = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
        gy_grad = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
        mag, ang = cv2.cartToPolar(gx_grad, gy_grad, angleInDegrees=True)
        ang_bins = np.floor((ang % 180.0) / 22.5).astype(np.int32) % 8
        hog_feats: list[float] = []
        for cy in range(3):
            for cx in range(3):
                m_patch = mag[cy * 32 : (cy + 1) * 32, cx * 32 : (cx + 1) * 32]
                b_patch = ang_bins[cy * 32 : (cy + 1) * 32, cx * 32 : (cx + 1) * 32]
                hist = np.bincount(b_patch.ravel(), weights=m_patch.ravel(), minlength=8)
                hist = hist / (np.linalg.norm(hist) + 1e-8)
                hog_feats.extend(hist.tolist())
        hog_arr = np.array(hog_feats, dtype=np.float32)
        hog_arr = hog_arr / (np.linalg.norm(hog_arr) + 1e-8)
        features.append(hog_arr * 1.3)

        # 3. Zero-mean normalized grayscale structural patch
        tiny = cv2.resize(gray, (12, 12), interpolation=cv2.INTER_AREA).astype(np.float32).ravel()
        tiny = tiny - float(np.mean(tiny))
        tiny = tiny / (np.linalg.norm(tiny) + 1e-8)
        features.append(tiny * 0.9)

        return np.concatenate(features).astype(np.float32)

    @staticmethod
    def cosine_similarity(vec_a: np.ndarray, vec_b: np.ndarray) -> float:
        denom = float(np.linalg.norm(vec_a) * np.linalg.norm(vec_b))
        if denom <= 1e-8:
            return 0.0
        sim = float(np.dot(vec_a, vec_b) / denom)
        return max(0.0, min(1.0, sim))

    def _candidate_crops(self, windshield_bgr: np.ndarray) -> list[np.ndarray]:
        """Generate full crop + centered/salient sub-crops so logos inside a wider ROI still match."""
        crops = [windshield_bgr]
        h, w = windshield_bgr.shape[:2]
        if h >= 64 and w >= 64:
            # Center 70% crop
            y1, y2 = int(h * 0.15), int(h * 0.85)
            x1, x2 = int(w * 0.15), int(w * 0.85)
            crops.append(windshield_bgr[y1:y2, x1:x2])

            # Salient non-background bounding box via adaptive edge/saturation mask
            gray = cv2.cvtColor(windshield_bgr, cv2.COLOR_BGR2GRAY)
            edges = cv2.Canny(gray, 50, 150)
            kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (9, 9))
            dilated = cv2.dilate(edges, kernel, iterations=2)
            contours, _ = cv2.findContours(dilated, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            if contours:
                largest = max(contours, key=cv2.contourArea)
                bx, by, bw, bh = cv2.boundingRect(largest)
                if bw * bh > (w * h * 0.04) and bw * bh < (w * h * 0.92):
                    pad_x = int(bw * 0.08)
                    pad_y = int(bh * 0.08)
                    cx1 = max(0, bx - pad_x)
                    cy1 = max(0, by - pad_y)
                    cx2 = min(w, bx + bw + pad_x)
                    cy2 = min(h, by + bh + pad_y)
                    crops.append(windshield_bgr[cy1:cy2, cx1:cx2])
        return crops

    def match_windshield(
        self,
        windshield_bgr: np.ndarray,
        company_templates: list[dict[str, Any]],
        threshold: float = 0.72,
    ) -> LogoMatchResult:
        """Compare windshield crop against all active companies' up-to-5 logo embeddings."""
        if windshield_bgr is None or windshield_bgr.size == 0 or not company_templates:
            return LogoMatchResult(
                matched=False,
                company_id=None,
                company_name=None,
                image_id=None,
                confidence=0.0,
                scores=[],
            )

        crops = self._candidate_crops(windshield_bgr)
        crop_vecs = [np.array(self.compute_embedding(c), dtype=np.float32) for c in crops]

        company_best: list[dict[str, Any]] = []
        best_overall: Optional[dict[str, Any]] = None

        for comp in company_templates:
            if not comp.get("is_active", True):
                continue
            best_sim = 0.0
            best_img_id: Optional[int] = None

            for img_entry in comp.get("images", []):
                emb_list = img_entry.get("embedding")
                if not emb_list:
                    continue
                ref_vec = np.array(emb_list, dtype=np.float32)
                for q_vec in crop_vecs:
                    if q_vec.shape != ref_vec.shape:
                        continue
                    sim = self.cosine_similarity(q_vec, ref_vec)
                    if sim > best_sim:
                        best_sim = sim
                        best_img_id = img_entry.get("id")

            entry = {
                "company_id": comp["id"],
                "company_name": comp["name"],
                "image_id": best_img_id,
                "similarity": round(best_sim, 4),
            }
            company_best.append(entry)
            if best_overall is None or best_sim > best_overall["similarity"]:
                best_overall = entry

        company_best.sort(key=lambda x: x["similarity"], reverse=True)

        if best_overall and best_overall["similarity"] >= threshold:
            return LogoMatchResult(
                matched=True,
                company_id=best_overall["company_id"],
                company_name=best_overall["company_name"],
                image_id=best_overall["image_id"],
                confidence=best_overall["similarity"],
                scores=company_best[:5],
            )

        return LogoMatchResult(
            matched=False,
            company_id=best_overall["company_id"] if best_overall else None,
            company_name=best_overall["company_name"] if best_overall else None,
            image_id=best_overall["image_id"] if best_overall else None,
            confidence=best_overall["similarity"] if best_overall else 0.0,
            scores=company_best[:5],
        )


def parse_embedding_json(raw: Optional[str]) -> Optional[list[float]]:
    if not raw:
        return None
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, list) and parsed:
            return [float(x) for x in parsed]
    except (ValueError, TypeError):
        return None
    return None


logo_matcher = LogoMatcher()
