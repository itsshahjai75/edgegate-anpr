"""Phase 4 & 5 Automated QA Gate: Flutter Analyze, Mobile-Backend Schema Parity, Deploy & Desktop Packager."""

from __future__ import annotations

import asyncio
import json
import os
import py_compile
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
import websockets
import yaml


ROOT_DIR = Path(__file__).resolve().parent.parent
MOBILE_DIR = ROOT_DIR / "mobile"
DEPLOY_DIR = ROOT_DIR / "deploy"
DESKTOP_DIR = ROOT_DIR / "desktop"
QA_CONFIG_PATH = Path(__file__).resolve().parent / "qa_config.json"


def load_qa_config() -> dict:
    with QA_CONFIG_PATH.open("r", encoding="utf-8") as f:
        return json.load(f)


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


class QARunner:
    def __init__(self) -> None:
        self.results: list[tuple[str, bool, str]] = []

    def run_check(self, name: str, fn: Callable[[], str]) -> None:
        try:
            detail = fn()
            self.results.append((name, True, detail))
        except Exception as exc:
            self.results.append((name, False, str(exc)))

    def print_report(self) -> bool:
        print("\n" + "=" * 86)
        print("PHASE 4 & 5 AUTOMATED QA REPORT")
        print("=" * 86)
        print(f"{'Status':<10} | {'Check':<38} | {'Details'}")
        print("-" * 86)
        all_passed = True
        for name, passed, detail in self.results:
            tag = "[PASS]" if passed else "[FAIL]"
            if not passed:
                all_passed = False
            print(f"{tag:<10} | {name:<38} | {detail}")
        print("-" * 86)
        passed_count = sum(1 for _, ok, _ in self.results if ok)
        print(f"Summary: {passed_count}/{len(self.results)} checks passed.")
        print("=" * 86 + "\n")
        return all_passed


def find_flutter_bin() -> str:
    candidates = [
        r"C:\flutter\src\bin\flutter.bat",
        shutil.which("flutter") or "",
    ]
    for c in candidates:
        if c and Path(c).exists():
            return c
    raise RuntimeError("Flutter binary not found on system")


