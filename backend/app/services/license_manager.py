"""Hardware-Locked Ed25519 IP & AMC License Manager (100% Offline Verification)."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import platform
import subprocess
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric import ed25519

from app.config import DATA_DIR, ensure_directories


# Public verification key only — private signing key resides strictly in vendor tools/
VENDOR_PUBLIC_KEY_B64 = "Sqn77xeW0xIeJy37wQRJy62ftkjrAJn/PfaLL8kgEL0="
TRIAL_DAYS = 14


def _read_windows_hardware_tokens() -> list[str]:
    tokens: list[str] = []
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"SOFTWARE\Microsoft\Cryptography",
        ) as key:
            val, _ = winreg.QueryValueEx(key, "MachineGuid")
            if val:
                tokens.append(str(val).strip())
    except Exception:
        pass
    try:
        out = subprocess.check_output(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "(Get-CimInstance Win32_ComputerSystemProduct).UUID",
            ],
            text=True,
            timeout=3,
            creationflags=0x08000000,
        ).strip()
        if out and out != "FFFFFFFF-FFFF-FFFF-FFFF-FFFFFFFFFFFF":
            tokens.append(out)
    except Exception:
        pass
    return tokens


def _read_macos_hardware_tokens() -> list[str]:
    tokens: list[str] = []
    try:
        out = subprocess.check_output(
            ["ioreg", "-rd1", "-c", "IOPlatformExpertDevice"],
            text=True,
            timeout=3,
        )
        for line in out.splitlines():
            if "IOPlatformUUID" in line:
                parts = line.split('"')
                if len(parts) >= 4:
                    tokens.append(parts[-2].strip())
                    break
    except Exception:
        pass
    return tokens


def get_machine_fingerprint() -> str:
    """Stable hardware ID preserved across uninstall + reinstall on the same client PC."""
    system = platform.system()
    tokens: list[str] = [system, platform.machine()]
    if system == "Windows":
        tokens.extend(_read_windows_hardware_tokens())
    elif system == "Darwin":
        tokens.extend(_read_macos_hardware_tokens())
    else:
        etc_id = Path("/etc/machine-id")
        if etc_id.is_file():
            tokens.append(etc_id.read_text(encoding="utf-8", errors="ignore").strip())
    if len(tokens) <= 2:
        tokens.append(str(uuid.getnode()))
    digest = hashlib.sha256("|".join(tokens).encode("utf-8")).hexdigest().upper()
    return f"EG-{digest[:16]}"


class LicenseManager:
    """Verifies hardware-bound Ed25519 AMC licenses and tracks anti-tamper watermarks."""

    def __init__(self) -> None:
        self._pub_key = ed25519.Ed25519PublicKey.from_public_bytes(
            base64.b64decode(VENDOR_PUBLIC_KEY_B64)
        )

    @staticmethod
    def _license_file_path() -> Path:
        ensure_directories()
        return DATA_DIR / "license.lic"

    @staticmethod
    def _watermark_file_path() -> Path:
        ensure_directories()
        return DATA_DIR / ".license_state.json"

    def _check_and_update_watermark(self) -> tuple[bool, datetime]:
        now = datetime.now(timezone.utc)
        wm_path = self._watermark_file_path()
        state: dict[str, Any] = {}
        if wm_path.is_file():
            try:
                state = json.loads(wm_path.read_text(encoding="utf-8"))
            except Exception:
                state = {}

        first_seen_raw = state.get("first_seen_utc")
        last_seen_raw = state.get("last_seen_utc")
        clock_tampered = False

        if last_seen_raw:
            try:
                last_seen = datetime.fromisoformat(last_seen_raw)
                if now + timedelta(minutes=15) < last_seen:
                    clock_tampered = True
            except ValueError:
                pass

        if not first_seen_raw:
            state["first_seen_utc"] = now.isoformat()
        state["last_seen_utc"] = now.isoformat()
        try:
            wm_path.write_text(json.dumps(state), encoding="utf-8")
        except OSError:
            pass

        try:
            first_seen = datetime.fromisoformat(state["first_seen_utc"])
        except Exception:
            first_seen = now
        return clock_tampered, first_seen

    def verify_license_token(self, token_text: str) -> tuple[bool, dict[str, Any], str]:
        """Verify signed license string `<base64url_payload>.<base64url_sig>`."""
        cleaned = (token_text or "").strip()
        if "." not in cleaned:
            return False, {}, "Invalid license format (missing signature)"
        b64_payload, b64_sig = cleaned.split(".", 1)
        try:
            # Pad base64 safely
            payload_bytes = base64.urlsafe_b64decode(b64_payload + "=" * (-len(b64_payload) % 4))
            sig_bytes = base64.urlsafe_b64decode(b64_sig + "=" * (-len(b64_sig) % 4))
            self._pub_key.verify(sig_bytes, payload_bytes)
            payload = json.loads(payload_bytes.decode("utf-8"))
        except (InvalidSignature, Exception):
            return False, {}, "License signature verification failed (tampered or invalid key)"

        machine_id = get_machine_fingerprint()
        licensed_machine = str(payload.get("machine_id") or "").strip().upper()
        if licensed_machine and licensed_machine != "*" and licensed_machine != machine_id:
            return (
                False,
                payload,
                f"Hardware mismatch: license belongs to {licensed_machine}, this PC is {machine_id}",
            )

        exp_raw = str(payload.get("amc_valid_until") or "").strip()
        if exp_raw:
            try:
                exp_dt = datetime.fromisoformat(exp_raw.replace("Z", "+00:00"))
                if exp_dt.tzinfo is None:
                    exp_dt = exp_dt.replace(tzinfo=timezone.utc)
                if datetime.now(timezone.utc) > exp_dt:
                    return False, payload, f"AMC expired on {exp_dt.date().isoformat()}"
            except ValueError:
                return False, payload, "Invalid AMC expiry date in license"

        return True, payload, "Active AMC License verified"

    def activate_license(self, token_text: str) -> dict[str, Any]:
        ok, payload, msg = self.verify_license_token(token_text)
        if not ok:
            raise ValueError(msg)
        self._license_file_path().write_text(token_text.strip(), encoding="utf-8")
        return self.get_status()

    def get_status(self) -> dict[str, Any]:
        machine_id = get_machine_fingerprint()
        clock_tampered, first_seen = self._check_and_update_watermark()
        lic_path = self._license_file_path()
        strict_mode = os.getenv("ANPR_REQUIRE_LICENSE", "0") == "1"

        if lic_path.is_file():
            raw = lic_path.read_text(encoding="utf-8", errors="ignore")
            ok, payload, msg = self.verify_license_token(raw)
            if clock_tampered:
                ok = False
                msg = "System clock rollback detected; please restore correct date/time"
            return {
                "machine_id": machine_id,
                "status": "ACTIVE" if ok else "EXPIRED_OR_INVALID",
                "valid": ok,
                "message": msg,
                "client_name": payload.get("client_name", ""),
                "amc_valid_until": payload.get("amc_valid_until", ""),
                "max_cameras": payload.get("max_cameras", 16),
                "strict_mode": strict_mode,
            }

        trial_end = first_seen + timedelta(days=TRIAL_DAYS)
        remaining_days = max(0, (trial_end - datetime.now(timezone.utc)).days)
        trial_ok = (not clock_tampered) and (datetime.now(timezone.utc) <= trial_end) and (not strict_mode)
        return {
            "machine_id": machine_id,
            "status": "TRIAL" if trial_ok else "ACTIVATION_REQUIRED",
            "valid": trial_ok,
            "message": (
                f"Evaluation mode ({remaining_days} days left). Activate hardware-locked AMC key in Settings."
                if trial_ok
                else "AMC License activation required for this machine."
            ),
            "client_name": "Evaluation",
            "amc_valid_until": trial_end.date().isoformat(),
            "max_cameras": 16,
            "strict_mode": strict_mode,
        }


license_manager = LicenseManager()
