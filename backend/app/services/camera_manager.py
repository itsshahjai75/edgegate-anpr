"""Resilient background RTSP/Webcam/File camera manager with 15-min health monitor & service pause."""

from __future__ import annotations

import gc
import json
import logging
import os
import re
import socket
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Optional
from urllib.parse import quote, unquote

import cv2
import numpy as np

os.environ.setdefault(
    "OPENCV_FFMPEG_CAPTURE_OPTIONS",
    "rtsp_transport;tcp|stimeout;5000000|rw_timeout;5000000|fflags;nobuffer|flags;low_delay|reorder_queue_size;0|max_delay;0",
)

from app.config import BASE_DIR
from app.database import SessionLocal
from app.models import Camera, SystemSetting
from app.services.motion_detector import ROIMotionDetector, crop_normalized_roi
from app.services.scan_processor import scan_processor
from app.services.service_control import is_service_enabled
from app.services.trace_logger import trace_logger
from app.services.ws_hub import iso_utc_now, ws_hub


logger = logging.getLogger(__name__)

DEFAULT_HEALTH_CHECK_INTERVAL_SECONDS = 15 * 60  # 15 minutes


def _snapshot_camera(cam: Camera) -> SimpleNamespace:
    """Copy Camera scalar fields inside an active DB session to avoid DetachedInstanceError across threads."""
    return SimpleNamespace(
        id=int(cam.id),
        name=str(cam.name or f"Camera-{cam.id}"),
        source_url=str(cam.source_url or ""),
        gate_name=str(cam.gate_name or "Main Gate"),
        camera_type=str(getattr(cam, "camera_type", None) or "ENTRY"),
        speed_profile=str(getattr(cam, "speed_profile", None) or "HIGH_SPEED_25KMH"),
        stream_mode=str(getattr(cam, "stream_mode", None) or "AUTO_BEST"),
        windshield_enabled=bool(getattr(cam, "windshield_enabled", False)),
        is_active=bool(cam.is_active),
        plate_roi_json=str(cam.plate_roi_json or '{"x": 0.1, "y": 0.5, "w": 0.8, "h": 0.4}'),
        windshield_roi_json=str(cam.windshield_roi_json or '{"x": 0.2, "y": 0.1, "w": 0.6, "h": 0.35}'),
        plate_confidence_threshold=float(cam.plate_confidence_threshold or 0.50),
        logo_confidence_threshold=float(cam.logo_confidence_threshold or 0.72),
        cooldown_seconds=int(cam.cooldown_seconds or 5),
        barrier_driver=str(cam.barrier_driver or "NONE"),
        barrier_config_json=str(cam.barrier_config_json or "{}"),
    )


def _sanitize_stream_url(url: str) -> str:
    """Safely percent-encode special characters (e.g. '@' in passwords like Infra@312 -> Infra%40312) strictly on backend."""
    if "://" not in url:
        return url
    scheme, rest = url.split("://", 1)
    if scheme.lower() not in ("rtsp", "rtsps", "http", "https"):
        return url
    slash_idx = rest.find("/")
    authority = rest if slash_idx == -1 else rest[:slash_idx]
    tail = "" if slash_idx == -1 else rest[slash_idx:]
    if "@" not in authority:
        return url
    userinfo, hostpart = authority.rsplit("@", 1)
    if ":" in userinfo:
        user, pwd = userinfo.split(":", 1)
        raw_user = unquote(user) if "%" in user else user
        raw_pwd = unquote(pwd) if "%" in pwd else pwd
        safe_user = quote(raw_user, safe="-._~")
        safe_pwd = quote(raw_pwd, safe="-._~!$'*+,")
        return f"{scheme}://{safe_user}:{safe_pwd}@{hostpart}{tail}"
    raw_user = unquote(userinfo) if "%" in userinfo else userinfo
    return f"{scheme}://{quote(raw_user, safe='-._~')}@{hostpart}{tail}"


def resolve_capture_source(source_url: str) -> tuple[str | int, bool]:
    """Parse rtsp://, webcam://0, or file://... into an OpenCV VideoCapture source."""
    url = source_url.strip()
    if url.startswith("webcam://"):
        idx_str = url[len("webcam://") :].strip() or "0"
        return int(idx_str), False
    if url.startswith("file://"):
        raw_path = url[len("file://") :].strip()
        p = Path(raw_path)
        if not p.is_absolute():
            candidate_root = (BASE_DIR.parent / raw_path).resolve()
            candidate_backend = (BASE_DIR / raw_path).resolve()
            p = candidate_root if candidate_root.exists() else candidate_backend
        return str(p), True
    return _sanitize_stream_url(url), False


def _is_network_tcp_reachable(url: str, timeout: float = 1.2) -> bool:
    """Fast TCP reachability pre-check so offline RTSP/HTTP cameras fail in <1.2s instead of 30s FFmpeg wait."""
    try:
        from urllib.parse import urlsplit

        parsed = urlsplit(url)
        host = parsed.hostname
        if not host:
            return True
        port = parsed.port or (554 if parsed.scheme.lower() in ("rtsp", "rtsps") else 80)
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(timeout)
            return s.connect_ex((host, int(port))) == 0
    except Exception:
        return True


