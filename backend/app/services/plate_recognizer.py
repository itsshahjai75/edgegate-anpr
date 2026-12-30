"""License Plate Detection (YOLOv8/v11 ONNX + CV fallback) and PaddleOCR Reader."""

from __future__ import annotations

import gc
import logging
import os
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import cv2
import numpy as np

from app.config import BASE_DIR
from app.schemas import normalize_plate_text


logger = logging.getLogger(__name__)

# Configure local model cache, CPU thread caps, and disable online checks for smooth 24x7 edge runtime
LOCAL_PADDLEX_DIR = BASE_DIR / "models" / ".paddlex"
LOCAL_PADDLEX_DIR.mkdir(parents=True, exist_ok=True)
os.environ.setdefault("PADDLE_PDX_CACHE_HOME", str(LOCAL_PADDLEX_DIR))
os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")
os.environ.setdefault("FLAGS_use_mkldnn", "0")
os.environ.setdefault("FLAGS_eager_delete_tensor_gb", "0.0")
os.environ.setdefault("FLAGS_memory_fraction_of_eager_deletion", "1.0")
os.environ.setdefault("FLAGS_fraction_of_cpu_memory_to_use", "0.25")
os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
cv2.setNumThreads(1)

YOLO_PLATE_ONNX_PATH = BASE_DIR / "models" / "plate_yolov8n.onnx"

# Common Indian / international plate regex hint for picking best token among noisy lines
PLATE_PATTERN = re.compile(r"[A-Z]{2}\d{1,2}[A-Z]{1,3}\d{2,4}|[A-Z0-9]{5,12}")
STD_IN_PLATE_RE = re.compile(r"^([A-Z0-9]{2})([A-Z0-9]{2})([A-Z0-9]{1,3})([A-Z0-9]{4})$")

# Visual confusion sets common on 3D embossed/raised acrylic & angled CCTV plates
_DIGIT_TO_LETTER = {"0": "O", "1": "I", "2": "Z", "5": "S", "6": "G", "8": "B"}
_LETTER_TO_DIGIT = {"O": "0", "Q": "0", "D": "0", "I": "1", "L": "1", "Z": "2", "S": "5", "G": "6", "B": "8"}
_CONFUSABLE_GROUPS = [
    frozenset("WVHM"),   # 3D raised W frequently misread as H, V, or M due to stroke shadows
    frozenset("VY"),
    frozenset("HN"),
    frozenset("OQ0D"),
    frozenset("I1L"),
    frozenset("B8"),
    frozenset("S5"),
    frozenset("Z2"),
    frozenset("G6"),
]


def _chars_visually_confusable(a: str, b: str) -> bool:
    if a == b:
        return True
    return any(a in g and b in g for g in _CONFUSABLE_GROUPS)


def _correct_indian_plate_slots(text: str) -> str:
    """Apply conservative Indian plate positional rules (LL DD LL DDDD) to clean OCR swaps."""
    if not text or len(text) < 8 or len(text) > 11:
        return text
    # Skip BH-series plates (e.g., 22BH1234AA)
    if len(text) >= 9 and text[0:2].isdigit() and text[2:4] == "BH":
        return text
    m = STD_IN_PLATE_RE.match(text)
    if not m:
        return text
    state, rto, series, number = m.groups()
    state_c = "".join(_DIGIT_TO_LETTER.get(ch, ch) for ch in state)
    rto_c = "".join(_LETTER_TO_DIGIT.get(ch, ch) for ch in rto)
    series_c = "".join(_DIGIT_TO_LETTER.get(ch, ch) for ch in series)
    number_c = "".join(_LETTER_TO_DIGIT.get(ch, ch) for ch in number)
    if state_c.isalpha() and rto_c.isdigit() and series_c.isalpha() and number_c.isdigit():
        return f"{state_c}{rto_c}{series_c}{number_c}"
    return text


