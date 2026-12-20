"""Phase 2 Automated QA Gate: Edge AI, Proxy, Barrier, Cooldown, and WebSockets."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

import cv2
import httpx
import numpy as np
import websockets


ROOT_DIR = Path(__file__).resolve().parent.parent
QA_CONFIG_PATH = Path(__file__).resolve().parent / "qa_config.json"


def load_qa_config() -> dict:
    with QA_CONFIG_PATH.open("r", encoding="utf-8") as f:
        return json.load(f)


def _render_plate_image(plate_text: str) -> np.ndarray:
    """Create a crisp synthetic license plate BGR image."""
    img = np.full((150, 480, 3), 242, dtype=np.uint8)
    cv2.rectangle(img, (8, 8), (472, 142), (25, 25, 25), 4)
    cv2.rectangle(img, (16, 16), (62, 134), (20, 70, 170), -1)
    cv2.putText(img, "IND", (20, 86), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 2)
    cv2.putText(
        img,
        plate_text,
        (78, 98),
        cv2.FONT_HERSHEY_SIMPLEX,
        1.75,
        (15, 15, 15),
        4,
        cv2.LINE_AA,
    )
    return img


def _render_company_logo_base() -> np.ndarray:
    """Create a distinctive geometric company windshield emblem."""
    img = np.full((200, 240, 3), 245, dtype=np.uint8)
    # Blue outer shield
    pts = np.array([[120, 18], [210, 52], [190, 150], [120, 184], [50, 150], [30, 52]], np.int32)
    cv2.fillPoly(img, [pts], (180, 75, 20))
    cv2.polylines(img, [pts], True, (20, 20, 20), 4)
    # Gold inner diamond
    d_pts = np.array([[120, 42], [176, 98], [120, 154], [64, 98]], np.int32)
    cv2.fillPoly(img, [d_pts], (30, 195, 245))
    cv2.circle(img, (120, 98), 22, (180, 75, 20), -1)
    cv2.putText(img, "AC", (102, 106), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 2)
    return img


def _make_angle_variant(base: np.ndarray, angle_deg: float, brightness: float, scale: float) -> np.ndarray:
    h, w = base.shape[:2]
    mat = cv2.getRotationMatrix2D((w / 2.0, h / 2.0), angle_deg, scale)
    warped = cv2.warpAffine(
        base, mat, (w, h), borderMode=cv2.BORDER_CONSTANT, borderValue=(245, 245, 245)
    )
    adjusted = np.clip(warped.astype(np.float32) * brightness, 0, 255).astype(np.uint8)
    return adjusted


def ensure_phase2_assets(config: dict) -> tuple[Path, list[Path], Path]:
    """Generate sample plate, 5-angle logos, and sample virtual gate MP4 if missing."""
    plate_path = ROOT_DIR / config.get("test_plate_image", "qa/assets/sample_plate.jpg")
    plate_path.parent.mkdir(parents=True, exist_ok=True)
    if not plate_path.exists():
        cv2.imwrite(str(plate_path), _render_plate_image(config.get("expected_plate_text", "MH12AB1234")))

    base_logo = _render_company_logo_base()
    variants = [
        (0.0, 1.00, 1.00),
        (-12.0, 1.00, 0.96),
        (12.0, 1.00, 0.96),
        (4.0, 0.78, 1.02),
        (-5.0, 1.05, 0.90),
    ]
    logo_paths: list[Path] = []
    for idx, rel in enumerate(config.get("test_logo_images", [])):
        lp = ROOT_DIR / rel
        lp.parent.mkdir(parents=True, exist_ok=True)
        if not lp.exists():
            ang, br, sc = variants[idx % len(variants)]
            cv2.imwrite(str(lp), _make_angle_variant(base_logo, ang, br, sc))
        logo_paths.append(lp)

    video_path = ROOT_DIR / "qa" / "assets" / "sample_gate.mp4"
    if not video_path.exists():
        fourcc = cv2.VideoWriter_fourcc(*"mp4v")
        writer = cv2.VideoWriter(str(video_path), fourcc, 15.0, (640, 360))
        for i in range(30):
            frame = np.full((360, 640, 3), 210, dtype=np.uint8)
            cv2.rectangle(frame, (0, 250), (640, 360), (70, 75, 82), -1)
            # Moving vehicle silhouette
            shift = min(i * 4, 80)
            cv2.rectangle(frame, (180, 90 + shift // 3), (460, 270 + shift // 3), (55, 70, 95), -1)
            cv2.putText(
                frame,
                f"GATE LIVE FRAME {i+1}",
                (20, 35),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.7,
                (20, 30, 40),
                2,
            )
            writer.write(frame)
        writer.release()

    return plate_path, logo_paths, video_path


def is_port_open(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        return sock.connect_ex((host, port)) == 0


def wait_for_server(base_url: str, timeout: float = 25.0) -> bool:
    deadline = time.monotonic() + timeout
    with httpx.Client(trust_env=False, timeout=2.0) as client:
        while time.monotonic() < deadline:
            try:
                resp = client.get(f"{base_url}/health")
                if resp.status_code == 200:
                    return True
            except httpx.HTTPError:
                pass
            time.sleep(0.3)
    return False


class WSCollector:
    """Background WebSocket listener capturing live scan_event and barrier_status frames."""

    def __init__(self, ws_url: str) -> None:
        self.ws_url = ws_url
        self.events: list[tuple[float, dict[str, Any]]] = []
        self.connected_event = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.error: str | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        if not self.connected_event.wait(timeout=8.0):
            raise RuntimeError(f"WebSocket failed to connect: {self.error}")

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=3.0)

    def _run(self) -> None:
        async def _listen() -> None:
            try:
                async with websockets.connect(self.ws_url, proxy=None) as ws:
                    first = json.loads(await asyncio.wait_for(ws.recv(), timeout=5.0))
                    self.events.append((time.monotonic(), first))
                    self.connected_event.set()
                    while not self._stop.is_set():
                        try:
                            raw = await asyncio.wait_for(ws.recv(), timeout=0.3)
                            self.events.append((time.monotonic(), json.loads(raw)))
                        except asyncio.TimeoutError:
                            continue
            except Exception as exc:
                self.error = str(exc)
                self.connected_event.set()

        asyncio.run(_listen())

    def wait_for_scan_event(
        self,
        expected_status: str,
        scan_log_id: int,
        dispatch_ref_t: float,
        timeout: float = 1.0,
    ) -> tuple[dict[str, Any], float]:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            for ts, payload in list(self.events):
                if (
                    payload.get("event") == "scan_event"
                    and payload.get("scan_log_id") == scan_log_id
                    and payload.get("scan_status") == expected_status
                ):
                    return payload, max(0.0, ts - dispatch_ref_t)
            time.sleep(0.02)
        raise AssertionError(
            f"Did not receive WebSocket scan_event={expected_status} (id={scan_log_id}) within {timeout}s. "
            f"Received: {[str(p.get('event')) + ':' + str(p.get('scan_status')) + '#' + str(p.get('scan_log_id')) for _, p in self.events]}"
        )


class QARunner:
    def __init__(self, base_url: str, config: dict) -> None:
        self.base_url = base_url.rstrip("/")
        self.config = config
        self.client = httpx.Client(base_url=self.base_url, timeout=30.0, trust_env=False)
        self.results: list[tuple[str, bool, str]] = []
        self.token: str | None = None

    def close(self) -> None:
        self.client.close()

    def auth_headers(self) -> dict[str, str]:
        assert self.token, "Missing JWT token"
        return {"Authorization": f"Bearer {self.token}"}

    def run_check(self, name: str, fn: Callable[[], str]) -> None:
        try:
            detail = fn()
            self.results.append((name, True, detail))
        except Exception as exc:
            self.results.append((name, False, str(exc)))

    def print_report(self) -> bool:
        print("\n" + "=" * 84)
        print("PHASE 2 AUTOMATED QA REPORT")
        print("=" * 84)
        print(f"{'Status':<10} | {'Check':<36} | {'Details'}")
        print("-" * 84)
        all_passed = True
        for name, passed, detail in self.results:
            tag = "[PASS]" if passed else "[FAIL]"
            if not passed:
                all_passed = False
            print(f"{tag:<10} | {name:<36} | {detail}")
        print("-" * 84)
        passed_count = sum(1 for _, ok, _ in self.results if ok)
        print(f"Summary: {passed_count}/{len(self.results)} checks passed.")
        print("=" * 84 + "\n")
        return all_passed


def main() -> int:
    config = load_qa_config()
    plate_path, logo_paths, video_path = ensure_phase2_assets(config)
    base_url = config["server_url"].rstrip("/")
    parsed = urlparse(base_url)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or (443 if parsed.scheme == "https" else 80)

    proc: subprocess.Popen | None = None
    temp_dir: Path | None = None
    server_log_file = None

    if not is_port_open(host, port):
        if host not in ("127.0.0.1", "localhost"):
            print(f"ERROR: Target server {base_url} is not reachable.")
            return 1
        temp_dir = Path(tempfile.mkdtemp(prefix="anpr_qa_phase2_"))
        env = os.environ.copy()
        env["ANPR_DATA_DIR"] = str(temp_dir / "data")
        env["ANPR_STORAGE_DIR"] = str(temp_dir / "storage")
        env["ANPR_JWT_SECRET"] = "qa-ephemeral-secret-key-for-phase2"
        server_log_path = temp_dir / "server.log"
        server_log_file = server_log_path.open("w", encoding="utf-8")
        proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "app.main:app",
                "--host",
                host,
                "--port",
                str(port),
            ],
            cwd=str(ROOT_DIR / "backend"),
            env=env,
            stdout=server_log_file,
            stderr=subprocess.STDOUT,
        )
        if not wait_for_server(base_url, timeout=25.0):
            proc.kill()
            proc.wait(timeout=3)
            server_log_file.close()
            print(server_log_path.read_text(encoding="utf-8", errors="replace"), flush=True)
            shutil.rmtree(temp_dir, ignore_errors=True)
            return 1

    qa = QARunner(base_url, config)
    ws_collector: WSCollector | None = None

    try:
        # Bootstrap auth + test records
        setup_status = qa.client.get("/api/auth/setup-status").json()
        if setup_status.get("needs_setup"):
            r = qa.client.post(
                "/api/auth/setup",
                json={"username": "gateadmin", "password": "StrongEdgePassword!2026"},
            )
            assert r.status_code == 201, r.text
            qa.token = r.json()["access_token"]
        else:
            r = qa.client.post(
                "/api/auth/login",
                json={"username": "gateadmin", "password": "StrongEdgePassword!2026"},
            )
            assert r.status_code == 200, r.text
            qa.token = r.json()["access_token"]

        expected_plate = config.get("expected_plate_text", "MH12AB1234")
        qa.client.post(
            "/api/vehicles",
            headers=qa.auth_headers(),
            json={
                "plate_number": expected_plate,
                "flat_number": "B-202",
                "owner_name": "Authorized Fleet Driver",
                "company_name": "Acme Fleet",
                "vehicle_type": "SUV",
            },
        )

        comp_resp = qa.client.post(
            "/api/companies",
            headers=qa.auth_headers(),
            json={"name": "Acme Fleet", "description": "QA 5-Angle Logo"},
        )
        assert comp_resp.status_code == 201, comp_resp.text
        comp_id = comp_resp.json()["id"]
        up_resp = qa.client.post(
            f"/api/companies/{comp_id}/images",
            headers=qa.auth_headers(),
            files=[("files", (p.name, p.read_bytes(), "image/jpeg")) for p in logo_paths[:5]],
        )
        assert up_resp.status_code == 201, up_resp.text
        assert all(img["has_embedding"] for img in up_resp.json()["images"]), "Embeddings not pre-computed"

        # Choose camera source: try qa_config camera_rtsp_url or virtual file:// gate video
        cam_source = config.get("camera_rtsp_url", "webcam://0")
        cam_resp = qa.client.post(
            "/api/cameras",
            headers=qa.auth_headers(),
            json={
                "name": "QA Gate Camera",
                "source_url": cam_source,
                "gate_name": "Gate 1",
                "barrier_driver": config.get("barrier_mode", "MOCK"),
                "cooldown_seconds": 10,
            },
        )
        assert cam_resp.status_code == 201, cam_resp.text
        cam_id = cam_resp.json()["id"]

        probe = qa.client.post(f"/api/cameras/{cam_id}/test", headers=qa.auth_headers()).json()
        if not probe.get("reachable"):
            # Fallback to bundled virtual file:// camera when no physical webcam is attached
            rel_vid = video_path.relative_to(ROOT_DIR).as_posix()
            qa.client.put(
                f"/api/cameras/{cam_id}",
                headers=qa.auth_headers(),
                json={"source_url": f"file://{rel_vid}"},
            )

        # Wait briefly for background OCR model warmup before latency checks
        warmup_deadline = time.monotonic() + 25.0
        while time.monotonic() < warmup_deadline:
            h = qa.client.get("/health").json()
            if h.get("ocr_ready"):
                break
            time.sleep(0.25)

        # Create a second camera with background motion loop paused for deterministic simulate-scan + cooldown tests
        sim_cam_resp = qa.client.post(
            "/api/cameras",
            headers=qa.auth_headers(),
            json={
                "name": "QA Simulate Gate",
                "source_url": f"file://{video_path.relative_to(ROOT_DIR).as_posix()}",
                "gate_name": "Gate 2 (Test Lab)",
                "is_active": False,
                "barrier_driver": config.get("barrier_mode", "MOCK"),
                "cooldown_seconds": 10,
            },
        )
        assert sim_cam_resp.status_code == 201, sim_cam_resp.text
        sim_cam_id = sim_cam_resp.json()["id"]

        # Start WebSocket collector
        ws_scheme = "wss" if parsed.scheme == "https" else "ws"
        ws_url = f"{ws_scheme}://{parsed.netloc}/ws/events?token={qa.token}"
        ws_collector = WSCollector(ws_url)
        ws_collector.start()

        ws_latencies: dict[str, float] = {}

        def check_camera_frame_and_mjpeg_proxy() -> str:
            unauth = qa.client.get(f"/api/cameras/{cam_id}/snapshot")
            assert unauth.status_code == 401, f"Snapshot allowed without auth: {unauth.status_code}"

            test_res = qa.client.post(f"/api/cameras/{cam_id}/test", headers=qa.auth_headers())
            assert test_res.status_code == 200 and test_res.json().get("reachable") is True, test_res.text

            snap = qa.client.get(
                f"/api/cameras/{cam_id}/snapshot?overlay=true",
                headers=qa.auth_headers(),
            )
            assert snap.status_code == 200 and snap.content.startswith(b"\xff\xd8"), "Invalid JPEG snapshot"

            with qa.client.stream(
                "GET",
                f"/api/cameras/{cam_id}/stream?max_frames=2&overlay=true",
                headers=qa.auth_headers(),
            ) as stream_resp:
                assert stream_resp.status_code == 200
                ctype = stream_resp.headers.get("content-type", "")
                assert "multipart/x-mixed-replace" in ctype, f"Bad stream content-type: {ctype}"
                raw = stream_resp.read()
                assert b"--frame" in raw and b"\xff\xd8" in raw, "MJPEG stream missing frame bytes"
            return f"Snapshot ({len(snap.content)}B) + MJPEG stream ({len(raw)}B) verified"

        def check_plate_ocr_authorized() -> str:
            qa.client.post(f"/api/test/reset-cooldown/{sim_cam_id}", headers=qa.auth_headers())
            t_start = time.monotonic()
            resp = qa.client.post(
                "/api/test/simulate-scan",
                headers=qa.auth_headers(),
                data={"camera_id": str(sim_cam_id), "apply_rois": "false"},
                files={"image": (plate_path.name, plate_path.read_bytes(), "image/jpeg")},
            )
            t_done = time.monotonic()
            assert resp.status_code == 200, resp.text
            data = resp.json()
            assert data["scan_status"] == "AUTHORIZED_PLATE", f"Expected AUTHORIZED_PLATE, got {data}"
            assert data["detected_text"] == expected_plate, f"Expected {expected_plate}, got {data}"
            assert data["barrier_status"] == "OPEN", f"Expected barrier OPEN, got {data}"

            ws_evt, ws_delay = ws_collector.wait_for_scan_event(
                "AUTHORIZED_PLATE", data["scan_log_id"], t_done, timeout=1.0
            )
            ws_latencies["AUTHORIZED_PLATE"] = ws_delay
            assert ws_evt["barrier_status"] == "OPEN"
            return (
                f"OCR={data['detected_text']} ({data['confidence']:.2f}) -> Barrier OPEN "
                f"(scan={(t_done - t_start)*1000:.0f}ms, WS={ws_delay*1000:.0f}ms)"
            )

        def check_5_angle_logo_authorized() -> str:
            qa.client.post(f"/api/test/reset-cooldown/{sim_cam_id}", headers=qa.auth_headers())
            qa.client.post(f"/api/barrier/{sim_cam_id}/close", headers=qa.auth_headers())

            # Query with a slightly rotated & brightness-shifted variation of the company logo
            base = cv2.imread(str(logo_paths[0]))
            assert base is not None
            query_img = _make_angle_variant(base, angle_deg=7.5, brightness=0.92, scale=0.95)
            ok, buf = cv2.imencode(".jpg", query_img)
            assert ok

            t_start = time.monotonic()
            resp = qa.client.post(
                "/api/test/simulate-scan",
                headers=qa.auth_headers(),
                data={"camera_id": str(sim_cam_id), "apply_rois": "false"},
                files={"image": ("windshield_logo_query.jpg", buf.tobytes(), "image/jpeg")},
            )
            t_done = time.monotonic()
            assert resp.status_code == 200, resp.text
            data = resp.json()
            assert data["scan_status"] == "AUTHORIZED_LOGO", f"Expected AUTHORIZED_LOGO, got {data}"
            assert data["matched_company"] == "Acme Fleet", f"Wrong company: {data}"
            assert data["barrier_status"] == "OPEN", f"Expected barrier OPEN, got {data}"

            ws_evt, ws_delay = ws_collector.wait_for_scan_event(
                "AUTHORIZED_LOGO", data["scan_log_id"], t_done, timeout=1.0
            )
            ws_latencies["AUTHORIZED_LOGO"] = ws_delay
            assert ws_evt["matched_company"] == "Acme Fleet"
            return (
                f"Logo={data['matched_company']} (sim={data['confidence']:.2f}) -> Barrier OPEN "
                f"(scan={(t_done - t_start)*1000:.0f}ms, WS={ws_delay*1000:.0f}ms)"
            )

        def check_denied_and_cooldown() -> str:
            qa.client.post(f"/api/test/reset-cooldown/{sim_cam_id}", headers=qa.auth_headers())
            qa.client.post(f"/api/barrier/{sim_cam_id}/close", headers=qa.auth_headers())

            unauth_plate_img = _render_plate_image("KA05ZZ9999")
            ok, buf = cv2.imencode(".jpg", unauth_plate_img)
            assert ok

            t_start = time.monotonic()
            resp = qa.client.post(
                "/api/test/simulate-scan",
                headers=qa.auth_headers(),
                data={"camera_id": str(sim_cam_id), "apply_rois": "false"},
                files={"image": ("unauth_plate.jpg", buf.tobytes(), "image/jpeg")},
            )
            t_done = time.monotonic()
            assert resp.status_code == 200, resp.text
            data = resp.json()
            assert data["scan_status"] == "DENIED", f"Expected DENIED, got {data}"
            assert data["barrier_status"] == "CLOSED", f"Expected barrier CLOSED, got {data}"

            ws_evt, ws_delay = ws_collector.wait_for_scan_event(
                "DENIED", data["scan_log_id"], t_done, timeout=1.0
            )
            ws_latencies["DENIED"] = ws_delay
            assert ws_evt["barrier_status"] == "CLOSED"

            # Immediate repeat MUST be blocked by cooldown
            repeat = qa.client.post(
                "/api/test/simulate-scan",
                headers=qa.auth_headers(),
                data={"camera_id": str(sim_cam_id), "apply_rois": "false"},
                files={"image": ("unauth_plate_repeat.jpg", buf.tobytes(), "image/jpeg")},
            )
            assert repeat.status_code == 200
            rep_data = repeat.json()
            assert rep_data.get("cooldown_blocked") is True, f"Cooldown did not block repeat: {rep_data}"
            return (
                f"Unauthorized=DENIED, Barrier=CLOSED (scan={(t_done - t_start)*1000:.0f}ms, "
                f"WS={ws_delay*1000:.0f}ms), repeat blocked ({rep_data.get('cooldown_remaining_seconds')}s left)"
            )

        def check_websocket_sla_and_auth() -> str:
            # Verify unauthenticated WebSocket is rejected
            async def _unauth_ws() -> bool:
                raw_ws_url = f"{ws_scheme}://{parsed.netloc}/ws/events"
                try:
                    async with websockets.connect(raw_ws_url, proxy=None) as ws:
                        await ws.recv()
                        return False
                except Exception:
                    return True

            rejected = asyncio.run(_unauth_ws())
            assert rejected, "Unauthenticated WebSocket connection was not rejected"
            assert "AUTHORIZED_PLATE" in ws_latencies and "AUTHORIZED_LOGO" in ws_latencies
            assert "DENIED" in ws_latencies
            max_lat = max(ws_latencies.values())
            assert max_lat < 1.0, f"WS latency exceeded 1.0s: {ws_latencies}"
            summary = ", ".join(f"{k}={v*1000:.0f}ms" for k, v in ws_latencies.items())
            return f"Unauth WS rejected; all events <1s ({summary})"

        def check_manual_override_and_logs() -> str:
            o = qa.client.post(f"/api/barrier/{sim_cam_id}/open", headers=qa.auth_headers())
            assert o.status_code == 200 and o.json()["status"] == "OPEN"
            c = qa.client.post(f"/api/barrier/{sim_cam_id}/close", headers=qa.auth_headers())
            assert c.status_code == 200 and c.json()["status"] == "CLOSED"

            scans = qa.client.get("/api/scans?limit=10", headers=qa.auth_headers())
            assert scans.status_code == 200 and len(scans.json()) >= 3
            snap_url = scans.json()[0]["snapshot_url"]
            snap = qa.client.get(snap_url, headers=qa.auth_headers())
            assert snap.status_code == 200 and snap.content.startswith(b"\xff\xd8")

            audits = qa.client.get("/api/audit-logs?limit=10", headers=qa.auth_headers())
            assert audits.status_code == 200
            actions = {a["action"] for a in audits.json()}
            assert "MANUAL_BARRIER_OPEN" in actions and "MANUAL_BARRIER_CLOSE" in actions
            return f"{len(scans.json())} scan logs + snapshots + manual override audit logs verified"

        qa.run_check("Camera Frame & MJPEG Proxy", check_camera_frame_and_mjpeg_proxy)
        qa.run_check("Plate OCR -> Barrier OPEN", check_plate_ocr_authorized)
        qa.run_check("5-Angle Logo -> Barrier OPEN", check_5_angle_logo_authorized)
        qa.run_check("DENIED + Barrier CLOSED + Cooldown", check_denied_and_cooldown)
        qa.run_check("WebSocket Auth & <1s Delivery", check_websocket_sla_and_auth)
        qa.run_check("Manual Override, Scans & Audits", check_manual_override_and_logs)

        ok = qa.print_report()
        return 0 if ok else 1
    finally:
        if ws_collector is not None:
            ws_collector.stop()
        qa.close()
        if proc is not None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        if server_log_file is not None:
            server_log_file.close()
        if temp_dir is not None:
            shutil.rmtree(temp_dir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
