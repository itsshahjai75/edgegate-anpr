"""Authenticated MJPEG camera stream proxy, snapshot, connection testing, and 15-min check."""

from __future__ import annotations

import asyncio
from typing import Optional

import cv2
import numpy as np
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import Response, StreamingResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Camera
from app.security import get_current_user, get_current_user_media
from app.services.camera_manager import camera_manager, draw_roi_overlay
from app.services.service_control import is_service_enabled


router = APIRouter(prefix="/api/cameras", tags=["Camera Stream Proxy"])


@router.get("/status/all", dependencies=[Depends(get_current_user)])
def list_camera_live_statuses(db: Session = Depends(get_db)) -> list[dict]:
    """Return live online/paused/offline/fps status for every registered camera."""
    cameras = db.query(Camera).order_by(Camera.id.asc()).all()
    worker_map = {s["camera_id"]: s for s in camera_manager.get_all_statuses()}
    svc_enabled = is_service_enabled()
    result = []
    for cam in cameras:
        default_status = (
            "SERVICE_PAUSED"
            if not svc_enabled
            else ("CONNECTING" if cam.is_active else "PAUSED")
        )
        w_status = worker_map.get(
            cam.id,
            {
                "camera_id": cam.id,
                "status": default_status,
                "fps": 0.0,
                "resolution": "",
                "last_error": None,
                "last_frame_at": None,
            },
        )
        if not svc_enabled:
            w_status = {**w_status, "status": "SERVICE_PAUSED", "fps": 0.0}
        elif not cam.is_active:
            w_status = {**w_status, "status": "PAUSED", "fps": 0.0}

        result.append(
            {
                **w_status,
                "name": cam.name,
                "gate_name": cam.gate_name,
                "camera_type": getattr(cam, "camera_type", None) or "ENTRY",
                "speed_profile": getattr(cam, "speed_profile", None) or "HIGH_SPEED_25KMH",
                "is_active": cam.is_active,
                "last_checked_at": camera_manager.get_last_checked(cam.id),
                "check_interval_minutes": round(
                    camera_manager.get_check_interval_seconds() / 60, 1
                ),
            }
        )
    return result


@router.post("/test-url", dependencies=[Depends(get_current_user)])
def test_arbitrary_source_url(payload: dict) -> dict:
    """Test any candidate camera URL before saving it."""
    url = str(payload.get("source_url") or "").strip()
    if not url:
        raise HTTPException(status_code=400, detail="source_url is required")
    return camera_manager.test_source_connection(url)