def open_video_capture(source: str | int, is_file: bool = False) -> cv2.VideoCapture:
    """Open OpenCV VideoCapture with fast TCP pre-check and real MSEC open/read timeouts."""
    is_network = (
        not is_file
        and not isinstance(source, int)
        and str(source).lower().startswith(("rtsp://", "rtsps://", "http://", "https://"))
    )
    if is_network and not _is_network_tcp_reachable(str(source), timeout=1.2):
        return cv2.VideoCapture()

    timeout_props: list[int] = []
    open_prop = getattr(cv2, "CAP_PROP_OPEN_TIMEOUT_MSEC", None) or getattr(cv2, "CAP_PROP_OPEN_TIMEOUT_MSECS", None)
    read_prop = getattr(cv2, "CAP_PROP_READ_TIMEOUT_MSEC", None) or getattr(cv2, "CAP_PROP_READ_TIMEOUT_MSECS", None)
    if open_prop is not None:
        timeout_props.extend([open_prop, 4500])
    if read_prop is not None:
        timeout_props.extend([read_prop, 4500])

    cap = None
    if is_network and timeout_props:
        try:
            cap = cv2.VideoCapture(source, cv2.CAP_FFMPEG, timeout_props)
        except Exception:
            cap = None
    if cap is None:
        cap = cv2.VideoCapture(source, cv2.CAP_FFMPEG) if is_network else cv2.VideoCapture(source)
        for p_id, p_val in (
            (open_prop, 4500),
            (read_prop, 4500),
        ):
            if p_id is not None:
                try:
                    cap.set(p_id, p_val)
                except Exception:
                    pass
    try:
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
    except Exception:
        pass
    return cap


def derive_stream_candidates(source_url: str, stream_mode: str = "AUTO_BEST") -> list[str]:
    """Return ordered RTSP/source URL candidates according to stream_mode (AUTO_BEST, MAIN_STREAM, SUB_STREAM).

    Allows upgrading to Main Stream when Sub-Stream is blurry, while gracefully falling back to
    Sub-Stream if Main Stream is unavailable or held exclusively by another vendor's server.
    """
    raw = source_url.strip()
    mode = (stream_mode or "AUTO_BEST").strip().upper()
    lower = raw.lower()
    if not lower.startswith(("rtsp://", "rtsps://")):
        return [raw]

    main_url: Optional[str] = None
    sub_url: Optional[str] = None

    # Dahua / CP Plus: subtype=0 (Main) / subtype=1 (Sub)
    if re.search(r"subtype=\d+", raw, flags=re.IGNORECASE):
        main_url = re.sub(r"subtype=\d+", "subtype=0", raw, flags=re.IGNORECASE)
        sub_url = re.sub(r"subtype=\d+", "subtype=1", raw, flags=re.IGNORECASE)
    # Hikvision: Streaming/Channels/<ch>01 (Main) / <ch>02 (Sub)
    elif re.search(r"(Streaming/Channels/\d+)0[12]", raw, flags=re.IGNORECASE):
        main_url = re.sub(r"(Streaming/Channels/\d+)0[12]", r"\g<1>01", raw, flags=re.IGNORECASE)
        sub_url = re.sub(r"(Streaming/Channels/\d+)0[12]", r"\g<1>02", raw, flags=re.IGNORECASE)

    if not main_url or not sub_url or main_url == sub_url:
        return [raw]

    if mode == "MAIN_STREAM":
        return [main_url, sub_url]
    if mode == "SUB_STREAM":
        return [sub_url, main_url]
    # AUTO_BEST: prefer Main Stream for sharp day/night OCR; fall back to Sub-Stream if busy/unavailable
    return [main_url, sub_url]


