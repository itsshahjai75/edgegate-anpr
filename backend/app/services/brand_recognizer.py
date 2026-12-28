"""Automatic Vehicle Brand/Make & Logo AI Classifier (ONNX + Grille Emblem + Badge OCR + Fleet Map)."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

import cv2
import numpy as np

from app.config import BASE_DIR


logger = logging.getLogger(__name__)

BRAND_ONNX_PATH = BASE_DIR / "models" / "vehicle_brand.onnx"
BRAND_LABELS_PATH = BASE_DIR / "models" / "vehicle_brand_labels.json"

CANONICAL_VEHICLE_BRANDS = (
    "Maruti Suzuki",
    "Tata",
    "Hyundai",
    "Mahindra",
    "Kia",
    "Toyota",
    "Honda",
    "BMW",
    "Mercedes-Benz",
    "Audi",
    "MG",
    "Skoda",
    "Volkswagen",
    "Renault",
    "Nissan",
    "Ford",
    "Jeep",
    "BYD",
    "Volvo",
    "Hero",
    "Bajaj",
    "TVS",
    "Royal Enfield",
)

# Direct brand keywords -> canonical manufacturer name
_BRAND_KEYWORDS: list[tuple[str, str]] = [
    ("MARUTI", "Maruti Suzuki"),
    ("SUZUKI", "Maruti Suzuki"),
    ("NEXA", "Maruti Suzuki"),
    ("TATA", "Tata"),
    ("HYUNDAI", "Hyundai"),
    ("MAHINDRA", "Mahindra"),
    ("KIA", "Kia"),
    ("TOYOTA", "Toyota"),
    ("HONDA", "Honda"),
    ("BMW", "BMW"),
    ("MERCEDES", "Mercedes-Benz"),
    ("BENZ", "Mercedes-Benz"),
    ("AUDI", "Audi"),
    ("MORRIS GARAGES", "MG"),
    ("SKODA", "Skoda"),
    ("VOLKSWAGEN", "Volkswagen"),
    ("RENAULT", "Renault"),
    ("NISSAN", "Nissan"),
    ("FORD", "Ford"),
    ("JEEP", "Jeep"),
    ("VOLVO", "Volvo"),
    ("ROYAL ENFIELD", "Royal Enfield"),
    ("BAJAJ", "Bajaj"),
    ("HERO", "Hero"),
    ("TVS", "TVS"),
]

# Model badges / wordmarks commonly embossed on grilles or bootlids -> (Brand, Display Model)
_MODEL_TO_BRAND: dict[str, tuple[str, str]] = {
    "SWIFT": ("Maruti Suzuki", "Swift"),
    "BALENO": ("Maruti Suzuki", "Baleno"),
    "BREZZA": ("Maruti Suzuki", "Brezza"),
    "ERTIGA": ("Maruti Suzuki", "Ertiga"),
    "WAGONR": ("Maruti Suzuki", "WagonR"),
    "DZIRE": ("Maruti Suzuki", "Dzire"),
    "FRONX": ("Maruti Suzuki", "Fronx"),
    "IGNIS": ("Maruti Suzuki", "Ignis"),
    "CELERIO": ("Maruti Suzuki", "Celerio"),
    "CIAZ": ("Maruti Suzuki", "Ciaz"),
    "ALTO": ("Maruti Suzuki", "Alto"),
    "EECO": ("Maruti Suzuki", "Eeco"),
    "XL6": ("Maruti Suzuki", "XL6"),
    "INVICTO": ("Maruti Suzuki", "Invicto"),
    "JIMNY": ("Maruti Suzuki", "Jimny"),
    "NEXON": ("Tata", "Nexon"),
    "HARRIER": ("Tata", "Harrier"),
    "SAFARI": ("Tata", "Safari"),
    "PUNCH": ("Tata", "Punch"),
    "ALTROZ": ("Tata", "Altroz"),
    "TIAGO": ("Tata", "Tiago"),
    "TIGOR": ("Tata", "Tigor"),
    "CURVV": ("Tata", "Curvv"),
    "CRETA": ("Hyundai", "Creta"),
    "VENUE": ("Hyundai", "Venue"),
    "VERNA": ("Hyundai", "Verna"),
    "ALCAZAR": ("Hyundai", "Alcazar"),
    "EXTER": ("Hyundai", "Exter"),
    "AURA": ("Hyundai", "Aura"),
    "TUCSON": ("Hyundai", "Tucson"),
    "THAR": ("Mahindra", "Thar"),
    "SCORPIO": ("Mahindra", "Scorpio"),
    "XUV700": ("Mahindra", "XUV700"),
    "XUV300": ("Mahindra", "XUV300"),
    "XUV3XO": ("Mahindra", "XUV 3XO"),
    "BOLERO": ("Mahindra", "Bolero"),
    "SELTOS": ("Kia", "Seltos"),
    "SONET": ("Kia", "Sonet"),
    "CARENS": ("Kia", "Carens"),
    "FORTUNER": ("Toyota", "Fortuner"),
    "INNOVA": ("Toyota", "Innova"),
    "HYCROSS": ("Toyota", "Innova Hycross"),
    "HYRYDER": ("Toyota", "Hyryder"),
    "GLANZA": ("Toyota", "Glanza"),
    "CAMRY": ("Toyota", "Camry"),
    "CITY": ("Honda", "City"),
    "AMAZE": ("Honda", "Amaze"),
    "ELEVATE": ("Honda", "Elevate"),
    "HECTOR": ("MG", "Hector"),
    "ASTOR": ("MG", "Astor"),
    "COMET": ("MG", "Comet"),
    "WINDSOR": ("MG", "Windsor"),
    "SLAVIA": ("Skoda", "Slavia"),
    "KUSHAQ": ("Skoda", "Kushaq"),
    "OCTAVIA": ("Skoda", "Octavia"),
    "KODIAQ": ("Skoda", "Kodiaq"),
    "VIRTUS": ("Volkswagen", "Virtus"),
    "TAIGUN": ("Volkswagen", "Taigun"),
    "POLO": ("Volkswagen", "Polo"),
    "KWID": ("Renault", "Kwid"),
    "KIGER": ("Renault", "Kiger"),
    "TRIBER": ("Renault", "Triber"),
    "MAGNITE": ("Nissan", "Magnite"),
    "ECOSPORT": ("Ford", "EcoSport"),
    "ENDEAVOUR": ("Ford", "Endeavour"),
    "COMPASS": ("Jeep", "Compass"),
    "ATTO3": ("BYD", "Atto 3"),
    "ACTIVA": ("Honda", "Activa"),
    "JUPITER": ("TVS", "Jupiter"),
    "APACHE": ("TVS", "Apache"),
    "PULSAR": ("Bajaj", "Pulsar"),
    "CHETAK": ("Bajaj", "Chetak"),
    "SPLENDOR": ("Hero", "Splendor"),
    "CLASSIC": ("Royal Enfield", "Classic"),
    "BULLET": ("Royal Enfield", "Bullet"),
    "HIMALAYAN": ("Royal Enfield", "Himalayan"),
}

_SHORT_BRAND_TOKENS = {"MG", "VW", "BYD", "BMW", "KIA", "TVS", "I20", "I10"}


@dataclass
class BrandDetectionResult:
    brand: str
    model: Optional[str]
    confidence: float
    source: str  # ONNX_LOGO | BADGE_OCR | EMBLEM_CV | COMPANY_LOGO | REGISTERED | UNKNOWN


def normalize_vehicle_brand_label(raw: Optional[str]) -> Optional[str]:
    """Normalize a free-text vehicle make/brand or model string into canonical manufacturer name."""
    val = str(raw or "").strip()
    if not val:
        return None
    upper = re.sub(r"[^A-Z0-9\s\-]", " ", val.upper())
    collapsed = re.sub(r"\s+", " ", upper).strip()

    for kw, brand in _BRAND_KEYWORDS:
        if kw in collapsed:
            return brand

    tokens = set(collapsed.split())
    if "VW" in tokens:
        return "Volkswagen"
    if "MG" in tokens:
        return "MG"
    if "BYD" in tokens:
        return "BYD"

    for tok in tokens:
        clean_tok = tok.replace("-", "")
        if clean_tok in _MODEL_TO_BRAND:
            return _MODEL_TO_BRAND[clean_tok][0]
    return None


def _match_text_to_brand_model(text: str) -> tuple[Optional[str], Optional[str]]:
    """Extract canonical brand + optional model from grille/tailgate OCR text."""
    if not text:
        return None, None
    upper = re.sub(r"[^A-Z0-9\s]", " ", text.upper())
    collapsed = re.sub(r"\s+", " ", upper).strip()
    if not collapsed:
        return None, None

    for kw, brand in _BRAND_KEYWORDS:
        if kw in collapsed:
            # Also check if a model token exists alongside the brand keyword
            for tok in collapsed.split():
                if tok in _MODEL_TO_BRAND and _MODEL_TO_BRAND[tok][0] == brand:
                    return brand, _MODEL_TO_BRAND[tok][1]
            return brand, None

    for tok in collapsed.split():
        if tok in _SHORT_BRAND_TOKENS:
            if tok == "VW":
                return "Volkswagen", None
            if tok in ("I20", "I10"):
                return "Hyundai", tok.lower()
            if tok in ("BMW", "KIA", "MG", "BYD", "TVS"):
                return tok if tok != "KIA" else "Kia", None
        if tok in _MODEL_TO_BRAND:
            return _MODEL_TO_BRAND[tok]
    return None, None


class VehicleBrandRecognizer:
    """Automatic offline AI classifier for car/bike manufacturer & emblem logos."""

    def __init__(self) -> None:
        self._ort_session = None
        self._ort_input_name: Optional[str] = None
        self._labels: list[str] = list(CANONICAL_VEHICLE_BRANDS)
        self._load_optional_onnx()

    def _load_optional_onnx(self) -> None:
        if BRAND_LABELS_PATH.is_file():
            try:
                loaded = json.loads(BRAND_LABELS_PATH.read_text(encoding="utf-8"))
                if isinstance(loaded, list) and loaded:
                    self._labels = [str(x) for x in loaded]
            except Exception:
                pass
        if BRAND_ONNX_PATH.is_file():
            try:
                import onnxruntime as ort

                self._ort_session = ort.InferenceSession(
                    str(BRAND_ONNX_PATH),
                    providers=["CPUExecutionProvider"],
                )
                self._ort_input_name = self._ort_session.get_inputs()[0].name
                logger.info("Loaded Vehicle Brand/Logo ONNX model from %s", BRAND_ONNX_PATH)
            except Exception as exc:
                logger.warning("Failed to load vehicle_brand.onnx: %s", exc)
                self._ort_session = None

    @staticmethod
    def _extract_grille_emblem_crop(
        frame_bgr: np.ndarray, full_bbox: Optional[list[int]]
    ) -> Optional[np.ndarray]:
        """Crop the front grille / bonnet / tailgate emblem zone right above the detected license plate."""
        if frame_bgr is None or frame_bgr.size == 0 or not full_bbox or len(full_bbox) != 4:
            return None
        fh, fw = frame_bgr.shape[:2]
        x1, y1, x2, y2 = [int(v) for v in full_bbox]
        pw = max(24, x2 - x1)
        ph = max(12, y2 - y1)
        # Skip synthetic full-frame plate cards where there is no bumper/grille above
        if pw >= fw * 0.72 and ph >= fh * 0.55:
            return None
        gx1 = max(0, x1 - int(pw * 0.65))
        gx2 = min(fw, x2 + int(pw * 0.65))
        gy1 = max(0, y1 - int(ph * 2.8))
        gy2 = max(gy1 + 1, min(fh, y1 + int(ph * 0.15)))
        crop = frame_bgr[gy1:gy2, gx1:gx2]
        if crop.size == 0 or crop.shape[0] < 18 or crop.shape[1] < 40:
            return None
        return crop

    def _classify_onnx(self, crop_bgr: np.ndarray) -> Optional[BrandDetectionResult]:
        if self._ort_session is None or self._ort_input_name is None:
            return None
        rgb = cv2.cvtColor(cv2.resize(crop_bgr, (224, 224)), cv2.COLOR_BGR2RGB)
        arr = rgb.astype(np.float32) / 255.0
        mean = np.array([0.485, 0.456, 0.406], dtype=np.float32)
        std = np.array([0.229, 0.224, 0.225], dtype=np.float32)
        tensor = np.transpose((arr - mean) / std, (2, 0, 1))[None, ...]
        logits = self._ort_session.run(None, {self._ort_input_name: tensor})[0].reshape(-1)
        if logits.size == 0:
            return None
        exp = np.exp(logits - np.max(logits))
        probs = exp / (np.sum(exp) + 1e-8)
        top_idx = int(np.argmax(probs))
        conf = float(probs[top_idx])
        if conf < 0.55 or top_idx >= len(self._labels):
            return None
        raw_label = self._labels[top_idx]
        brand = normalize_vehicle_brand_label(raw_label) or raw_label
        return BrandDetectionResult(brand=brand, model=None, confidence=round(conf, 4), source="ONNX_LOGO")

    @staticmethod
    def _detect_iconic_emblem_cv(emblem_crop: np.ndarray) -> Optional[BrandDetectionResult]:
        """Conservative visual emblem detector for distinctive grille roundels (BMW blue/white, Audi rings)."""
        ch, cw = emblem_crop.shape[:2]
        if ch < 24 or cw < 48:
            return None
        # Focus on centered emblem square directly above plate center
        cx1 = max(0, int(cw * 0.30))
        cx2 = min(cw, int(cw * 0.70))
        cy1 = max(0, int(ch * 0.15))
        cy2 = min(ch, ch)
        patch = emblem_crop[cy1:cy2, cx1:cx2]
        if patch.size == 0:
            return None

        hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
        gray = cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY)
        if float(np.std(gray)) < 18.0:
            return None

        # Detect circular emblem + BMW blue-and-white inner quadrant signature
        circles = cv2.HoughCircles(
            cv2.GaussianBlur(gray, (5, 5), 0),
            cv2.HOUGH_GRADIENT,
            dp=1.2,
            minDist=max(12, patch.shape[0] // 2),
            param1=100,
            param2=24,
            minRadius=max(6, patch.shape[0] // 8),
            maxRadius=max(12, int(patch.shape[0] * 0.45)),
        )
        if circles is not None:
            pts = np.round(circles[0, :]).astype(int)
            for (cx, cy, r) in pts[:2]:
                y_a, y_b = max(0, cy - r), min(patch.shape[0], cy + r)
                x_a, x_b = max(0, cx - r), min(patch.shape[1], cx + r)
                ring_hsv = hsv[y_a:y_b, x_a:x_b]
                if ring_hsv.size == 0:
                    continue
                blue_mask = cv2.inRange(ring_hsv, (95, 70, 50), (132, 255, 255))
                white_mask = cv2.inRange(ring_hsv, (0, 0, 185), (180, 55, 255))
                blue_ratio = float(np.count_nonzero(blue_mask)) / float(blue_mask.size)
                white_ratio = float(np.count_nonzero(white_mask)) / float(white_mask.size)
                if 0.14 <= blue_ratio <= 0.48 and 0.14 <= white_ratio <= 0.55:
                    return BrandDetectionResult(brand="BMW", model=None, confidence=0.72, source="EMBLEM_CV")
        return None

    def detect_brand(
        self,
        frame_bgr: np.ndarray,
        full_bbox: Optional[list[int]] = None,
        *,
        ocr_candidates: Optional[list[dict[str, Any]]] = None,
        registered_brand: Optional[str] = None,
        registered_model: Optional[str] = None,
        logo_company_name: Optional[str] = None,
        plate_text: Optional[str] = None,
        allow_badge_ocr: bool = True,
    ) -> BrandDetectionResult:
        """Auto-detect car/vehicle brand & model from ONNX logo classifier, grille OCR, uploaded logo, or fleet metadata."""
        # 1. Check any non-plate wordmarks already read in OCR candidates (skip the actual license plate string)
        for cand in ocr_candidates or []:
            if plate_text and str(cand.get("plate_text") or "") == plate_text:
                continue
            raw = str(cand.get("raw_text") or "")
            if plate_text and re.sub(r"[^A-Z0-9]", "", raw.upper()) == plate_text:
                continue
            c_brand, c_model = _match_text_to_brand_model(raw)
            if c_brand:
                return BrandDetectionResult(
                    brand=c_brand,
                    model=c_model or registered_model,
                    confidence=min(0.95, float(cand.get("confidence") or 0.78)),
                    source="BADGE_OCR",
                )

        emblem_crop = self._extract_grille_emblem_crop(frame_bgr, full_bbox)
        if emblem_crop is not None:
            # 2. Optional dedicated ONNX vehicle logo/make classifier
            onnx_res = self._classify_onnx(emblem_crop)
            if onnx_res is not None:
                return onnx_res

            # 3. Grille emblem/wordmark OCR when texture is sharp enough (catches TATA / KIA / MAHINDRA / SUZUKI / SKODA / BMW / MERCEDES etc.)
            if allow_badge_ocr:
                g_gray = cv2.cvtColor(emblem_crop, cv2.COLOR_BGR2GRAY)
                if float(cv2.Laplacian(g_gray, cv2.CV_32F).var()) >= 45.0:
                    try:
                        from app.services.plate_recognizer import plate_recognizer

                        if plate_recognizer.is_ready:
                            eh, ew = emblem_crop.shape[:2]
                            probe = (
                                cv2.resize(
                                    emblem_crop,
                                    (320, max(1, int(eh * 320.0 / ew))),
                                    interpolation=cv2.INTER_AREA,
                                )
                                if ew > 320
                                else emblem_crop
                            )
                            lines = plate_recognizer._run_paddle_ocr(probe)
                            for txt, score, _ in lines:
                                if plate_text and txt.replace(" ", "").upper() == plate_text:
                                    continue
                                b_match, m_match = _match_text_to_brand_model(txt)
                                if b_match and score >= 0.45:
                                    return BrandDetectionResult(
                                        brand=b_match,
                                        model=m_match or registered_model,
                                        confidence=round(float(score), 4),
                                        source="BADGE_OCR",
                                    )
                    except Exception:
                        pass

            # 4. Conservative geometric emblem signature check
            cv_res = self._detect_iconic_emblem_cv(emblem_crop)
            if cv_res is not None:
                return cv_res

        # 5. Uploaded windshield/logo match mapped to a known auto brand
        if logo_company_name:
            mapped_logo = normalize_vehicle_brand_label(logo_company_name)
            if mapped_logo:
                return BrandDetectionResult(
                    brand=mapped_logo,
                    model=registered_model,
                    confidence=0.80,
                    source="COMPANY_LOGO",
                )

        # 6. Registered vehicle metadata fallback (if member uploaded make/model in Fleet/Excel)
        if registered_brand:
            norm_reg = normalize_vehicle_brand_label(registered_brand) or registered_brand.strip()
            if norm_reg:
                return BrandDetectionResult(
                    brand=norm_reg,
                    model=registered_model,
                    confidence=1.0,
                    source="REGISTERED",
                )

        return BrandDetectionResult(
            brand="Unknown",
            model=registered_model,
            confidence=0.0,
            source="UNKNOWN",
        )


brand_recognizer = VehicleBrandRecognizer()