@router.get("/preview-snapshot")
async def preview_source_snapshot(
    source_url: str = Query(..., min_length=3),
    _user=Depends(get_current_user_media),
) -> Response:
    """Single-frame snapshot preview for camera modal (reuses running worker if present; zero continuous stream load)."""
    from app.services.camera_manager import resolve_capture_source

    clean_url = source_url.strip()
    with SessionLocal_safe() as sdb:
        matched = sdb.query(Camera.id).filter(Camera.source_url == clean_url).first()
        if matched:
            w = camera_manager.get_worker(int(matched[0]))
            if w is not None:
                jpg = w.get_latest_jpeg(overlay=False)
                if jpg is not None:
                    return Response(
                        content=jpg,
                        media_type="image/jpeg",
                        headers={"Cache-Control": "no-store", "X-Frame-Seq": str(w._frame_seq)},
                    )

    src, is_file = resolve_capture_source(clean_url)
    use_ffmpeg = isinstance(src, str) and (
        src.lower().startswith(("rtsp://", "rtsps://", "http://", "https://")) or is_file
    )
    cap = cv2.VideoCapture(src, cv2.CAP_FFMPEG) if use_ffmpeg else cv2.VideoCapture(src)
    for prop_name, prop_val in (
        ("CAP_PROP_OPEN_TIMEOUT_MSECS", 4000),
        ("CAP_PROP_READ_TIMEOUT_MSECS", 4000),
    ):
        prop = getattr(cv2, prop_name, None)
        if prop is not None:
            cap.set(prop, prop_val)
    try:
        if cap.isOpened():
            ok, frame = cap.read()
            if ok and frame is not None:
                fh, fw = frame.shape[:2]
                if fw > 720:
                    scale = 720.0 / float(fw)
                    frame = cv2.resize(frame, (720, max(1, int(fh * scale))), interpolation=cv2.INTER_AREA)
                enc_ok, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 75])
                if enc_ok:
                    return Response(
                        content=buf.tobytes(),
                        media_type="image/jpeg",
                        headers={"Cache-Control": "no-store"},
                    )
    finally:
        cap.release()

    placeholder = _offline_placeholder_jpeg("Camera Offline - Check IP / Password / Channel", (248, 113, 113))
    return Response(content=placeholder, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.get("/preview-stream")
async def preview_source_mjpeg(
    source_url: str = Query(..., min_length=3),
    max_frames: int = Query(default=600, ge=1, le=5000),
    _user=Depends(get_current_user_media),
) -> StreamingResponse:
    """Low-RAM, flicker-free MJPEG preview stream during camera addition/editing."""
    from app.services.camera_manager import resolve_capture_source

    # Reuse existing running CameraWorker frames if a saved camera already uses this source_url
    # (prevents opening duplicate RTSP/NVR TCP connections that contend with main CCTV feeds)
    existing_cam_id = None
    with SessionLocal_safe() as sdb:
        matched = sdb.query(Camera.id).filter(Camera.source_url == source_url.strip()).first()
        if matched:
            existing_cam_id = int(matched[0])

    offline_jpg = _offline_placeholder_jpeg("Camera unreachable - check IP/credentials", (239, 68, 68))

    async def gen():
        sent = 0
        cap = None
        last_chunk: Optional[bytes] = None
        consecutive_miss = 0
        try:
            while sent < max_frames:
                if existing_cam_id is not None:
                    worker = camera_manager.get_worker(existing_cam_id)
                    if worker is not None:
                        jpg = worker.get_latest_jpeg(overlay=False)
                        if jpg is not None:
                            consecutive_miss = 0
                            if jpg != last_chunk:
                                last_chunk = jpg
                                yield (
                                    b"--frame\r\nContent-Type: image/jpeg\r\n"
                                    + f"Content-Length: {len(jpg)}\r\n\r\n".encode("ascii")
                                    + jpg
                                    + b"\r\n"
                                )
                                sent += 1
                            await asyncio.sleep(0.18)
                            continue

                if cap is None:
                    src, is_file = resolve_capture_source(source_url)
                    use_ffmpeg = isinstance(src, str) and (
                        src.lower().startswith(("rtsp://", "rtsps://", "http://", "https://"))
                        or is_file
                    )
                    cap = (
                        cv2.VideoCapture(src, cv2.CAP_FFMPEG)
                        if use_ffmpeg
                        else cv2.VideoCapture(src)
                    )
                    if not cap.isOpened():
                        yield (
                            b"--frame\r\nContent-Type: image/jpeg\r\n"
                            + f"Content-Length: {len(offline_jpg)}\r\n\r\n".encode("ascii")
                            + offline_jpg
                            + b"\r\n"
                        )
                        return
                    cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)

                ok, frame = cap.read()
                if not ok or frame is None:
                    if is_file:
                        cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                        await asyncio.sleep(0.1)
                        continue
                    consecutive_miss += 1
                    # Avoid flickering on single transient RTSP packet drops
                    if consecutive_miss < 10 and last_chunk is not None:
                        await asyncio.sleep(0.2)
                        continue
                    chunk = offline_jpg
                else:
                    consecutive_miss = 0
                    fh, fw = frame.shape[:2]
                    if fw > 640:
                        scale = 640.0 / float(fw)
                        frame = cv2.resize(
                            frame, (640, max(1, int(fh * scale))), interpolation=cv2.INTER_AREA
                        )
                    enc_ok, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 70])
                    chunk = buf.tobytes() if enc_ok else (last_chunk or offline_jpg)

                if chunk != last_chunk:
                    last_chunk = chunk
                    yield (
                        b"--frame\r\nContent-Type: image/jpeg\r\n"
                        + f"Content-Length: {len(chunk)}\r\n\r\n".encode("ascii")
                        + chunk
                        + b"\r\n"
                    )
                    sent += 1
                await asyncio.sleep(0.20)
        finally:
            if cap is not None:
                cap.release()

    return StreamingResponse(
        gen(),
        media_type="multipart/x-mixed-replace; boundary=frame",
        headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
    )