def _match_authorized_with_confusion(
    candidate: str,
    authorized_plates: Optional[set[str]],
    confidence: float,
) -> Optional[str]:
    """Return a UNIQUE registered plate if candidate differs by at most 1 3D-confusable char (W/H/V/M, 0/O, etc.)."""
    if not authorized_plates or not candidate or confidence < 0.60:
        return None
    if candidate in authorized_plates:
        return candidate
    matches: list[str] = []
    cand_len = len(candidate)
    for auth_p in authorized_plates:
        if len(auth_p) != cand_len:
            continue
        diffs = 0
        ok = True
        for ca, cb in zip(candidate, auth_p):
            if ca == cb:
                continue
            if not _chars_visually_confusable(ca, cb):
                ok = False
                break
            diffs += 1
            if diffs > 1:
                ok = False
                break
        if ok and diffs == 1:
            matches.append(auth_p)
            if len(matches) > 1:
                return None  # Ambiguous: never guess between two registered plates
    return matches[0] if len(matches) == 1 else None


@dataclass
class PlateDetectionResult:
    detected: bool
    plate_text: str
    raw_text: str
    confidence: float
    bbox: Optional[list[int]] = None
    candidates: list[dict[str, Any]] = field(default_factory=list)


class PlateRecognizer:
    """Thread-safe license plate detector and PaddleOCR recognizer."""

    def __init__(self) -> None:
        self._ocr = None
        self._ocr_executor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="paddle-ocr"
        )
        self._infer_count = 0
        self._yolo_session = None
        self._yolo_input_name: Optional[str] = None
        self._load_optional_yolo()

    def _reset_ocr_executor(self) -> None:
        """Abandon a hung OCR worker thread cleanly and spawn a fresh executor."""
        try:
            self._ocr_executor.shutdown(wait=False, cancel_futures=True)
        except Exception:
            pass
        self._ocr = None
        self._ocr_executor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="paddle-ocr"
        )

    @property
    def is_ready(self) -> bool:
        return self._ocr is not None

    def _init_and_warmup_on_worker(self) -> None:
        if self._ocr is None:
            from paddleocr import PaddleOCR

            mobile_det_dir = LOCAL_PADDLEX_DIR / "official_models" / "PP-OCRv5_mobile_det"
            mobile_rec_dir = LOCAL_PADDLEX_DIR / "official_models" / "en_PP-OCRv5_mobile_rec"
            if mobile_det_dir.is_dir() and mobile_rec_dir.is_dir():
                self._ocr = PaddleOCR(
                    lang="en",
                    text_detection_model_name="PP-OCRv5_mobile_det",
                    text_recognition_model_name="en_PP-OCRv5_mobile_rec",
                    use_doc_orientation_classify=False,
                    use_doc_unwarping=False,
                    use_textline_orientation=False,
                    enable_mkldnn=False,
                )
                logger.info("Initialized offline lightweight PaddleOCR engine (PP-OCRv5_mobile_det)")
            else:
                self._ocr = PaddleOCR(
                    lang="en",
                    use_doc_orientation_classify=False,
                    use_doc_unwarping=False,
                    use_textline_orientation=False,
                    enable_mkldnn=False,
                )
                logger.info("Initialized offline PaddleOCR engine")
        dummy = np.full((64, 180, 3), 240, dtype=np.uint8)
        self._ocr.predict(dummy)
        gc.collect()

    def warmup(self) -> None:
        """Pre-load PaddleOCR models on the dedicated OCR worker thread."""
        try:
            self._ocr_executor.submit(self._init_and_warmup_on_worker).result(timeout=60)
        except Exception as exc:
            logger.warning("PaddleOCR warmup failed: %s", exc)

    def _predict_on_worker(self, prepared: np.ndarray):
        if self._ocr is None:
            self._init_and_warmup_on_worker()
        out = self._ocr.predict(prepared)
        self._infer_count += 1
        if self._infer_count % 20 == 0:
            gc.collect()
        return out

    def _load_optional_yolo(self) -> None:
        if YOLO_PLATE_ONNX_PATH.exists():
            try:
                import onnxruntime as ort

                self._yolo_session = ort.InferenceSession(
                    str(YOLO_PLATE_ONNX_PATH),
                    providers=["CPUExecutionProvider"],
                )
                self._yolo_input_name = self._yolo_session.get_inputs()[0].name
                logger.info("Loaded YOLO plate ONNX model from %s", YOLO_PLATE_ONNX_PATH)
            except Exception as exc:
                logger.warning("Failed to load YOLO ONNX model, using CV proposal: %s", exc)
                self._yolo_session = None

    def _detect_plate_boxes_yolo(self, image_bgr: np.ndarray) -> list[list[int]]:
        """Run YOLOv8/v11 ONNX inference if plate_yolov8n.onnx is present."""
        if self._yolo_session is None or self._yolo_input_name is None:
            return []
        h, w = image_bgr.shape[:2]
        resized = cv2.resize(image_bgr, (640, 640))
        rgb = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0
        tensor = np.transpose(rgb, (2, 0, 1))[None, ...]
        preds = self._yolo_session.run(None, {self._yolo_input_name: tensor})[0]
        arr = np.squeeze(preds)
        if arr.ndim == 2 and arr.shape[0] < arr.shape[1]:
            arr = arr.T
        boxes: list[list[int]] = []
        scores: list[float] = []
        for row in arr:
            if row.shape[0] < 5:
                continue
            conf = float(np.max(row[4:]))
            if conf < 0.35:
                continue
            cx, cy, bw, bh = row[:4]
            x1 = int((cx - bw / 2.0) * w / 640.0)
            y1 = int((cy - bh / 2.0) * h / 640.0)
            x2 = int((cx + bw / 2.0) * w / 640.0)
            y2 = int((cy + bh / 2.0) * h / 640.0)
            boxes.append([max(0, x1), max(0, y1), min(w - x1, x2 - x1), min(h - y1, y2 - y1)])
            scores.append(conf)
        if not boxes:
            return []
        indices = cv2.dnn.NMSBoxes(boxes, scores, 0.35, 0.45)
        result: list[list[int]] = []
        for idx in np.array(indices).flatten().tolist():
            bx, by, bw, bh = boxes[idx]
            result.append([bx, by, bx + bw, by + bh])
        return result

    @staticmethod
    def _detect_plate_boxes_cv(image_bgr: np.ndarray) -> list[list[int]]:
        """Fast morphological plate candidate proposal (preserves detail up to 960px for night/distant plates)."""
        h, w = image_bgr.shape[:2]
        scale = 1.0
        work = image_bgr
        if w > 960:
            scale = 960.0 / float(w)
            work = cv2.resize(image_bgr, (960, max(1, int(h * scale))), interpolation=cv2.INTER_AREA)

        wh, ww = work.shape[:2]
        gray = cv2.cvtColor(work, cv2.COLOR_BGR2GRAY)
        # Boost low-light contrast subtly for candidate proposal at night
        if float(np.mean(gray)) < 85.0:
            clahe = cv2.createCLAHE(clipLimit=2.2, tileGridSize=(8, 8))
            gray = clahe.apply(gray)
        blur = cv2.GaussianBlur(gray, (5, 5), 0)
        edges = cv2.Canny(blur, 50, 160)
        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (13, 4))
        closed = cv2.morphologyEx(edges, cv2.MORPH_CLOSE, kernel, iterations=2)
        contours, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

        inv_scale = 1.0 / scale
        boxes: list[tuple[float, list[int]]] = []
        for cnt in contours:
            x, y, bw, bh = cv2.boundingRect(cnt)
            if bw < 34 or bh < 11:
                continue
            aspect = bw / float(bh)
            area_ratio = (bw * bh) / float(max(1, ww * wh))
            # Support both 1-line wide (car/truck/BH) and 2-line (2W bike/3W auto) plates; reject vertical/human blobs
            if 1.15 <= aspect <= 8.5 and 0.004 <= area_ratio <= 0.85:
                patch = gray[y : y + bh, x : x + bw]
                # Require crisp horizontal character-stroke gradient variance (skips smooth clothes/walls/shadows)
                grad_x = float(np.mean(np.abs(cv2.Sobel(patch, cv2.CV_32F, 1, 0, ksize=3))))
                if grad_x < 7.5:
                    continue
                ox1 = int(max(0, (x - int(bw * 0.06)) * inv_scale))
                oy1 = int(max(0, (y - int(bh * 0.10)) * inv_scale))
                ox2 = int(min(w, (x + bw + int(bw * 0.06)) * inv_scale))
                oy2 = int(min(h, (y + bh + int(bh * 0.10)) * inv_scale))
                boxes.append((bw * bh * grad_x, [ox1, oy1, ox2, oy2]))
        boxes.sort(key=lambda item: item[0], reverse=True)
        return [b for _, b in boxes[:2]]

    @staticmethod
    def _enhance_for_night_and_blur(crop_bgr: np.ndarray, *, force_night: bool = False) -> np.ndarray:
        """Apply fast LAB-CLAHE, adaptive gamma, and unsharp masking for dark/night or blurry plates."""
        if crop_bgr is None or crop_bgr.size == 0:
            return crop_bgr
        gray = cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2GRAY)
        mean_luma = float(np.mean(gray))
        lap_var = float(cv2.Laplacian(gray, cv2.CV_32F).var())
        out = crop_bgr

        if force_night or mean_luma < 105.0 or mean_luma > 215.0:
            # Gamma lift for dark night plates without blowing out bright IR headlights
            if mean_luma < 85.0:
                gamma = 0.65
                table = np.array([((i / 255.0) ** gamma) * 255 for i in range(256)], dtype=np.uint8)
                # Use <1.0 exponent to brighten dark pixels: val^(0.65)
                out = cv2.LUT(out, table)
            lab = cv2.cvtColor(out, cv2.COLOR_BGR2LAB)
            l_ch, a_ch, b_ch = cv2.split(lab)
            clahe = cv2.createCLAHE(clipLimit=2.6, tileGridSize=(8, 8))
            l_eq = clahe.apply(l_ch)
            out = cv2.cvtColor(cv2.merge((l_eq, a_ch, b_ch)), cv2.COLOR_LAB2BGR)

        if force_night or lap_var < 160.0:
            blurred = cv2.GaussianBlur(out, (0, 0), 1.4)
            out = cv2.addWeighted(out, 1.50, blurred, -0.50, 0)
        return out

    @staticmethod
    def _flatten_3d_shadow_and_glare(crop_bgr: np.ndarray) -> np.ndarray:
        """Flatten 3D embossed letter shadows & specular glare using fast morphological illumination division."""
        if crop_bgr is None or crop_bgr.size == 0:
            return crop_bgr
        gray = cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2GRAY)
        # Estimate smooth uneven plate background (removes raised-letter cast shadows & glare gradients)
        h, w = gray.shape[:2]
        ksize = max(15, min(51, int(min(h, w) * 0.45) | 1))
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (ksize, ksize))
        bg = cv2.morphologyEx(gray, cv2.MORPH_CLOSE, kernel)
        bg = cv2.GaussianBlur(bg, (0, 0), max(3.0, ksize * 0.25))
        norm = cv2.divide(gray, np.maximum(bg, 1), scale=255)
        clahe = cv2.createCLAHE(clipLimit=1.8, tileGridSize=(8, 4))
        eq = clahe.apply(norm)
        # Slight unsharp edge recovery keeps thin inner strokes of 'W' vs 'H'/'V' separated
        soft = cv2.GaussianBlur(eq, (0, 0), 0.9)
        sharp = cv2.addWeighted(eq, 1.35, soft, -0.35, 0)
        return cv2.cvtColor(sharp, cv2.COLOR_GRAY2BGR)

    @staticmethod
    def _prepare_ocr_crop_with_meta(crop_bgr: np.ndarray) -> tuple[np.ndarray, float, int]:
        """Normalize crop resolution and return (prepared_bgr, total_scale, pad_px)."""
        h, w = crop_bgr.shape[:2]
        total_scale = 1.0
        if w > 1280:
            scale = 1280.0 / float(w)
            crop_bgr = cv2.resize(
                crop_bgr,
                (1280, max(1, int(h * scale))),
                interpolation=cv2.INTER_AREA,
            )
            total_scale *= scale
            h, w = crop_bgr.shape[:2]
        if h < 72 or w < 260:
            scale = max(72.0 / max(1, h), 260.0 / max(1, w), 1.5)
            scale = min(scale, 3.2)
            crop_bgr = cv2.resize(
                crop_bgr,
                (int(w * scale), int(h * scale)),
                interpolation=cv2.INTER_CUBIC,
            )
            total_scale *= scale
        # Gentle de-blur sharpening only on notably soft CCTV crops before OCR
        gray = cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2GRAY)
        if float(cv2.Laplacian(gray, cv2.CV_32F).var()) < 110.0:
            blur = cv2.GaussianBlur(crop_bgr, (0, 0), 1.2)
            crop_bgr = cv2.addWeighted(crop_bgr, 1.38, blur, -0.38, 0)
        pad_px = 12
        prepared = cv2.copyMakeBorder(
            crop_bgr, pad_px, pad_px, pad_px, pad_px, cv2.BORDER_CONSTANT, value=(255, 255, 255)
        )
        return prepared, total_scale, pad_px

    @staticmethod
    def _prepare_ocr_crop(crop_bgr: np.ndarray) -> np.ndarray:
        """Normalize crop resolution (upscale tiny plates, cap huge crops) for fast PaddleOCR."""
        prepared, _, _ = PlateRecognizer._prepare_ocr_crop_with_meta(crop_bgr)
        return prepared

    def _run_paddle_ocr(self, crop_bgr: np.ndarray) -> list[tuple[str, float, Optional[list[int]]]]:
        ch, cw = crop_bgr.shape[:2]
        prepared, scale, pad = self._prepare_ocr_crop_with_meta(crop_bgr)
        try:
            results = self._ocr_executor.submit(self._predict_on_worker, prepared).result(
                timeout=20
            )
        except Exception as exc:
            logger.warning("PaddleOCR worker timeout/error recovered cleanly: %s", exc or type(exc).__name__)
            self._reset_ocr_executor()
            return []
        lines: list[tuple[str, float, Optional[list[int]]]] = []
        if not results:
            return lines
        first = results[0]
        rec_texts = first.get("rec_texts") if hasattr(first, "get") else getattr(first, "rec_texts", [])
        rec_scores = first.get("rec_scores") if hasattr(first, "get") else getattr(first, "rec_scores", [])
        dt_polys = first.get("dt_polys") if hasattr(first, "get") else getattr(first, "dt_polys", None)
        rec_boxes = first.get("rec_boxes") if hasattr(first, "get") else getattr(first, "rec_boxes", None)
        polys_or_boxes = list(rec_boxes) if rec_boxes is not None else (list(dt_polys) if dt_polys is not None else [])

        for idx, (txt, score) in enumerate(zip(rec_texts or [], rec_scores or [])):
            cleaned = str(txt or "").strip()
            if not cleaned:
                continue
            mapped_box: Optional[list[int]] = None
            if idx < len(polys_or_boxes):
                try:
                    raw_b = polys_or_boxes[idx]
                    arr = np.asarray(raw_b, dtype=np.float32)
                    if arr.ndim == 1 and arr.size == 4:
                        px1, py1, px2, py2 = float(arr[0]), float(arr[1]), float(arr[2]), float(arr[3])
                    else:
                        pts = arr.reshape(-1, 2)
                        px1, py1 = float(np.min(pts[:, 0])), float(np.min(pts[:, 1]))
                        px2, py2 = float(np.max(pts[:, 0])), float(np.max(pts[:, 1]))
                    ox1 = max(0, min(cw - 1, int((px1 - pad) / max(0.01, scale))))
                    oy1 = max(0, min(ch - 1, int((py1 - pad) / max(0.01, scale))))
                    ox2 = max(ox1 + 1, min(cw, int((px2 - pad) / max(0.01, scale))))
                    oy2 = max(oy1 + 1, min(ch, int((py2 - pad) / max(0.01, scale))))
                    # Add tight margin (~6% w, ~12% h) so plate edges remain visible
                    mw = max(4, int((ox2 - ox1) * 0.06))
                    mh = max(3, int((oy2 - oy1) * 0.12))
                    mapped_box = [
                        max(0, ox1 - mw),
                        max(0, oy1 - mh),
                        min(cw, ox2 + mw),
                        min(ch, oy2 + mh),
                    ]
                except Exception:
                    mapped_box = None
            lines.append((cleaned, float(score), mapped_box))
        return lines

    def has_plate_candidate(self, image_bgr: np.ndarray) -> bool:
        """Fast pre-check returning True only when a rectangular plate-like vehicle region exists."""
        if image_bgr is None or image_bgr.size == 0:
            return False
        if self._detect_plate_boxes_yolo(image_bgr):
            return True
        if self._detect_plate_boxes_cv(image_bgr):
            return True
        return False

    def recognize_plate(
        self,
        image_bgr: np.ndarray,
        authorized_plates: Optional[set[str]] = None,
    ) -> PlateDetectionResult:
        """Detect license plate region and run PaddleOCR to extract normalized plate text."""
        if image_bgr is None or image_bgr.size == 0:
            return PlateDetectionResult(False, "", "", 0.0)

        h, w = image_bgr.shape[:2]
        boxes = self._detect_plate_boxes_yolo(image_bgr)
        if not boxes:
            boxes = self._detect_plate_boxes_cv(image_bgr)

        # Try top 2 localized contours + full ROI + lower-center 2x focus crop when needed
        candidate_regions: list[tuple[list[int], np.ndarray]] = []
        full_area = max(1, w * h)
        covers_most = False
        for box in boxes[:2]:
            x1, y1, x2, y2 = box
            box_area = max(1, (x2 - x1) * (y2 - y1))
            if box_area / full_area >= 0.45:
                covers_most = True
            crop = image_bgr[y1:y2, x1:x2]
            if crop.size > 0:
                candidate_regions.append((box, crop))
        if not candidate_regions or not covers_most:
            candidate_regions.append(([0, 0, w, h], image_bgr))
        if w >= 360 and h >= 200:
            zx1, zy1 = int(w * 0.12), int(h * 0.20)
            zx2, zy2 = int(w * 0.88), int(h * 0.94)
            zcrop = image_bgr[zy1:zy2, zx1:zx2]
            if zcrop.size > 0:
                candidate_regions.append(([zx1, zy1, zx2, zy2], zcrop))

        candidates: list[dict[str, Any]] = []
        best: Optional[dict[str, Any]] = None

        for idx, (box, crop) in enumerate(candidate_regions):
            ocr_lines = self._run_paddle_ocr(crop)
            # Run enhanced pass on top 2 regions if raw pass missed, scored low, or has 3D-ambiguous chars
            max_raw_score = max((float(s) for _, s, _ in ocr_lines), default=0.0)
            raw_joined = " ".join(t for t, _, _ in ocr_lines).upper()
            has_3d_ambiguous = any(ch in raw_joined for ch in ("H", "V", "W", "M"))
            if idx < 2 and (not ocr_lines or max_raw_score < 0.78 or (has_3d_ambiguous and max_raw_score < 0.92)):
                enhanced_crop = (
                    self._flatten_3d_shadow_and_glare(crop)
                    if (ocr_lines and has_3d_ambiguous)
                    else self._enhance_for_night_and_blur(crop, force_night=not ocr_lines)
                )
                enhanced_lines = self._run_paddle_ocr(enhanced_crop)
                if enhanced_lines:
                    max_enh_score = max((float(s) for _, s, _ in enhanced_lines), default=0.0)
                    if not ocr_lines or max_enh_score > max_raw_score:
                        ocr_lines = enhanced_lines
            if not ocr_lines:
                continue

            # Evaluate individual lines and concatenated multi-line text (for 2-line plates)
            combined_raw = " ".join(t for t, _, _ in ocr_lines)
            avg_conf = sum(s for _, s, _ in ocr_lines) / len(ocr_lines)
            merged_ocr_box: Optional[list[int]] = None
            valid_line_boxes = [b for _, _, b in ocr_lines if b is not None]
            if valid_line_boxes:
                merged_ocr_box = [
                    min(b[0] for b in valid_line_boxes),
                    min(b[1] for b in valid_line_boxes),
                    max(b[2] for b in valid_line_boxes),
                    max(b[3] for b in valid_line_boxes),
                ]
            line_options: list[tuple[str, float, Optional[list[int]]]] = list(ocr_lines)
            if len(ocr_lines) > 1:
                line_options.append((combined_raw, avg_conf, merged_ocr_box))

            bx_off, by_off = box[0], box[1]
            for raw_text, conf, local_box in line_options:
                norm = normalize_plate_text(raw_text)
                if len(norm) < 4:
                    continue

                # Also extract plate-shaped substrings (e.g. skip "IND" prefix if glued)
                extracted = _correct_indian_plate_slots(norm)
                if authorized_plates and extracted not in authorized_plates:
                    for auth_p in authorized_plates:
                        if auth_p in norm:
                            extracted = auth_p
                            break
                    else:
                        m = PLATE_PATTERN.search(extracted)
                        if m:
                            extracted = _correct_indian_plate_slots(m.group(0))
                        # Unique 1-char 3D visual-confusion check against registered plates (W/H/V/M, 0/O, etc.)
                        fuzzy_auth = _match_authorized_with_confusion(
                            extracted, authorized_plates, float(conf)
                        )
                        if fuzzy_auth:
                            extracted = fuzzy_auth

                resolved_box = (
                    [
                        bx_off + local_box[0],
                        by_off + local_box[1],
                        bx_off + local_box[2],
                        by_off + local_box[3],
                    ]
                    if local_box is not None
                    else box
                )
                entry = {
                    "plate_text": extracted,
                    "raw_text": raw_text,
                    "confidence": round(float(conf), 4),
                    "bbox": resolved_box,
                }
                candidates.append(entry)

                is_auth = bool(authorized_plates and extracted in authorized_plates)
                if best is None:
                    best = entry
                else:
                    best_is_auth = bool(
                        authorized_plates and best["plate_text"] in authorized_plates
                    )
                    if is_auth and not best_is_auth:
                        best = entry
                    elif is_auth == best_is_auth and entry["confidence"] > best["confidence"]:
                        best = entry

            # Stop early if we found a confident authorized plate match or high-confidence plate pattern
            if best and (
                (authorized_plates and best["plate_text"] in authorized_plates)
                or (best["confidence"] >= 0.75 and PLATE_PATTERN.search(best["plate_text"]))
            ):
                break

        if not best:
            return PlateDetectionResult(False, "", "", 0.0, candidates=candidates)

        return PlateDetectionResult(
            detected=True,
            plate_text=best["plate_text"],
            raw_text=best["raw_text"],
            confidence=best["confidence"],
            bbox=best["bbox"],
            candidates=candidates,
        )


plate_recognizer = PlateRecognizer()
