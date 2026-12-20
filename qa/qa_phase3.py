"""Phase 3 Automated QA Gate: React Production Build + Static Serving + API/WS Integration."""

from __future__ import annotations

import asyncio
import json
import os
import re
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

import httpx
import websockets


ROOT_DIR = Path(__file__).resolve().parent.parent
WEB_DIR = ROOT_DIR / "web"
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


class WSCollector:
    def __init__(self, ws_url: str) -> None:
        self.ws_url = ws_url
        self.events: list[dict[str, Any]] = []
        self.connected = threading.Event()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.error: str | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        if not self.connected.wait(timeout=8.0):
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
                    self.events.append(first)
                    self.connected.set()
                    while not self._stop.is_set():
                        try:
                            raw = await asyncio.wait_for(ws.recv(), timeout=0.3)
                            self.events.append(json.loads(raw))
                        except asyncio.TimeoutError:
                            continue
            except Exception as exc:
                self.error = str(exc)
                self.connected.set()

        asyncio.run(_listen())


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
        print("\n" + "=" * 84)
        print("PHASE 3 AUTOMATED QA REPORT")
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
    qa = QARunner()
    config = load_qa_config()
    base_url = config["server_url"].rstrip("/")
    parsed = urlparse(base_url)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or (443 if parsed.scheme == "https" else 80)

    # 1. Production Build Check (runs before server startup so FastAPI serves fresh dist/)
    def check_vite_production_build() -> str:
        npm_bin = "npm.cmd" if os.name == "nt" else "npm"
        res = subprocess.run(
            [npm_bin, "run", "build"],
            cwd=str(WEB_DIR),
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert res.returncode == 0, f"npm run build failed:\n{res.stdout}\n{res.stderr}"
        dist_index = WEB_DIR / "dist" / "index.html"
        assert dist_index.is_file(), "web/dist/index.html missing after build"
        assets = list((WEB_DIR / "dist" / "assets").glob("*"))
        assert any(a.suffix == ".js" for a in assets), "Built JS bundle missing"
        assert any(a.suffix == ".css" for a in assets), "Built CSS bundle missing"
        return f"npm run build exited 0 ({len(assets)} asset files generated)"

    qa.run_check("React Vite Production Build", check_vite_production_build)

    proc: subprocess.Popen | None = None
    temp_dir: Path | None = None
    server_log_file = None
    ws_collector: WSCollector | None = None
    client = httpx.Client(base_url=base_url, timeout=30.0, trust_env=False)

    try:
        if not is_port_open(host, port):
            temp_dir = Path(tempfile.mkdtemp(prefix="anpr_qa_phase3_"))
            env = os.environ.copy()
            env["ANPR_DATA_DIR"] = str(temp_dir / "data")
            env["ANPR_STORAGE_DIR"] = str(temp_dir / "storage")
            env["ANPR_JWT_SECRET"] = "qa-ephemeral-secret-key-for-phase3"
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

        def check_single_port_spa_serving() -> str:
            r = client.get("/")
            assert r.status_code == 200, f"GET / returned {r.status_code}"
            assert '<div id="root"></div>' in r.text, "Missing React root mount in index.html"

            # Verify referenced JS and CSS assets load with 200 OK
            asset_paths = re.findall(r'(?:src|href)="(/assets/[^"]+)"', r.text)
            assert len(asset_paths) >= 2, f"Expected JS/CSS assets in HTML, found: {asset_paths}"
            for ap in asset_paths:
                ar = client.get(ap)
                assert ar.status_code == 200, f"Asset {ap} returned {ar.status_code}"

            # Verify API 404 is not hijacked by SPA fallback
            api_404 = client.get("/api/does-not-exist")
            assert api_404.status_code == 404, f"Expected 404 on unknown API route, got {api_404.status_code}"
            return f"Single-port SPA served at / with {len(asset_paths)} verified assets"

        def check_web_wizard_and_api_ws_integration() -> str:
            setup_status = client.get("/api/auth/setup-status").json()
            if setup_status.get("needs_setup"):
                s = client.post(
                    "/api/auth/setup",
                    json={"username": "webadmin", "password": "WebClientPassword!2026"},
                )
                assert s.status_code == 201, s.text
                token = s.json()["access_token"]
            else:
                l = client.post(
                    "/api/auth/login",
                    json={"username": "webadmin", "password": "WebClientPassword!2026"},
                )
                assert l.status_code == 200, l.text
                token = l.json()["access_token"]

            headers = {"Authorization": f"Bearer {token}"}

            # Guided Setup Step 2: Camera + Test + ROI Patch
            cam = client.post(
                "/api/cameras",
                headers=headers,
                json={
                    "name": "Web Gate 1",
                    "source_url": "file://qa/assets/sample_gate.mp4",
                    "gate_name": "Client Main Gate",
                    "is_active": False,
                    "barrier_driver": config.get("barrier_mode", "MOCK"),
                },
            )
            assert cam.status_code == 201, cam.text
            cam_id = cam.json()["id"]

            roi = client.patch(
                f"/api/cameras/{cam_id}/roi",
                headers=headers,
                json={
                    "plate_roi": {"x": 0.12, "y": 0.52, "w": 0.76, "h": 0.36},
                    "windshield_roi": {"x": 0.22, "y": 0.12, "w": 0.56, "h": 0.32},
                },
            )
            assert roi.status_code == 200

            # Guided Setup Step 3: Settings
            st = client.put(
                "/api/settings",
                headers=headers,
                json={"barrier_mode": "MOCK", "simulation_mode": True, "default_cooldown_seconds": 10},
            )
            assert st.status_code == 200

            # Connect WebSocket just like useEventStream.js does
            ws_scheme = "wss" if parsed.scheme == "https" else "ws"
            ws_collector_local = WSCollector(f"{ws_scheme}://{parsed.netloc}/ws/events?token={token}")
            ws_collector_local.start()
            try:
                # Register plate & run Test Lab simulate-scan
                expected_plate = config.get("expected_plate_text", "MH12AB1234")
                client.post(
                    "/api/vehicles",
                    headers=headers,
                    json={"plate_number": expected_plate, "flat_number": "W-303", "owner_name": "Web UI Driver"},
                )
                plate_img = (ROOT_DIR / config["test_plate_image"]).read_bytes()
                sim = client.post(
                    "/api/test/simulate-scan",
                    headers=headers,
                    data={"camera_id": str(cam_id), "apply_rois": "false", "bypass_cooldown": "true"},
                    files={"image": ("sample_plate.jpg", plate_img, "image/jpeg")},
                )
                assert sim.status_code == 200 and sim.json()["scan_status"] == "AUTHORIZED_PLATE", sim.text

                deadline = time.monotonic() + 2.0
                got_scan = False
                while time.monotonic() < deadline:
                    if any(
                        e.get("event") == "scan_event" and e.get("scan_log_id") == sim.json()["scan_log_id"]
                        for e in ws_collector_local.events
                    ):
                        got_scan = True
                        break
                    time.sleep(0.05)
                assert got_scan, "Web client WebSocket did not receive scan_event"
            finally:
                ws_collector_local.stop()

            return "Setup Wizard -> Camera/ROI -> Settings -> Test Lab -> Live WebSocket verified"

        qa.run_check("Single-Port FastAPI SPA Serving", check_single_port_spa_serving)
        qa.run_check("Web Wizard, API & WebSocket Flow", check_web_wizard_and_api_ws_integration)

        ok = qa.print_report()
        return 0 if ok else 1
    finally:
        if ws_collector is not None:
            ws_collector.stop()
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