@router.post("/check-all", dependencies=[Depends(get_current_user)])
def run_camera_health_check_now() -> dict:
    """Run immediate status audit across all active and paused cameras."""
    return camera_manager.check_all_cameras(trigger="MANUAL_CHECK")


@router.post("/{camera_id}/test", dependencies=[Depends(get_current_user)])
def test_camera_connection(camera_id: int, db: Session = Depends(get_db)) -> dict:
    """Test live connection to the camera source without exposing LAN IPs to clients."""
    cam = db.query(Camera).filter(Camera.id == camera_id).first()
    if not cam:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found")
    return camera_manager.test_source_connection(cam.source_url)


@router.get("/{camera_id}/snapshot")
async def get_camera_snapshot(
    camera_id: int,
    overlay: bool = Query(default=False),
    _user=Depends(get_current_user_media),
    db: Session = Depends(get_db),
) -> Response:
    """Return latest cached JPEG frame from the active camera worker (zero extra RTSP sessions)."""
    cam = db.query(Camera).filter(Camera.id == camera_id).first()
    if not cam:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found")

    if not is_service_enabled():
        return Response(
            content=_offline_placeholder_jpeg(f"{cam.name}: SERVICE PAUSED", accent=(251, 191, 36)),
            media_type="image/jpeg",
            headers={"Cache-Control": "no-store"},
        )
    if not cam.is_active:
        return Response(
            content=_offline_placeholder_jpeg(f"{cam.name}: PAUSED BY ADMIN", accent=(56, 189, 248)),
            media_type="image/jpeg",
            headers={"Cache-Control": "no-store"},
        )

    worker = camera_manager.ensure_worker(camera_id)
    jpg = worker.get_latest_jpeg(overlay=overlay, camera=cam) if worker else None
    if jpg is None and worker is not None:
        # Wait briefly if worker just started opening the feed instead of opening a second competing connection
        for _ in range(5):
            await asyncio.sleep(0.08)
            jpg = worker.get_latest_jpeg(overlay=overlay, camera=cam)
            if jpg is not None:
                break

    if jpg is None:
        from app.services.camera_manager import resolve_capture_source

        src, is_file = resolve_capture_source(cam.source_url)
        # Only fall back to single-shot open for local files/webcams; never open extra competing RTSP TCP sessions
        is_rtsp = isinstance(src, str) and src.lower().startswith(("rtsp://", "rtsps://"))
        if not is_rtsp:
            cap = cv2.VideoCapture(src)
            try:
                ok, frame = cap.read()
                if ok and frame is not None:
                    if overlay:
                        frame = draw_roi_overlay(frame, cam)
                    enc_ok, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
                    if enc_ok:
                        jpg = buf.tobytes()
            finally:
                cap.release()

    if jpg is None:
        jpg = _offline_placeholder_jpeg(f"{cam.name}: CONNECTING...")

    return Response(
        content=jpg,
        media_type="image/jpeg",
        headers={
            "Cache-Control": "no-store",
            "X-Frame-Seq": str(worker._frame_seq if worker else 0),
        },
    )