def main() -> int:
    qa = QARunner()
    config = load_qa_config()
    base_url = config["server_url"].rstrip("/")
    parsed = urlparse(base_url)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or (443 if parsed.scheme == "https" else 80)

    def check_flutter_analyze() -> str:
        flutter_bin = find_flutter_bin()
        res = subprocess.run(
            [flutter_bin, "analyze", "--no-pub"],
            cwd=str(MOBILE_DIR),
            capture_output=True,
            text=True,
            timeout=120,
        )
        out = (res.stdout + "\n" + res.stderr).strip()
        assert res.returncode == 0, f"flutter analyze failed:\n{out}"
        return "flutter analyze exited 0 (0 issues found)"

    def check_mobile_files_and_manifest() -> str:
        required = [
            MOBILE_DIR / "pubspec.yaml",
            MOBILE_DIR / "android" / "app" / "src" / "main" / "AndroidManifest.xml",
            MOBILE_DIR / "lib" / "main.dart",
            MOBILE_DIR / "lib" / "models" / "anpr_models.dart",
            MOBILE_DIR / "lib" / "services" / "api_service.dart",
            MOBILE_DIR / "lib" / "services" / "ws_service.dart",
            MOBILE_DIR / "lib" / "services" / "notification_service.dart",
            MOBILE_DIR / "lib" / "widgets" / "proxied_mjpeg_view.dart",
            MOBILE_DIR / "lib" / "screens" / "setup_wizard_screen.dart",
            MOBILE_DIR / "lib" / "screens" / "login_screen.dart",
            MOBILE_DIR / "lib" / "screens" / "dashboard_screen.dart",
            MOBILE_DIR / "lib" / "screens" / "vehicles_screen.dart",
            MOBILE_DIR / "lib" / "screens" / "companies_screen.dart",
            MOBILE_DIR / "lib" / "screens" / "cameras_screen.dart",
            MOBILE_DIR / "lib" / "screens" / "settings_screen.dart",
        ]
        missing = [str(p.relative_to(ROOT_DIR)) for p in required if not p.is_file()]
        assert not missing, f"Missing mobile files: {missing}"
        manifest = (MOBILE_DIR / "android" / "app" / "src" / "main" / "AndroidManifest.xml").read_text(encoding="utf-8")
        assert 'usesCleartextTraffic="true"' in manifest, "AndroidManifest missing local LAN cleartext permission"
        assert "POST_NOTIFICATIONS" in manifest, "AndroidManifest missing POST_NOTIFICATIONS"
        return f"All {len(required)} Flutter files + Android LAN/Notification permissions present"

    def check_deploy_and_desktop_packaging() -> str:
        deploy_files = [
            DEPLOY_DIR / "start.sh",
            DEPLOY_DIR / "start.bat",
            DEPLOY_DIR / "Dockerfile",
            DEPLOY_DIR / "docker-compose.yml",
            DEPLOY_DIR / "cloudflared-config.yml.template",
            ROOT_DIR / "README.md",
        ]
        desktop_files = [
            DESKTOP_DIR / "launcher.py",
            DESKTOP_DIR / "edgegate.spec",
            DESKTOP_DIR / "installer.iss",
            DESKTOP_DIR / "build_windows.bat",
            DESKTOP_DIR / "build_mac.sh",
        ]
        for f in deploy_files + desktop_files:
            assert f.is_file(), f"Missing Phase 5 file: {f}"

        compose_data = yaml.safe_load((DEPLOY_DIR / "docker-compose.yml").read_text(encoding="utf-8"))
        assert "services" in compose_data and "edgegate-anpr" in compose_data["services"]
        assert "cloudflared" in compose_data["services"]

        cf_data = yaml.safe_load((DEPLOY_DIR / "cloudflared-config.yml.template").read_text(encoding="utf-8"))
        assert "ingress" in cf_data and len(cf_data["ingress"]) >= 2

        py_compile.compile(str(DESKTOP_DIR / "launcher.py"), doraise=True)
        return "Deploy scripts, Docker/Cloudflared YAML, README, and Desktop launcher verified"

    if "--skip-flutter" not in sys.argv:
        qa.run_check("Flutter Analyze (0 Errors)", check_flutter_analyze)
    qa.run_check("Mobile App Structure & Permissions", check_mobile_files_and_manifest)
    qa.run_check("Deploy, Tunnel & Desktop Packager", check_deploy_and_desktop_packaging)

    # 4. Verify live backend API + WebSocket schema parity with Mobile models
    proc: subprocess.Popen | None = None
    temp_dir: Path | None = None
    server_log_file = None
    client = httpx.Client(base_url=base_url, timeout=25.0, trust_env=False)

    try:
        if not is_port_open(host, port):
            temp_dir = Path(tempfile.mkdtemp(prefix="anpr_qa_phase4_5_"))
            env = os.environ.copy()
            env["ANPR_DATA_DIR"] = str(temp_dir / "data")
            env["ANPR_STORAGE_DIR"] = str(temp_dir / "storage")
            env["ANPR_JWT_SECRET"] = "qa-ephemeral-secret-key-for-phase4-5"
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
                raise RuntimeError(server_log_path.read_text(encoding="utf-8", errors="replace"))

        def check_mobile_api_and_ws_schema_parity() -> str:
            setup_res = client.get("/api/auth/setup-status")
            assert setup_res.status_code == 200
            setup_json = setup_res.json()
            assert {"needs_setup", "user_count"}.issubset(setup_json.keys())

            if setup_json["needs_setup"]:
                auth = client.post(
                    "/api/auth/setup",
                    json={"username": "mobileadmin", "password": "MobilePassword!2026"},
                )
                assert auth.status_code == 201
            else:
                auth = client.post(
                    "/api/auth/login",
                    json={"username": "mobileadmin", "password": "MobilePassword!2026"},
                )
                assert auth.status_code == 200
            auth_json = auth.json()
            assert {"access_token", "user"}.issubset(auth_json.keys())
            assert {"id", "username", "role", "is_active"}.issubset(auth_json["user"].keys())
            token = auth_json["access_token"]
            headers = {"Authorization": f"Bearer {token}"}

            health_json = client.get("/health").json()
            assert {"status", "wal_active", "ocr_ready", "cpu_percent", "memory_percent"}.issubset(
                health_json.keys()
            )

            v_json = client.post(
                "/api/vehicles",
                headers=headers,
                json={"plate_number": "DL01CA9999", "flat_number": "M-404", "owner_name": "Mobile Test"},
            ).json()
            assert {"id", "plate_number", "owner_name", "is_active"}.issubset(v_json.keys())

            c_json = client.post(
                "/api/companies",
                headers=headers,
                json={"name": "Mobile Corp", "description": "Mobile parity"},
            ).json()
            assert {"id", "name", "is_active", "image_count", "images"}.issubset(c_json.keys())

            cam_json = client.post(
                "/api/cameras",
                headers=headers,
                json={
                    "name": "Mobile Gate Cam",
                    "source_url": "file://qa/assets/sample_gate.mp4",
                    "gate_name": "Mobile Gate",
                    "is_active": False,
                },
            ).json()
            assert {
                "id",
                "name",
                "source_url",
                "gate_name",
                "is_active",
                "plate_roi",
                "windshield_roi",
                "cooldown_seconds",
                "barrier_driver",
            }.issubset(cam_json.keys())

            b_list = client.get("/api/barrier/status", headers=headers).json()
            assert len(b_list) >= 1 and {"camera_id", "status", "driver"}.issubset(b_list[0].keys())

            s_json = client.get("/api/settings", headers=headers).json()
            assert {
                "barrier_mode",
                "simulation_mode",
                "default_cooldown_seconds",
                "webhook_url",
                "fcm_enabled",
            }.issubset(s_json.keys())

            # Check WS handshake payload parity with mobile WsService
            ws_scheme = "wss" if parsed.scheme == "https" else "ws"
            ws_url = f"{ws_scheme}://{parsed.netloc}/ws/events?token={token}"

            async def _ws_check() -> dict:
                async with websockets.connect(ws_url, proxy=None) as ws:
                    msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=5.0))
                    return msg

            ws_msg = asyncio.run(_ws_check())
            assert ws_msg.get("event") == "connected" and "barriers" in ws_msg
            return "All Mobile Dart model schemas & WS events match live backend responses"

        qa.run_check("Mobile-Backend Schema & WS Parity", check_mobile_api_and_ws_schema_parity)
        ok = qa.print_report()
        return 0 if ok else 1
    finally:
        client.close()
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
