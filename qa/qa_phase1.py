"""Phase 1 Automated QA Gate: Backend Core, SQLite WAL, Auth, and CRUD."""

from __future__ import annotations

import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse

import httpx
from PIL import Image, ImageDraw


ROOT_DIR = Path(__file__).resolve().parent.parent
QA_CONFIG_PATH = Path(__file__).resolve().parent / "qa_config.json"


def load_qa_config() -> dict:
    with QA_CONFIG_PATH.open("r", encoding="utf-8") as f:
        return json.load(f)


def ensure_sample_assets(config: dict) -> list[Path]:
    """Ensure sample logo images exist for upload testing."""
    logo_paths: list[Path] = []
    colors = [
        (34, 139, 230),
        (40, 167, 69),
        (255, 193, 7),
        (220, 53, 69),
        (111, 66, 193),
    ]
    for idx, rel_path in enumerate(config.get("test_logo_images", [])):
        path = ROOT_DIR / rel_path
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            img = Image.new("RGB", (240, 160), color=(245, 247, 250))
            draw = ImageDraw.Draw(img)
            c = colors[idx % len(colors)]
            draw.ellipse([60, 20, 180, 140], fill=c, outline=(20, 20, 20), width=4)
            draw.rectangle([95, 65, 145, 95], fill=(255, 255, 255))
            img.save(path, format="JPEG", quality=90)
        logo_paths.append(path)
    return logo_paths