class CameraWorker:
    """Dedicated high-speed capture + decoupled async AI worker thread for a single camera."""

    def __init__(self, camera_id: int) -> None:
        self.camera_id = camera_id
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._frame_lock = threading.Lock()
        self._latest_frame: Optional[np.ndarray] = None
        self._frame_seq: int = 0
        self._jpeg_cache_seq: int = -1
        self._jpeg_cache_overlay: Optional[bytes] = None
        self._jpeg_cache_plain: Optional[bytes] = None
        self._frame_ring: deque[tuple[float, np.ndarray]] = deque(maxlen=5)
        self._last_ring_mono: float = 0.0
        self._scan_executor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix=f"cam-scan-{camera_id}"
        )
        self._scan_busy = threading.Event()
        self._scan_busy_since: float = 0.0
        self._status: str = "OFFLINE"
        self._fps: float = 0.0
        self._resolution: str = ""
        self._last_error: Optional[str] = None
        self._last_frame_at: Optional[str] = None
        self._last_frame_mono: float = 0.0
        self._last_response_ms: float = 0.0
        self._response_samples: deque[float] = deque(maxlen=30)
        self._accuracy_samples: deque[float] = deque(maxlen=30)
        self._scans_count: int = 0
        self._motion_count: int = 0
        self._ocr_attempt_count: int = 0
        self._skipped_count: int = 0
        self._cooldown_count: int = 0
        self._reconnect_count: int = 0
        self._last_skip_reason: Optional[str] = None
        self._last_scan_at: Optional[str] = None
        self._last_scan_status: Optional[str] = None
        self._last_scan_error: Optional[str] = None
        self._last_diag_log_mono: float = 0.0
        self._last_sensor_open: bool = False
        self._last_sensor_poll: float = 0.0
        self._has_company_logos: bool = False
        self._motion_detector = ROIMotionDetector()
        self._active_burst_until: float = 0.0
        self._consecutive_fail_count: int = 0
        self._source_url: str = ""
        self._last_status_log_mono: float = 0.0
        self._last_heartbeat_scan_mono: float = 0.0

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run_loop,
            name=f"camera-worker-{self.camera_id}",
            daemon=True,
        )
        self._thread.start()

    def _clear_buffers(self) -> None:
        """Release cached frame & JPEG memory immediately when camera pauses/stops."""
        with self._frame_lock:
            self._latest_frame = None
            self._frame_ring.clear()
            self._jpeg_cache_overlay = None
            self._jpeg_cache_plain = None
            self._jpeg_cache_seq = -1
        self._motion_detector.reset(self.camera_id)

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=3.0)
            self._thread = None
        self._scan_executor.shutdown(wait=False, cancel_futures=True)
        self._clear_buffers()
        self._set_status("PAUSED")

    def _reset_scan_executor(self) -> None:
        """Replace a wedged scan executor without permanently disabling the camera."""
        try:
            self._scan_executor.shutdown(wait=False, cancel_futures=True)
        except Exception:
            pass
        self._scan_executor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix=f"cam-scan-{self.camera_id}"
        )
        self._scan_busy.clear()
        self._scan_busy_since = 0.0

    def _compute_connectivity(self) -> tuple[str, bool]:
        if self._status in ("OFFLINE", "RECONNECTING", "ERROR"):
            return "OFFLINE", True
        if self._status in ("PAUSED", "SERVICE_PAUSED"):
            return "PAUSED", False
        age = time.monotonic() - self._last_frame_mono if self._last_frame_mono else 999.0
        if age > 4.0:
            return "POOR", True
        if self._fps >= 12.0 and age < 1.2:
            return "STRONG", False
        if self._fps >= 4.0 and age < 2.5:
            return "GOOD", False
        return "POOR", True

    def _set_status(self, status: str, error: Optional[str] = None) -> None:
        changed = (status != self._status) or (error != self._last_error)
        prev_status = self._status
        self._status = status
        self._last_error = error
        if changed:
            now_m = time.monotonic()
            # Rate-limit repetitive reconnect chatter; log transitions or errors at most once per 15 min
            is_important = (
                status in ("OFFLINE", "ERROR", "PAUSED", "SERVICE_PAUSED")
                or (status == "ONLINE" and prev_status in ("OFFLINE", "ERROR", "PAUSED", "SERVICE_PAUSED"))
                or (now_m - self._last_status_log_mono >= 900.0)
            )
            if is_important:
                self._last_status_log_mono = now_m
                trace_logger.log(
                    "CAMERA",
                    f"Cam#{self.camera_id} status={status} fps={round(self._fps, 1)} "
                    f"res={self._resolution or 'unknown'}" + (f" error={error}" if error else ""),
                    level="WARN" if error else "INFO",
                )
            ws_hub.broadcast_threadsafe(
                "camera_status",
                self.get_status(),
            )

    def get_status(self) -> dict[str, Any]:
        connectivity, issue_alert = self._compute_connectivity()
        avg_ms = (
            round(sum(self._response_samples) / len(self._response_samples), 1)
            if self._response_samples
            else 0.0
        )
        avg_acc = (
            round(sum(self._accuracy_samples) / len(self._accuracy_samples), 4)
            if self._accuracy_samples
            else 0.0
        )
        return {
            "camera_id": self.camera_id,
            "status": self._status,
            "connectivity": connectivity,
            "issue_alert": issue_alert,
            "fps": round(self._fps, 1),
            "resolution": self._resolution,
            "last_error": self._last_error,
            "error": self._last_error,
            "last_frame_at": self._last_frame_at,
            "last_response_ms": round(self._last_response_ms, 1),
            "avg_response_ms": avg_ms,
            "avg_accuracy": avg_acc,
            "scans_count": self._scans_count,
            "motion_count": self._motion_count,
            "ocr_attempt_count": self._ocr_attempt_count,
            "skipped_count": self._skipped_count,
            "cooldown_count": self._cooldown_count,
            "reconnect_count": self._reconnect_count,
            "last_skip_reason": self._last_skip_reason,
            "last_scan_at": self._last_scan_at,
            "last_scan_status": self._last_scan_status,
            "last_scan_error": self._last_scan_error,
        }

    def _pick_approach_frame(self, target_mono: float) -> Optional[np.ndarray]:
        with self._frame_lock:
            ring = list(self._frame_ring)
        if not ring:
            return None
        # Choose frame ~0.25s-0.35s earlier for 3-angle capture
        desired = target_mono - 0.30
        best_frame = ring[0][1]
        best_diff = abs(ring[0][0] - desired)
        for ts, frm in ring:
            diff = abs(ts - desired)
            if diff < best_diff:
                best_diff = diff
                best_frame = frm
        return best_frame.copy()

    def _pick_best_approach_frame(
        self, fallback_frame: np.ndarray, plate_roi: dict[str, Any], trigger_mono: float
    ) -> np.ndarray:
        """Wait briefly for moving car (20-25km/h) to center inside ROI, then pick sharpest frame."""
        self._stop_event.wait(0.22)
        with self._frame_lock:
            candidates = [frm.copy() for ts, frm in self._frame_ring if ts >= trigger_mono - 0.05]
        if not candidates:
            return fallback_frame
        best_frame = candidates[-1]
        best_score = -1.0
        for frm in candidates[-5:]:
            crop = crop_normalized_roi(frm, plate_roi)
            score = ROIMotionDetector.compute_vehicle_focus_score(crop)
            if score > best_score:
                best_score = score
                best_frame = frm
        return best_frame

    def _run_async_scan(
        self,
        trigger_frame: np.ndarray,
        cam_snapshot: Camera,
        trigger_mono: float,
        source_label: str = "ROI_MOTION_TRIGGER",
    ) -> None:
        try:
            self._ocr_attempt_count += 1
            plate_roi = json.loads(cam_snapshot.plate_roi_json)
            peak_frame = (
                trigger_frame
                if source_label == "HEARTBEAT_SCAN"
                else self._pick_best_approach_frame(trigger_frame, plate_roi, trigger_mono)
            )
            result = scan_processor.process_frame(
                peak_frame,
                cam_snapshot,
                apply_rois=True,
                bypass_cooldown=False,
                source_label=source_label,
            )
            # 2-frame fallback: if peak_frame missed/blurred, retry trigger_frame once (big boost at 20-25 km/h)
            if (
                result
                and result.get("skipped_non_vehicle")
                and source_label != "HEARTBEAT_SCAN"
                and peak_frame is not trigger_frame
            ):
                retry_res = scan_processor.process_frame(
                    trigger_frame,
                    cam_snapshot,
                    apply_rois=True,
                    bypass_cooldown=False,
                    source_label=source_label,
                )
                if retry_res and not retry_res.get("skipped_non_vehicle"):
                    result = retry_res

            if result and result.get("cooldown_blocked"):
                self._cooldown_count += 1
                self._last_scan_status = "COOLDOWN"
            elif result and result.get("skipped_non_vehicle"):
                self._skipped_count += 1
                self._last_scan_status = "IGNORED_NON_VEHICLE"
                self._last_scan_error = None
                self._last_skip_reason = str(
                    result.get("skip_reason") or "no_plausible_plate_or_low_conf"
                )
                # Rate-limited diagnostic log (at most once per 30s per camera) so 48h audits always have proof
                now_m = time.monotonic()
                if now_m - self._last_diag_log_mono >= 30.0:
                    self._last_diag_log_mono = now_m
                    trace_logger.log(
                        "CAM_SKIP",
                        f"Cam#{self.camera_id} skipped ({source_label}): {self._last_skip_reason} "
                        f"[totals: motion={self._motion_count} ocr={self._ocr_attempt_count} "
                        f"logged={self._scans_count} skipped={self._skipped_count} "
                        f"cooldown={self._cooldown_count} reconnects={self._reconnect_count}]",
                        level="INFO",
                    )
                # Vehicle tracked in ROI but frame was blurred/entering -> allow quick retry (~2.0s instead of 12s)
                self._last_heartbeat_scan_mono = max(0.0, time.monotonic() - 10.0)
            if (
                result
                and not result.get("cooldown_blocked")
                and not result.get("service_paused")
                and not result.get("skipped_non_vehicle")
            ):
                resp_ms = float(result.get("response_time_ms") or 0.0)
                conf = float(result.get("confidence") or 0.0)
                self._last_response_ms = resp_ms
                if resp_ms > 0:
                    self._response_samples.append(resp_ms)
                if conf > 0:
                    self._accuracy_samples.append(conf)
                self._scans_count += 1
                self._last_scan_at = iso_utc_now()
                self._last_scan_status = str(result.get("scan_status") or "LOGGED")
                self._last_scan_error = None
                self._last_skip_reason = None
                ws_hub.broadcast_threadsafe("camera_status", self.get_status())
        except Exception as exc:
            err_msg = f"{type(exc).__name__}: {exc}"
            self._last_scan_error = err_msg
            logger.warning("Async scan worker error for Cam#%s: %s", self.camera_id, err_msg)
            trace_logger.log("SCAN_ERROR", f"Cam#{self.camera_id} scan error: {err_msg}", level="ERROR")
            ws_hub.broadcast_threadsafe("camera_status", self.get_status())
        finally:
            self._scan_busy.clear()

    def _run_reverse_sensor_scan(self, trigger_frame: np.ndarray, cam_snapshot: Camera, trigger_mono: float) -> None:
        try:
            scan_processor.record_reverse_log(
                trigger_frame,
                cam_snapshot,
                trigger_source="IR_REMOTE",
                operator="IR_REMOTE_SENSOR",
            )
        except Exception as exc:
            logger.debug("Reverse sensor scan error for Cam#%s: %s", self.camera_id, exc)
        finally:
            self._scan_busy.clear()

    def get_latest_frame(self) -> Optional[np.ndarray]:
        with self._frame_lock:
            return None if self._latest_frame is None else self._latest_frame.copy()

    def get_latest_jpeg(self, overlay: bool = False, camera: Optional[Camera] = None) -> Optional[bytes]:
        with self._frame_lock:
            if self._latest_frame is None:
                return None
            seq = self._frame_seq
            if seq == self._jpeg_cache_seq:
                cached = self._jpeg_cache_overlay if overlay else self._jpeg_cache_plain
                if cached is not None:
                    return cached
            frame = self._latest_frame.copy()

        # Downscale live preview only (keeps full-res frames for ANPR & 3-angle evidence snapshots)
        fh, fw = frame.shape[:2]
        if fw > 800:
            scale = 800.0 / float(fw)
            frame = cv2.resize(frame, (800, max(1, int(fh * scale))), interpolation=cv2.INTER_AREA)

        if overlay and camera is not None:
            frame = draw_roi_overlay(frame, camera)

        ok, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 72])
        if not ok:
            return None
        jpg_bytes = buf.tobytes()
        with self._frame_lock:
            if self._jpeg_cache_seq != seq:
                self._jpeg_cache_seq = seq
                self._jpeg_cache_plain = None
                self._jpeg_cache_overlay = None
            if overlay:
                self._jpeg_cache_overlay = jpg_bytes
            else:
                self._jpeg_cache_plain = jpg_bytes
        return jpg_bytes

    def _run_loop(self) -> None:
        active_candidate_idx = 0
        while not self._stop_event.is_set():
            try:
                if not is_service_enabled():
                    self._clear_buffers()
                    self._set_status("SERVICE_PAUSED")
                    self._stop_event.wait(1.0)
                    continue

                with SessionLocal() as db:
                    cam_row = db.query(Camera).filter(Camera.id == self.camera_id).first()
                    cam = _snapshot_camera(cam_row) if cam_row is not None else None

                if cam is None or not cam.is_active:
                    self._clear_buffers()
                    self._set_status("PAUSED")
                    self._stop_event.wait(1.0)
                    continue

                stream_mode = getattr(cam, "stream_mode", None) or "AUTO_BEST"
                candidates = derive_stream_candidates(cam.source_url, stream_mode)
                if active_candidate_idx >= len(candidates):
                    active_candidate_idx = 0
                chosen_url = candidates[active_candidate_idx]
                source, is_file = resolve_capture_source(chosen_url)
                self._source_url = cam.source_url
                if is_file and not Path(str(source)).exists():
                    self._set_status("OFFLINE", f"Video file not found: {source}")
                    self._stop_event.wait(3.0)
                    continue

                cap = open_video_capture(source, is_file=is_file)
                if not cap.isOpened():
                    cap.release()
                    # If primary stream (e.g. Main Stream) is busy/rejected by vendor NVR, try next stream candidate
                    if len(candidates) > 1 and active_candidate_idx + 1 < len(candidates):
                        active_candidate_idx += 1
                        trace_logger.log(
                            "CAMERA",
                            f"Cam#{self.camera_id} primary stream unavailable; switching cleanly to fallback sub-stream",
                            level="WARN",
                        )
                        self._stop_event.wait(0.5)
                        continue
                    active_candidate_idx = 0
                    self._consecutive_fail_count += 1
                    backoff_secs = min(30.0, 2.0 * (2 ** min(4, self._consecutive_fail_count - 1)))
                    self._set_status(
                        "RECONNECTING",
                        f"Unable to open source (retry in {int(backoff_secs)}s — prevents camera account lockout)",
                    )
                    self._stop_event.wait(backoff_secs)
                    continue

                self._consecutive_fail_count = 0
                self._set_status("ONLINE")
                frame_count = 0
                loop_ticks = 0
                fps_window_start = time.monotonic()
                last_ai_check = 0.0
                last_db_refresh = 0.0
                last_store_mono = 0.0
                plate_roi = json.loads(cam.plate_roi_json)
                windshield_roi = json.loads(cam.windshield_roi_json)
                low_res_upgrade_tried = False
                consecutive_grab_fails = 0
                consecutive_read_fails = 0

                try:
                    while not self._stop_event.is_set():
                        if not is_service_enabled():
                            self._set_status("SERVICE_PAUSED")
                            break

                        now = time.monotonic()
                        in_active_burst = now < self._active_burst_until
                        min_frame_interval = 0.07 if in_active_burst else 0.12

                        # Drain buffer cheaply with grab() during idle frames without tearing down RTSP on 1 blip
                        if (now - last_store_mono) < min_frame_interval:
                            if not is_file:
                                grabbed = cap.grab()
                                if not grabbed:
                                    consecutive_grab_fails += 1
                                    if consecutive_grab_fails >= 5:
                                        self._consecutive_fail_count += 1
                                        self._reconnect_count += 1
                                        self._set_status("RECONNECTING", "Stream grab stalled (5x retries); reconnecting safely")
                                        break
                                    self._stop_event.wait(0.08)
                                    continue
                                consecutive_grab_fails = 0
                                self._stop_event.wait(0.015)
                            continue

                        ok, frame = cap.read()
                        if not ok or frame is None:
                            if is_file:
                                cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                                self._stop_event.wait(0.05)
                                continue
                            consecutive_read_fails += 1
                            if consecutive_read_fails < 3:
                                self._stop_event.wait(0.12)
                                continue
                            self._consecutive_fail_count += 1
                            self._reconnect_count += 1
                            if len(candidates) > 1 and self._consecutive_fail_count >= 4:
                                active_candidate_idx = (active_candidate_idx + 1) % len(candidates)
                            self._set_status("RECONNECTING", "Stream read failed (3x retries); backing off safely")
                            break
                        consecutive_read_fails = 0
                        consecutive_grab_fails = 0

                        loop_ticks += 1
                        last_store_mono = now

                        h, w = frame.shape[:2]
                        self._resolution = f"{w}x{h}"

                        # If AUTO_BEST is currently on a tiny low-res sub-stream (<960px), try Main Stream once cleanly
                        if (
                            stream_mode == "AUTO_BEST"
                            and not low_res_upgrade_tried
                            and len(candidates) > 1
                            and active_candidate_idx != 0
                            and w < 960
                            and loop_ticks >= 3
                        ):
                            low_res_upgrade_tried = True
                            active_candidate_idx = 0
                            trace_logger.log(
                                "CAMERA",
                                f"Cam#{self.camera_id} sub-stream resolution {w}x{h} too low; upgrading single stream to Main Stream",
                            )
                            break

                        # Preserve full HD clarity (cap only >1920px 4K feeds to keep RAM smooth)
                        if w > 1920:
                            scale_cap = 1920.0 / float(w)
                            frame = cv2.resize(
                                frame,
                                (1920, max(1, int(h * scale_cap))),
                                interpolation=cv2.INTER_AREA,
                            )
                        frame_count += 1
                        elapsed = now - fps_window_start
                        if elapsed >= 1.0:
                            self._fps = frame_count / elapsed
                            frame_count = 0
                            fps_window_start = now

                        with self._frame_lock:
                            self._latest_frame = frame
                            self._frame_seq += 1
                            # Only retain multi-frame ring buffer during active vehicle motion; keep zero ring RAM when idle
                            if in_active_burst:
                                if now - self._last_ring_mono >= 0.06:
                                    self._frame_ring.append((now, frame))
                                    self._last_ring_mono = now
                            elif self._frame_ring:
                                self._frame_ring.clear()
                            self._last_frame_at = iso_utc_now()
                            self._last_frame_mono = now

                        if loop_ticks % 300 == 0:
                            gc.collect()

                        if now - last_db_refresh >= 1.5:
                            last_db_refresh = now
                            with SessionLocal() as db:
                                cam_row = db.query(Camera).filter(Camera.id == self.camera_id).first()
                                fresh_cam = _snapshot_camera(cam_row) if cam_row is not None else None
                                if fresh_cam is not None:
                                    from app.models import Company

                                    self._has_company_logos = (
                                        db.query(Company.id).filter(Company.is_active.is_(True)).first()
                                        is not None
                                    )
                            if fresh_cam is None or not fresh_cam.is_active:
                                break
                            if (
                                fresh_cam.source_url != cam.source_url
                                or (getattr(fresh_cam, "stream_mode", "AUTO_BEST") != stream_mode)
                            ):
                                active_candidate_idx = 0
                                break
                            cam = fresh_cam
                            plate_roi = json.loads(cam.plate_roi_json)
                            windshield_roi = json.loads(cam.windshield_roi_json)

                        poll_interval = (
                            0.12
                            if (getattr(cam, "speed_profile", "HIGH_SPEED_25KMH") == "HIGH_SPEED_25KMH")
                            else 0.25
                        )
                        if now - last_ai_check >= poll_interval:
                            last_ai_check = now
                            # Deadlock watchdog: if a scan worker exceeds 30s, reset executor & keep camera running (never auto-disable)
                            if self._scan_busy.is_set() and self._scan_busy_since and (now - self._scan_busy_since) > 30.0:
                                trace_logger.log(
                                    "DEADLOCK_GUARD",
                                    f"Cam#{cam.id} ({cam.name}) scan worker exceeded 30s; resetting scan executor cleanly.",
                                    level="WARN",
                                )
                                self._reset_scan_executor()

                            windshield_active = bool(
                                getattr(cam, "windshield_enabled", False) and self._has_company_logos
                            )
                            motion, _ = self._motion_detector.has_motion(
                                cam.id,
                                frame,
                                plate_roi,
                                windshield_roi,
                                include_windshield=windshield_active,
                            )
                            if motion and not self._scan_busy.is_set():
                                self._motion_count += 1
                                self._active_burst_until = now + 3.5
                                self._last_heartbeat_scan_mono = now
                                self._scan_busy.set()
                                self._scan_busy_since = now
                                self._scan_executor.submit(
                                    self._run_async_scan, frame.copy(), cam, now, "ROI_MOTION_TRIGGER"
                                )
                            elif (
                                not self._scan_busy.is_set()
                                and (now - self._last_heartbeat_scan_mono) >= 12.0
                            ):
                                # Periodic safety check: catches stationary/slow/night vehicles waiting at the gate
                                self._last_heartbeat_scan_mono = now
                                roi_crop = crop_normalized_roi(frame, plate_roi)
                                if ROIMotionDetector.compute_vehicle_focus_score(roi_crop) >= 10.0:
                                    self._scan_busy.set()
                                    self._scan_busy_since = now
                                    self._scan_executor.submit(
                                        self._run_async_scan, frame.copy(), cam, now, "HEARTBEAT_SCAN"
                                    )

                            # Optional hardware IR-remote / limit-switch sensor polling (only when barrier_driver != NONE)
                            if (
                                str(cam.barrier_driver or "NONE").strip().upper() != "NONE"
                                and (now - self._last_sensor_poll >= 1.0)
                            ):
                                self._last_sensor_poll = now
                                try:
                                    b_cfg = json.loads(cam.barrier_config_json or "{}")
                                    sensor_url = str(b_cfg.get("reverse_sensor_url") or "").strip()
                                    if sensor_url:
                                        import httpx

                                        resp = httpx.get(sensor_url, timeout=0.5)
                                        txt = resp.text.strip().lower()
                                        is_open = txt in ("1", "true", "open", "on") or ('"open":true' in txt.replace(" ", ""))
                                        if is_open and not self._last_sensor_open and not self._scan_busy.is_set():
                                            from app.services.barrier_controller import barrier_controller

                                            cur_b = barrier_controller.get_state(cam.id)
                                            if cur_b.get("status") == "CLOSED":
                                                self._scan_busy.set()
                                                self._scan_busy_since = now
                                                self._scan_executor.submit(
                                                    self._run_reverse_sensor_scan, frame.copy(), cam, now
                                                )
                                        self._last_sensor_open = is_open
                                except Exception:
                                    pass

                        if is_file:
                            self._stop_event.wait(0.04)
                finally:
                    cap.release()
            except Exception as exc:
                trace_logger.log(
                    "CAMERA_ERROR",
                    f"Cam#{self.camera_id} loop recovered from unexpected error: {exc}",
                    level="WARN",
                )
                self._set_status("RECONNECTING", f"Recovered from error: {exc}")

            if not self._stop_event.is_set():
                self._stop_event.wait(1.5)