def _offline_placeholder_jpeg(label: str, accent: tuple[int, int, int] = (160, 175, 195)) -> bytes:
    img = np.zeros((360, 640, 3), dtype=np.uint8)
    img[:] = (20, 24, 33)
    cv2.rectangle(img, (16, 16), (624, 344), (55, 65, 81), 2)
    cv2.putText(
        img,
        label[:48],
        (48, 185),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.78,
        accent,
        2,
    )
    ok, buf = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), 75])
    return buf.tobytes() if ok else b""


@router.get("/{camera_id}/stream")
async def stream_camera_mjpeg(
    camera_id: int,
    overlay: bool = Query(default=False),
    max_frames: int = Query(default=0, ge=0, le=10000),
    _user=Depends(get_current_user_media),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    """Proxy an authenticated low-latency MJPEG stream without exposing camera LAN IPs."""
    cam = db.query(Camera).filter(Camera.id == camera_id).first()
    if not cam:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Camera not found")

    if cam.is_active and is_service_enabled():
        camera_manager.ensure_worker(camera_id)

    cam_snapshot = Camera(
        id=cam.id,
        name=cam.name,
        source_url=cam.source_url,
        gate_name=cam.gate_name,
        is_active=cam.is_active,
        plate_roi_json=cam.plate_roi_json,
        windshield_roi_json=cam.windshield_roi_json,
    )
    connecting_placeholder = _offline_placeholder_jpeg(f"{cam.name}: CONNECTING...")
    paused_placeholder = _offline_placeholder_jpeg(
        f"{cam.name}: PAUSED BY ADMIN", accent=(56, 189, 248)
    )
    service_paused_placeholder = _offline_placeholder_jpeg(
        f"{cam.name}: SERVICE PAUSED", accent=(251, 191, 36)
    )

    async def mjpeg_generator():
        sent = 0
        loop_count = 0
        cached_active = bool(cam.is_active)
        last_chunk: Optional[bytes] = None
        last_live_jpg: Optional[bytes] = None
        miss_ticks = 0
        while True:
            if not is_service_enabled():
                chunk = service_paused_placeholder
            else:
                # Poll DB camera status once every ~2s instead of 15x/s per open viewer
                if loop_count % 12 == 0:
                    with SessionLocal_safe() as sdb:
                        fresh = sdb.query(Camera.is_active).filter(Camera.id == camera_id).first()
                    cached_active = bool(fresh[0]) if fresh is not None else False
                if not cached_active:
                    chunk = paused_placeholder
                else:
                    worker = camera_manager.ensure_worker(camera_id)
                    jpg = (
                        worker.get_latest_jpeg(overlay=overlay, camera=cam_snapshot)
                        if worker
                        else None
                    )
                    if jpg is not None:
                        last_live_jpg = jpg
                        miss_ticks = 0
                        chunk = jpg
                    else:
                        miss_ticks += 1
                        # Hold previous live frame briefly during RTSP micro-jitter so UI never flickers
                        chunk = (
                            last_live_jpg
                            if (last_live_jpg is not None and miss_ticks < 20)
                            else connecting_placeholder
                        )
            loop_count += 1
            # Only push new JPEG bytes when the frame actually changed (eliminates 15fps browser repaint flicker)
            if chunk != last_chunk or loop_count % 20 == 1:
                last_chunk = chunk
                yield (
                    b"--frame\r\n"
                    b"Content-Type: image/jpeg\r\n"
                    + f"Content-Length: {len(chunk)}\r\n\r\n".encode("ascii")
                    + chunk
                    + b"\r\n"
                )
                sent += 1
                if max_frames and sent >= max_frames:
                    break
            await asyncio.sleep(0.16 if is_service_enabled() else 0.6)

    return StreamingResponse(
        mjpeg_generator(),
        media_type="multipart/x-mixed-replace; boundary=frame",
        headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
    )


def SessionLocal_safe():
    from app.database import SessionLocal

    return SessionLocal()
