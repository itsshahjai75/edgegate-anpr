"""Secure, internet-proof optional Cloudflare Tunnel (Token Domain + Zero-Config Quick HTTPS URL)."""

from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any, Optional

import httpx

from app.config import BASE_DIR, DATA_DIR, ensure_directories, settings
from app.database import SessionLocal
from app.models import SystemSetting, User
from app.services.trace_logger import trace_logger


TOKEN_PATTERN = re.compile(r"^[A-Za-z0-9_\-=.]{20,2048}$")
HOSTNAME_PATTERN = re.compile(
    r"^(https?://)?[A-Za-z0-9.-]+\.[A-Za-z]{2,}(:\d{1,5})?(/.*)?$"
)
TRYCLOUDFLARE_RE = re.compile(r"(https://[a-zA-Z0-9\-]+\.trycloudflare\.com)")


def _mask_token(token: str) -> str:
    if not token:
        return ""
    if len(token) <= 12:
        return "****"
    return f"{token[:6]}...{token[-4:]}"


class TunnelManager:
    """Manages an optional outbound Cloudflare Tunnel pointing strictly to 127.0.0.1:<port>."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._proc: Optional[subprocess.Popen[str]] = None
        self._reader_thread: Optional[threading.Thread] = None
        self._recent_logs: deque[str] = deque(maxlen=40)
        self._last_error: Optional[str] = None
        self._mode: str = "token"  # "token" | "quick"
        self._quick_url: str = ""

    @property
    def token_file(self) -> Path:
        return DATA_DIR / ".cloudflared_token"

    def find_cloudflared_binary(self) -> Optional[str]:
        exe_name = "cloudflared.exe" if platform.system() == "Windows" else "cloudflared"
        candidates = [
            os.getenv("ANPR_CLOUDFLARED_BIN", "").strip(),
            shutil.which("cloudflared") or "",
            str(DATA_DIR / "bin" / exe_name),
            str(BASE_DIR.parent / "deploy" / exe_name),
            r"C:\Program Files\cloudflared\cloudflared.exe",
            r"C:\Program Files (x86)\cloudflared\cloudflared.exe",
            "/usr/local/bin/cloudflared",
            "/usr/bin/cloudflared",
        ]
        for c in candidates:
            if c and Path(c).is_file():
                return str(Path(c).resolve())
        return None

    def install_binary(self) -> dict[str, Any]:
        """Download official cloudflared binary into DATA_DIR/bin for 1-click remote internet access."""
        existing = self.find_cloudflared_binary()
        if existing:
            return self.get_status()

        sys_name = platform.system()
        arch = platform.machine().lower()
        if sys_name == "Windows":
            dl_url = "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe"
            dest = DATA_DIR / "bin" / "cloudflared.exe"
        elif sys_name == "Linux":
            suffix = "arm64" if ("arm" in arch or "aarch64" in arch) else "amd64"
            dl_url = f"https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-{suffix}"
            dest = DATA_DIR / "bin" / "cloudflared"
        else:
            raise RuntimeError(
                "Automatic binary install supports Windows and Linux. On macOS, run: brew install cloudflared"
            )

        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp_dest = dest.with_suffix(".downloading")
        try:
            with httpx.Client(follow_redirects=True, timeout=90.0) as client:
                with client.stream("GET", dl_url) as resp:
                    resp.raise_for_status()
                    with open(tmp_dest, "wb") as fh:
                        for chunk in resp.iter_bytes(chunk_size=65536):
                            if chunk:
                                fh.write(chunk)
            if not tmp_dest.is_file() or tmp_dest.stat().st_size < 1_000_000:
                raise RuntimeError("Downloaded cloudflared binary appears incomplete.")
            tmp_dest.replace(dest)
            if sys_name != "Windows":
                os.chmod(dest, 0o755)
            trace_logger.log("TUNNEL", f"Installed official cloudflared binary to {dest}")
            self._last_error = None
            return self.get_status()
        except Exception as exc:
            if tmp_dest.exists():
                tmp_dest.unlink(missing_ok=True)
            self._last_error = f"Download failed: {exc}"
            raise RuntimeError(self._last_error) from exc

    def _read_token(self) -> str:
        env_tok = os.getenv("CLOUDFLARE_TUNNEL_TOKEN", "").strip()
        if env_tok:
            return env_tok
        if self.token_file.is_file():
            return self.token_file.read_text(encoding="utf-8").strip()
        return ""

    def save_token(self, token: str) -> None:
        cleaned = (token or "").strip()
        if not cleaned:
            if self.token_file.exists():
                self.token_file.unlink()
            return
        if not TOKEN_PATTERN.match(cleaned):
            raise ValueError(
                "Invalid Cloudflare tunnel token format (expected 20+ token characters without spaces)."
            )
        ensure_directories()
        self.token_file.write_text(cleaned, encoding="utf-8")
        try:
            os.chmod(self.token_file, 0o600)
        except OSError:
            pass

    def _get_db_state(self) -> tuple[bool, str, bool, str]:
        """Return (enabled, public_hostname, setup_completed, mode)."""
        enabled = False
        hostname = ""
        setup_completed = False
        mode = "token"
        with SessionLocal() as db:
            setup_completed = db.query(User).count() > 0
            rows = (
                db.query(SystemSetting)
                .filter(
                    SystemSetting.key.in_(
                        ["cloudflare_enabled", "cloudflare_public_hostname", "cloudflare_mode"]
                    )
                )
                .all()
            )
            for row in rows:
                try:
                    val = json.loads(row.value)
                except Exception:
                    val = row.value
                if row.key == "cloudflare_enabled":
                    enabled = bool(val)
                elif row.key == "cloudflare_public_hostname":
                    hostname = str(val or "").strip()
                elif row.key == "cloudflare_mode":
                    m = str(val or "token").strip().lower()
                    if m in ("token", "quick"):
                        mode = m
        return enabled, hostname, setup_completed, mode

    def save_config(
        self,
        *,
        enabled: Optional[bool] = None,
        public_hostname: Optional[str] = None,
        tunnel_token: Optional[str] = None,
        clear_token: bool = False,
    ) -> dict[str, Any]:
        if clear_token:
            self.stop()
            self.save_token("")
        elif tunnel_token is not None and tunnel_token.strip():
            self.save_token(tunnel_token.strip())

        if public_hostname is not None:
            cleaned_host = public_hostname.strip()
            if cleaned_host and not HOSTNAME_PATTERN.match(cleaned_host):
                raise ValueError(
                    "Invalid hostname/URL. Example: https://gate.yourdomain.com"
                )
            if cleaned_host and not cleaned_host.startswith(("http://", "https://")):
                cleaned_host = f"https://{cleaned_host}"
            self._upsert_setting("cloudflare_public_hostname", cleaned_host)

        if enabled is not None:
            self._upsert_setting("cloudflare_enabled", bool(enabled))
            if enabled:
                self._upsert_setting("cloudflare_mode", "token")
                self.start()
            else:
                self.stop()

        return self.get_status()

    @staticmethod
    def _upsert_setting(key: str, value: Any) -> None:
        serialized = json.dumps(value)
        with SessionLocal() as db:
            row = db.query(SystemSetting).filter(SystemSetting.key == key).first()
            if row:
                row.value = serialized
            else:
                db.add(SystemSetting(key=key, value=serialized))
            db.commit()

    def start_if_enabled(self) -> None:
        enabled, _, setup_completed, mode = self._get_db_state()
        if not enabled or not setup_completed or not self.find_cloudflared_binary():
            return
        try:
            if mode == "quick":
                self.start_quick()
            elif self._read_token():
                self.start()
        except Exception as exc:
            trace_logger.log(
                "TUNNEL",
                f"Auto-start skipped/failed (edge offline mode unaffected): {exc}",
                level="WARN",
            )

    def start_quick(self) -> dict[str, Any]:
        """Start an instant zero-config Quick Tunnel (https://*.trycloudflare.com) without requiring an account."""
        self.stop()
        _, _, setup_completed, _ = self._get_db_state()
        if not setup_completed:
            raise RuntimeError(
                "Security block: Create the Admin account in First-Time Setup before enabling remote internet access."
            )
        binary = self.find_cloudflared_binary()
        if not binary:
            with self._lock:
                self._last_error = "cloudflared binary not installed. Click 'Auto-Install cloudflared' first."
                err_msg = self._last_error
            raise RuntimeError(err_msg)

        local_target = f"http://127.0.0.1:{settings.PORT}"
        creationflags = 0x08000000 if os.name == "nt" else 0
        # Try HTTP/2 (TCP 443) first so ISP/router UDP-7844 QUIC blocks never cause silent failures
        for proto in ("http2", "auto"):
            with self._lock:
                self._recent_logs.clear()
                self._last_error = None
                self._quick_url = ""
                self._mode = "quick"
                proc_ref = subprocess.Popen(
                    [binary, "tunnel", "--no-autoupdate", "--protocol", proto, "--url", local_target],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    creationflags=creationflags,
                )
                self._proc = proc_ref
                self._reader_thread = threading.Thread(
                    target=self._pump_output,
                    args=(proc_ref, ""),
                    name="cloudflared-quick-reader",
                    daemon=True,
                )
                self._reader_thread.start()

            deadline = time.monotonic() + 12.0
            while time.monotonic() < deadline:
                with self._lock:
                    if self._quick_url:
                        break
                    exited = proc_ref.poll() is not None
                if exited:
                    break
                time.sleep(0.25)

            with self._lock:
                found_url = bool(self._quick_url)
                exited = proc_ref.poll() is not None

            if found_url:
                break
            if exited and proto == "http2":
                continue
            if not found_url and exited:
                break
            if proto == "auto":
                break
            if proc_ref.poll() is None:
                try:
                    proc_ref.terminate()
                    proc_ref.wait(timeout=2.0)
                except Exception:
                    pass

        with self._lock:
            final_url = self._quick_url
            logs_tail = list(self._recent_logs)[-4:]
            err_hint = self._last_error or (" | ".join(logs_tail) if logs_tail else "")
            proc_ref = self._proc
            rc = proc_ref.poll() if proc_ref is not None else None
            if not final_url and proc_ref is not None and rc is not None:
                self._proc = None

        if not final_url:
            detail = (
                "Cloudflare Quick Tunnel failed to establish a public URL"
                + (f" (exit code {rc})" if rc is not None else "")
                + (f": {err_hint}" if err_hint else ". Check internet access, firewall/antivirus, or try a Token Tunnel.")
            )
            with self._lock:
                self._last_error = detail[:400]
                err_out = self._last_error
            self._upsert_setting("cloudflare_enabled", False)
            trace_logger.log("TUNNEL", err_out, level="ERROR")
            raise RuntimeError(err_out)

        self._upsert_setting("cloudflare_mode", "quick")
        self._upsert_setting("cloudflare_enabled", True)
        self._upsert_setting("cloudflare_public_hostname", final_url)
        trace_logger.log("TUNNEL", f"Instant internet tunnel ready: {final_url} -> 127.0.0.1:{settings.PORT}")
        return self.get_status()

    def start(self) -> dict[str, Any]:
        with self._lock:
            if self._proc is not None and self._proc.poll() is None:
                return self._build_status_locked()

            enabled, hostname, setup_completed, _ = self._get_db_state()
            if not setup_completed:
                raise RuntimeError(
                    "Security block: Create the Admin account in First-Time Setup before enabling public Cloudflare Tunnel."
                )

            binary = self.find_cloudflared_binary()
            if not binary:
                self._last_error = (
                    "cloudflared binary not found. Click 'Auto-Install cloudflared' in Settings."
                )
                trace_logger.log("TUNNEL", self._last_error, level="WARN")
                raise RuntimeError(self._last_error)

            token = self._read_token()
            if not token:
                self._last_error = "Cloudflare tunnel token is not configured (or use Instant Quick URL instead)."
                raise RuntimeError(self._last_error)

            local_target = f"http://127.0.0.1:{settings.PORT}"
            # Pass TUNNEL_TOKEN via environment variable (never CLI flags) so it stays hidden from process listings.
            env = os.environ.copy()
            env["TUNNEL_TOKEN"] = token

            creationflags = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW on Windows
            self._recent_logs.clear()
            self._last_error = None
            self._quick_url = ""
            self._mode = "token"
            self._proc = subprocess.Popen(
                [binary, "tunnel", "--no-autoupdate", "--url", local_target, "run"],
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=creationflags,
            )
            self._reader_thread = threading.Thread(
                target=self._pump_output,
                args=(self._proc, token),
                name="cloudflared-log-reader",
                daemon=True,
            )
            self._reader_thread.start()
            trace_logger.log(
                "TUNNEL",
                f"Started cloudflared tunnel -> local_target={local_target} "
                f"hostname={hostname or 'dashboard-managed'} pid={self._proc.pid}",
            )
            proc_ref = self._proc

        # Verify cloudflared does not exit immediately due to invalid token or network failure
        time.sleep(1.5)
        with self._lock:
            rc = proc_ref.poll()
            if rc is not None:
                logs_tail = list(self._recent_logs)[-4:]
                err_hint = self._last_error or (" | ".join(logs_tail) if logs_tail else f"exit code {rc}")
                self._proc = None
                self._last_error = f"Cloudflare Tunnel exited immediately (code={rc}): {err_hint}"[:400]
                trace_logger.log("TUNNEL", self._last_error, level="ERROR")
                raise RuntimeError(self._last_error)
            return self._build_status_locked()

    def _pump_output(self, proc: subprocess.Popen[str], secret_token: str) -> None:
        if proc.stdout is None:
            return
        for raw_line in proc.stdout:
            line = raw_line.strip()
            if not line:
                continue
            if secret_token and secret_token in line:
                line = line.replace(secret_token, "***REDACTED***")
            m = TRYCLOUDFLARE_RE.search(line)
            if m:
                with self._lock:
                    self._quick_url = m.group(1)
            with self._lock:
                self._recent_logs.append(line)
            low_line = line.lower()
            if "err" in low_line or "error" in low_line or "failed" in low_line or "unable to" in low_line:
                with self._lock:
                    self._last_error = line[:300]
                trace_logger.log("TUNNEL", line[:300], level="WARN")
        rc = proc.poll()
        trace_logger.log("TUNNEL", f"cloudflared exited with code={rc}")

    def stop(self) -> dict[str, Any]:
        with self._lock:
            proc = self._proc
            self._proc = None
            self._quick_url = ""
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=4.0)
            except subprocess.TimeoutExpired:
                proc.kill()
            trace_logger.log("TUNNEL", "Stopped cloudflared tunnel cleanly")
        self._upsert_setting("cloudflare_enabled", False)
        return self.get_status()

    def _build_status_locked(self) -> dict[str, Any]:
        enabled, hostname, setup_completed, db_mode = self._get_db_state()
        binary = self.find_cloudflared_binary()
        token = self._read_token()
        running = self._proc is not None and self._proc.poll() is None
        active_url = self._quick_url or hostname
        return {
            "installed": binary is not None,
            "binary_path": binary,
            "running": running,
            "enabled": enabled,
            "mode": self._mode if running else db_mode,
            "quick_url": self._quick_url,
            "active_url": active_url,
            "setup_completed": setup_completed,
            "has_token": bool(token),
            "masked_token": _mask_token(token),
            "public_hostname": hostname,
            "local_target": f"http://127.0.0.1:{settings.PORT}",
            "last_error": self._last_error,
            "recent_logs": list(self._recent_logs),
        }

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            return self._build_status_locked()


tunnel_manager = TunnelManager()