def is_port_open(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        return sock.connect_ex((host, port)) == 0


def wait_for_server(base_url: str, timeout: float = 20.0) -> bool:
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


def make_dummy_jpeg_bytes(color: tuple[int, int, int] = (200, 50, 50)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (120, 80), color=color).save(buf, format="JPEG")
    return buf.getvalue()


class QARunner:
    def __init__(self, base_url: str, config: dict) -> None:
        self.base_url = base_url.rstrip("/")
        self.config = config
        self.client = httpx.Client(
            base_url=self.base_url, timeout=15.0, trust_env=False
        )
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
        print("\n" + "=" * 78)
        print("PHASE 1 AUTOMATED QA REPORT")
        print("=" * 78)
        print(f"{'Status':<10} | {'Check':<34} | {'Details'}")
        print("-" * 78)
        all_passed = True
        for name, passed, detail in self.results:
            tag = "[PASS]" if passed else "[FAIL]"
            if not passed:
                all_passed = False
            print(f"{tag:<10} | {name:<34} | {detail}")
        print("-" * 78)
        passed_count = sum(1 for _, ok, _ in self.results if ok)
        print(f"Summary: {passed_count}/{len(self.results)} checks passed.")
        print("=" * 78 + "\n")
        return all_passed


def main() -> int:
    config = load_qa_config()
    logo_paths = ensure_sample_assets(config)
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
        temp_dir = Path(tempfile.mkdtemp(prefix="anpr_qa_phase1_"))
        env = os.environ.copy()
        env["ANPR_DATA_DIR"] = str(temp_dir / "data")
        env["ANPR_STORAGE_DIR"] = str(temp_dir / "storage")
        env["ANPR_JWT_SECRET"] = "qa-ephemeral-secret-key-for-phase1"
        backend_dir = ROOT_DIR / "backend"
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
            cwd=str(backend_dir),
            env=env,
            stdout=server_log_file,
            stderr=subprocess.STDOUT,
        )
        if not wait_for_server(base_url, timeout=20.0):
            proc.kill()
            proc.wait(timeout=3)
            server_log_file.close()
            out = server_log_path.read_text(encoding="utf-8", errors="replace")
            print(f"ERROR: Failed to start backend server.\n{out}", flush=True)
            shutil.rmtree(temp_dir, ignore_errors=True)
            return 1

    qa = QARunner(base_url, config)
    try:
        def check_health() -> str:
            r = qa.client.get("/health")
            assert r.status_code == 200, f"Expected 200, got {r.status_code}: {r.text}"
            data = r.json()
            assert data.get("status") == "ok", f"Bad status: {data}"
            assert data.get("wal_active") is True, f"WAL not active: {data}"
            assert data.get("journal_mode") == "wal", f"Expected wal, got {data.get('journal_mode')}"
            return f"200 OK, journal_mode={data['journal_mode']}"

        def check_unauth_rejected() -> str:
            endpoints = [
                ("GET", "/api/vehicles"),
                ("GET", "/api/companies"),
                ("GET", "/api/cameras"),
                ("GET", "/api/settings"),
                ("GET", "/api/auth/me"),
            ]
            for method, path in endpoints:
                r = qa.client.request(method, path)
                assert r.status_code == 401, f"{method} {path} returned {r.status_code}, expected 401"
            bad = qa.client.get("/api/vehicles", headers={"Authorization": "Bearer invalid.jwt.token"})
            assert bad.status_code == 401, f"Bad JWT returned {bad.status_code}, expected 401"
            return "All protected routes return 401 without valid JWT"

        def check_first_time_setup() -> str:
            status_resp = qa.client.get("/api/auth/setup-status")
            assert status_resp.status_code == 200
            assert status_resp.json()["needs_setup"] is True, "DB is not empty for setup check"

            r1 = qa.client.post(
                "/api/auth/setup",
                json={"username": "gateadmin", "password": "StrongEdgePassword!2026"},
            )
            assert r1.status_code == 201, f"Setup failed: {r1.status_code} {r1.text}"
            payload = r1.json()
            assert payload.get("access_token"), "Missing access_token from setup"
            qa.token = payload["access_token"]

            r2 = qa.client.post(
                "/api/auth/setup",
                json={"username": "secondadmin", "password": "AnotherPassword!2026"},
            )
            assert r2.status_code == 403, f"Duplicate setup expected 403, got {r2.status_code}"
            return "Initial admin created (201), duplicate setup blocked (403)"

        def check_login_and_me() -> str:
            bad = qa.client.post(
                "/api/auth/login",
                json={"username": "gateadmin", "password": "WrongPassword"},
            )
            assert bad.status_code == 401, f"Wrong password expected 401, got {bad.status_code}"

            ok = qa.client.post(
                "/api/auth/login",
                json={"username": "gateadmin", "password": "StrongEdgePassword!2026"},
            )
            assert ok.status_code == 200, f"Login failed: {ok.status_code} {ok.text}"
            qa.token = ok.json()["access_token"]

            me = qa.client.get("/api/auth/me", headers=qa.auth_headers())
            assert me.status_code == 200 and me.json()["username"] == "gateadmin"
            return "JWT login succeeded and /api/auth/me verified"

        def check_vehicles_crud() -> str:
            expected_plate = config.get("expected_plate_text", "MH12AB1234")
            raw_plate = f"{expected_plate[:2].lower()}-{expected_plate[2:]}"
            create = qa.client.post(
                "/api/vehicles",
                headers=qa.auth_headers(),
                json={
                    "plate_number": raw_plate,
                    "flat_number": "QA-101",
                    "owner_name": "QA Test Driver",
                    "company_name": "Acme Logistics",
                    "vehicle_type": "SUV",
                },
            )
            assert create.status_code == 201, f"Create vehicle failed: {create.status_code} {create.text}"
            vid = create.json()["id"]
            assert create.json()["plate_number"] == expected_plate, "Plate normalization failed"

            lst = qa.client.get(
                f"/api/vehicles?search={expected_plate[:4]}",
                headers=qa.auth_headers(),
            )
            assert lst.status_code == 200 and any(v["id"] == vid for v in lst.json())

            upd = qa.client.put(
                f"/api/vehicles/{vid}",
                headers=qa.auth_headers(),
                json={"owner_name": "QA Updated Driver"},
            )
            assert upd.status_code == 200 and upd.json()["owner_name"] == "QA Updated Driver"

            tog = qa.client.patch(f"/api/vehicles/{vid}/toggle", headers=qa.auth_headers())
            assert tog.status_code == 200 and tog.json()["is_active"] is False

            dele = qa.client.delete(f"/api/vehicles/{vid}", headers=qa.auth_headers())
            assert dele.status_code == 200

            gone = qa.client.get(f"/api/vehicles/{vid}", headers=qa.auth_headers())
            assert gone.status_code == 404
            return f"Created ({expected_plate}), searched, updated, toggled, deleted"

        def check_companies_and_5_logos() -> str:
            c_resp = qa.client.post(
                "/api/companies",
                headers=qa.auth_headers(),
                json={"name": "Acme Fleet Corp", "description": "5-angle logo test"},
            )
            assert c_resp.status_code == 201, f"Create company failed: {c_resp.status_code} {c_resp.text}"
            cid = c_resp.json()["id"]

            upload_files = []
            for p in logo_paths[:5]:
                upload_files.append(("files", (p.name, p.read_bytes(), "image/jpeg")))

            up_resp = qa.client.post(
                f"/api/companies/{cid}/images",
                headers=qa.auth_headers(),
                files=upload_files,
            )
            assert up_resp.status_code == 201, f"Upload 5 logos failed: {up_resp.status_code} {up_resp.text}"
            comp_data = up_resp.json()
            assert comp_data["image_count"] == 5, f"Expected 5 images, got {comp_data['image_count']}"

            sixth_resp = qa.client.post(
                f"/api/companies/{cid}/images",
                headers=qa.auth_headers(),
                files=[("files", ("logo_6.jpg", make_dummy_jpeg_bytes(), "image/jpeg"))],
            )
            assert sixth_resp.status_code == 400, f"6th logo expected 400, got {sixth_resp.status_code}"

            first_img = comp_data["images"][0]
            unauth_img = qa.client.get(first_img["file_url"])
            assert unauth_img.status_code == 401, "Logo image URL must require auth"

            auth_img = qa.client.get(first_img["file_url"], headers=qa.auth_headers())
            assert auth_img.status_code == 200 and len(auth_img.content) > 100

            del_img = qa.client.delete(
                f"/api/companies/{cid}/images/{first_img['id']}",
                headers=qa.auth_headers(),
            )
            assert del_img.status_code == 200

            get_comp = qa.client.get(f"/api/companies/{cid}", headers=qa.auth_headers())
            assert get_comp.status_code == 200 and get_comp.json()["image_count"] == 4

            del_comp = qa.client.delete(f"/api/companies/{cid}", headers=qa.auth_headers())
            assert del_comp.status_code == 200

            gone_comp = qa.client.get(f"/api/companies/{cid}", headers=qa.auth_headers())
            assert gone_comp.status_code == 404
            return "5-image upload, 6th-image rejection (400), auth file fetch, delete passed"

        def check_cameras_crud() -> str:
            cam_resp = qa.client.post(
                "/api/cameras",
                headers=qa.auth_headers(),
                json={
                    "name": "Gate 1 Entry",
                    "source_url": config.get("camera_rtsp_url", "webcam://0"),
                    "gate_name": "North Boom Barrier",
                    "barrier_driver": config.get("barrier_mode", "MOCK"),
                    "plate_roi": {"x": 0.15, "y": 0.55, "w": 0.7, "h": 0.35},
                    "windshield_roi": {"x": 0.2, "y": 0.1, "w": 0.6, "h": 0.35},
                },
            )
            assert cam_resp.status_code == 201, f"Create camera failed: {cam_resp.status_code} {cam_resp.text}"
            cam_id = cam_resp.json()["id"]

            roi_resp = qa.client.patch(
                f"/api/cameras/{cam_id}/roi",
                headers=qa.auth_headers(),
                json={"plate_roi": {"x": 0.2, "y": 0.6, "w": 0.6, "h": 0.3}},
            )
            assert roi_resp.status_code == 200
            assert roi_resp.json()["plate_roi"]["x"] == 0.2

            upd_resp = qa.client.put(
                f"/api/cameras/{cam_id}",
                headers=qa.auth_headers(),
                json={"cooldown_seconds": 15},
            )
            assert upd_resp.status_code == 200 and upd_resp.json()["cooldown_seconds"] == 15

            del_resp = qa.client.delete(f"/api/cameras/{cam_id}", headers=qa.auth_headers())
            assert del_resp.status_code == 200

            gone = qa.client.get(f"/api/cameras/{cam_id}", headers=qa.auth_headers())
            assert gone.status_code == 404
            return "Camera create, ROI patch, update, and delete passed"

        def check_settings_and_rate_limit() -> str:
            s_get = qa.client.get("/api/settings", headers=qa.auth_headers())
            assert s_get.status_code == 200
            s_put = qa.client.put(
                "/api/settings",
                headers=qa.auth_headers(),
                json={
                    "barrier_mode": config.get("barrier_mode", "MOCK"),
                    "default_cooldown_seconds": 12,
                },
            )
            assert s_put.status_code == 200 and s_put.json()["default_cooldown_seconds"] == 12

            # Verify rate limiting on /auth/login using an isolated forwarded IP
            got_429 = False
            for _ in range(15):
                rl = qa.client.post(
                    "/auth/login",
                    headers={"X-Forwarded-For": "10.200.200.99"},
                    json={"username": "gateadmin", "password": "WrongPassword"},
                )
                if rl.status_code == 429:
                    got_429 = True
                    break
            assert got_429, "Expected 429 Too Many Requests on repeated /auth/login attempts"
            return "Settings CRUD + /auth/login rate limiter (429) verified"

        qa.run_check("Health & SQLite WAL", check_health)
        qa.run_check("JWT Rejects Unauthorized (401)", check_unauth_rejected)
        qa.run_check("First-Time Setup & 403 Block", check_first_time_setup)
        qa.run_check("Login & Token Verification", check_login_and_me)
        qa.run_check("Vehicles CRUD & Normalization", check_vehicles_crud)
        qa.run_check("Companies & 5-Angle Logo CRUD", check_companies_and_5_logos)
        qa.run_check("Cameras & ROI CRUD", check_cameras_crud)
        qa.run_check("Settings & Login Rate Limit", check_settings_and_rate_limit)

        ok = qa.print_report()
        return 0 if ok else 1
    finally:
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