def draw_roi_overlay(frame: np.ndarray, camera: Camera) -> np.ndarray:
    """Draw labeled plate_roi (and optional windshield_roi when enabled) on a frame copy."""
    out = frame.copy()
    h, w = out.shape[:2]
    targets = [("PLATE ROI", camera.plate_roi_json, (0, 220, 120))]
    if bool(getattr(camera, "windshield_enabled", False)):
        targets.append(("WINDSHIELD ROI", camera.windshield_roi_json, (255, 180, 0)))
    for label, raw_json, color in targets:
        roi = json.loads(raw_json)
        x1 = int(float(roi.get("x", 0.0)) * w)
        y1 = int(float(roi.get("y", 0.0)) * h)
        x2 = int((float(roi.get("x", 0.0)) + float(roi.get("w", 0.5))) * w)
        y2 = int((float(roi.get("y", 0.0)) + float(roi.get("h", 0.5))) * h)
        cv2.rectangle(out, (x1, y1), (x2, y2), color, 2)
        cv2.putText(
            out,
            label,
            (x1 + 4, max(18, y1 - 6)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            color,
            2,
        )
    return out


class CameraManager:
    """Manages active CameraWorker threads and periodic 15-minute camera health checks."""

    def __init__(self) -> None:
        self._workers: dict[int, CameraWorker] = {}
        self._last_checked: dict[int, str] = {}
        self._last_health_report: list[dict[str, Any]] = []
        self._last_check_run_at: Optional[str] = None
        self._lock = threading.Lock()
        self._monitor_stop = threading.Event()
        self._monitor_thread: threading.Thread | None = None

    def get_check_interval_seconds(self) -> int:
        env_raw = os.getenv("ANPR_CAMERA_CHECK_INTERVAL_SECONDS", "").strip()
        if env_raw.isdigit() and int(env_raw) >= 5:
            return int(env_raw)
        try:
            with SessionLocal() as db:
                row = (
                    db.query(SystemSetting)
                    .filter(SystemSetting.key == "camera_check_interval_minutes")
                    .first()
                )
                if row is not None:
                    mins = int(json.loads(row.value))
                    if 1 <= mins <= 120:
                        return mins * 60
        except Exception:
            pass
        return DEFAULT_HEALTH_CHECK_INTERVAL_SECONDS

    def start_health_monitor(self) -> None:
        if self._monitor_thread is not None and self._monitor_thread.is_alive():
            return
        self._monitor_stop.clear()
        self._monitor_thread = threading.Thread(
            target=self._health_monitor_loop,
            name="camera-health-15m",
            daemon=True,
        )
        self._monitor_thread.start()

    def stop_health_monitor(self) -> None:
        self._monitor_stop.set()
        if self._monitor_thread is not None:
            self._monitor_thread.join(timeout=3.0)
            self._monitor_thread = None

    def _health_monitor_loop(self) -> None:
        # Initial check shortly after startup, then every 15 minutes (or configured interval).
        if not self._monitor_stop.wait(5.0):
            try:
                self.check_all_cameras(trigger="STARTUP_CHECK")
            except Exception as exc:
                logger.debug("Initial camera check error: %s", exc)
        while not self._monitor_stop.is_set():
            interval = self.get_check_interval_seconds()
            if self._monitor_stop.wait(interval):
                break
            try:
                self.check_all_cameras(trigger="SCHEDULED_15M")
            except Exception as exc:
                logger.warning("Periodic camera health check failed: %s", exc)

    def check_all_cameras(self, *, trigger: str = "MANUAL_CHECK") -> dict[str, Any]:
        """Inspect status (ACTIVE/ONLINE, PAUSED, SERVICE_PAUSED, OFFLINE) of all configured cameras."""
        svc_enabled = is_service_enabled()
        checked_at = iso_utc_now()
        with SessionLocal() as db:
            cameras = db.query(Camera).order_by(Camera.id.asc()).all()

        summary: list[dict[str, Any]] = []
        for cam in cameras:
            if not svc_enabled:
                item = {
                    "camera_id": cam.id,
                    "name": cam.name,
                    "gate_name": cam.gate_name,
                    "is_active": cam.is_active,
                    "status": "SERVICE_PAUSED",
                    "fps": 0.0,
                    "resolution": "",
                    "last_error": "Service paused by Admin",
                    "last_frame_at": None,
                    "last_checked_at": checked_at,
                }
            elif not cam.is_active:
                item = {
                    "camera_id": cam.id,
                    "name": cam.name,
                    "gate_name": cam.gate_name,
                    "is_active": False,
                    "status": "PAUSED",
                    "fps": 0.0,
                    "resolution": "",
                    "last_error": None,
                    "last_frame_at": None,
                    "last_checked_at": checked_at,
                }
            else:
                worker = self.get_worker(cam.id)
                if worker is not None:
                    w_st = worker.get_status()
                    status_val = w_st["status"]
                    fps_val = w_st["fps"]
                    res_val = w_st["resolution"]
                    err_val = w_st["last_error"]
                    frame_at = w_st["last_frame_at"]
                    connectivity_val = w_st.get("connectivity", "GOOD")
                    issue_val = bool(w_st.get("issue_alert", False))
                    avg_resp_val = w_st.get("avg_response_ms", 0.0)
                    avg_acc_val = w_st.get("avg_accuracy", 0.0)
                else:
                    if trigger == "MANUAL_CHECK":
                        probe = self.test_source_connection(cam.source_url)
                        status_val = "ONLINE" if probe.get("reachable") else "OFFLINE"
                        fps_val = probe.get("fps", 0.0)
                        res_val = (
                            f"{probe.get('width')}x{probe.get('height')}"
                            if probe.get("reachable")
                            else ""
                        )
                        err_val = probe.get("error")
                        frame_at = checked_at if probe.get("reachable") else None
                        connectivity_val = "GOOD" if probe.get("reachable") else "OFFLINE"
                        issue_val = not bool(probe.get("reachable"))
                    else:
                        # Passive scheduled check: never open competing RTSP sessions
                        status_val = "CONNECTING"
                        fps_val = 0.0
                        res_val = ""
                        err_val = None
                        frame_at = None
                        connectivity_val = "GOOD"
                        issue_val = False
                    avg_resp_val = 0.0
                    avg_acc_val = 0.0

                item = {
                    "camera_id": cam.id,
                    "name": cam.name,
                    "gate_name": cam.gate_name,
                    "camera_type": getattr(cam, "camera_type", "ENTRY"),
                    "is_active": True,
                    "status": status_val,
                    "connectivity": connectivity_val,
                    "issue_alert": issue_val,
                    "fps": fps_val,
                    "resolution": res_val,
                    "last_error": err_val,
                    "last_frame_at": frame_at,
                    "last_checked_at": checked_at,
                    "avg_response_ms": avg_resp_val,
                    "avg_accuracy": avg_acc_val,
                }

            with self._lock:
                self._last_checked[cam.id] = checked_at
            summary.append(item)
            if trigger == "MANUAL_CHECK" or item["status"] in ("OFFLINE", "RECONNECTING", "ERROR"):
                trace_logger.log(
                    "CAMERA_CHECK",
                    f"[{trigger}] Cam#{cam.id} '{cam.name}' status={item['status']} "
                    f"fps={item['fps']} res={item['resolution'] or '-'}"
                    + (f" error={item['last_error']}" if item["last_error"] else ""),
                    level="WARN" if item["status"] in ("OFFLINE", "RECONNECTING", "ERROR") else "INFO",
                )

        if trigger != "MANUAL_CHECK":
            online_n = sum(1 for s in summary if s["status"] == "ONLINE")
            trace_logger.log(
                "CAMERA_15M",
                f"Periodic health check ({trigger}): {online_n}/{len(summary)} cameras ONLINE, service_enabled={svc_enabled}",
            )

        with self._lock:
            self._last_health_report = summary
            self._last_check_run_at = checked_at

        payload = {
            "trigger": trigger,
            "checked_at": checked_at,
            "service_enabled": svc_enabled,
            "interval_minutes": round(self.get_check_interval_seconds() / 60, 1),
            "cameras": summary,
        }
        ws_hub.broadcast_threadsafe("camera_health_summary", payload)
        return payload

    def start_all(self) -> None:
        if not is_service_enabled():
            trace_logger.log(
                "CAMERA",
                "Skipped starting camera workers because EdgeGate Service is PAUSED",
                level="WARN",
            )
            return
        with SessionLocal() as db:
            cameras = db.query(Camera).filter(Camera.is_active.is_(True)).all()
        for cam in cameras:
            self.ensure_worker(cam.id)

    def stop_all(self) -> None:
        with self._lock:
            workers = list(self._workers.values())
            self._workers.clear()
        for worker in workers:
            worker.stop()

    def ensure_worker(self, camera_id: int) -> Optional[CameraWorker]:
        if not is_service_enabled():
            return None
        with self._lock:
            worker = self._workers.get(camera_id)
            if worker is None:
                worker = CameraWorker(camera_id)
                self._workers[camera_id] = worker
                worker.start()
            return worker

    def sync_camera(self, camera_id: int, is_active: bool) -> None:
        if is_active and is_service_enabled():
            self.ensure_worker(camera_id)
        else:
            self.remove_worker(camera_id)

    def remove_worker(self, camera_id: int) -> None:
        with self._lock:
            worker = self._workers.pop(camera_id, None)
        if worker is not None:
            worker.stop()

    def get_worker(self, camera_id: int) -> Optional[CameraWorker]:
        with self._lock:
            return self._workers.get(camera_id)

    def get_last_checked(self, camera_id: int) -> Optional[str]:
        with self._lock:
            return self._last_checked.get(camera_id)

    def get_last_check_run_at(self) -> Optional[str]:
        with self._lock:
            return self._last_check_run_at

    def get_all_statuses(self) -> list[dict[str, Any]]:
        with self._lock:
            workers = list(self._workers.values())
        return [w.get_status() for w in workers]

    def get_all_statuses_with_url(self) -> list[dict[str, Any]]:
        with self._lock:
            workers = list(self._workers.values())
        return [{**w.get_status(), "source_url": w._source_url} for w in workers]

    def capture_3_angle_frames(self, camera_id: int) -> tuple[Optional[np.ndarray], list[np.ndarray]]:
        """Capture 3 sequential frames (Approach, Center, Pass) for reverse logging."""
        worker = self.get_worker(camera_id)
        if worker is not None:
            now_mono = time.monotonic()
            approach = worker._pick_approach_frame(now_mono)
            center = worker.get_latest_frame()
            time.sleep(0.22)
            pass_frame = worker.get_latest_frame()
            if center is not None:
                extras = [f for f in (approach, pass_frame) if f is not None]
                return center, extras

        # Fallback: direct brief VideoCapture read if worker isn't running
        with SessionLocal() as db:
            cam = db.query(Camera).filter(Camera.id == camera_id).first()
        if cam is None:
            return None, []
        src, is_file = resolve_capture_source(cam.source_url)
        if is_file and not Path(str(src)).exists():
            return None, []
        cap = cv2.VideoCapture(src)
        frames: list[np.ndarray] = []
        try:
            if not cap.isOpened():
                return None, []
            for _ in range(3):
                ok, frm = cap.read()
                if ok and frm is not None:
                    frames.append(frm)
                time.sleep(0.15)
        finally:
            cap.release()
        if not frames:
            return None, []
        center = frames[len(frames) // 2]
        extras = [f for i, f in enumerate(frames) if i != len(frames) // 2]
        return center, extras

    @staticmethod
    def test_source_connection(source_url: str) -> dict[str, Any]:
        """Probe a camera URL safely; reuses any active worker stream to avoid duplicate RTSP sessions."""
        norm_url = source_url.strip()
        for w in camera_manager.get_all_statuses_with_url():
            if w.get("source_url") == norm_url and w.get("status") == "ONLINE" and w.get("resolution"):
                parts = str(w["resolution"]).split("x")
                if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
                    return {
                        "reachable": True,
                        "source_url": source_url,
                        "width": int(parts[0]),
                        "height": int(parts[1]),
                        "fps": w.get("fps", 0.0),
                        "reused_active_stream": True,
                    }

        source, is_file = resolve_capture_source(source_url)
        if is_file and not Path(str(source)).exists():
            return {
                "reachable": False,
                "source_url": source_url,
                "error": f"File not found: {source}",
            }
        cap = open_video_capture(source, is_file=is_file)
        try:
            if not cap.isOpened():
                return {
                    "reachable": False,
                    "source_url": source_url,
                    "error": "Failed to open video source",
                }
            ok, frame = cap.read()
            if not ok or frame is None:
                return {
                    "reachable": False,
                    "source_url": source_url,
                    "error": "Opened source but failed to read frame",
                }
            h, w = frame.shape[:2]
            fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
            return {
                "reachable": True,
                "source_url": source_url,
                "width": w,
                "height": h,
                "fps": round(fps, 1),
            }
        finally:
            cap.release()


camera_manager = CameraManager()
