"""Application configuration and directory management."""

from __future__ import annotations

import json
import os
import secrets
import socket
import sys
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("ANPR_DATA_DIR", str(BASE_DIR / "data")))
STORAGE_DIR = Path(os.getenv("ANPR_STORAGE_DIR", str(BASE_DIR / "storage")))
LOGS_DIR = Path(os.getenv("ANPR_LOGS_DIR", str(BASE_DIR / "logs")))
LOGOS_DIR = STORAGE_DIR / "logos"
SNAPSHOTS_DIR = STORAGE_DIR / "snapshots"
DEFAULT_UNCOMMON_PORT = 18472


def ensure_directories() -> None:
    """Create persistent data, media storage, and standalone trace log directories."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    LOGOS_DIR.mkdir(parents=True, exist_ok=True)
    SNAPSHOTS_DIR.mkdir(parents=True, exist_ok=True)


def get_lan_ip() -> str:
    """Best-effort detection of the Edge PC's active LAN IPv4 address."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(0.25)
            s.connect(("192.168.1.1", 80))
            ip = s.getsockname()[0]
            if ip and not ip.startswith("127."):
                return ip
    except OSError:
        pass
    try:
        ip = socket.gethostbyname(socket.gethostname())
        if ip and not ip.startswith("127."):
            return ip
    except OSError:
        pass
    return "127.0.0.1"


def get_jwt_secret() -> str:
    """Return JWT signing key from env or auto-generated local secret file."""
    env_secret = os.getenv("ANPR_JWT_SECRET", "").strip()
    if env_secret:
        return env_secret

    ensure_directories()
    secret_file = DATA_DIR / ".jwt_secret"
    if secret_file.exists():
        stored = secret_file.read_text(encoding="utf-8").strip()
        if stored:
            return stored

    generated = secrets.token_urlsafe(48)
    secret_file.write_text(generated, encoding="utf-8")
    return generated


def load_central_version() -> tuple[str, str]:
    """Read single-source version & build_date from root/bundled VERSION.json."""
    candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "VERSION.json")
    candidates.extend([BASE_DIR.parent / "VERSION.json", BASE_DIR / "VERSION.json"])
    for path in candidates:
        if path.is_file():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                return str(data["version"]).strip(), str(data["build_date"]).strip()
            except Exception:
                pass
    return "2.1.8", "2026-12-28"


_CENTRAL_VERSION, _CENTRAL_BUILD_DATE = load_central_version()


class Settings:
    """Runtime settings for the Edge ANPR backend."""

    APP_NAME: str = "Autonomous Edge ANPR & Barrier System"
    APP_VERSION: str = _CENTRAL_VERSION
    BUILD_DATE: str = _CENTRAL_BUILD_DATE
    HOST: str = os.getenv("ANPR_HOST", "0.0.0.0")
    PORT: int = int(os.getenv("ANPR_PORT", str(DEFAULT_UNCOMMON_PORT)))

    @property
    def database_url(self) -> str:
        default_db = (DATA_DIR / "anpr.db").resolve().as_posix()
        return os.getenv("ANPR_DATABASE_URL", f"sqlite:///{default_db}")

    @property
    def jwt_secret(self) -> str:
        return get_jwt_secret()

    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = int(
        os.getenv("ANPR_TOKEN_EXPIRE_MINUTES", "1440")
    )
    LOGIN_RATE_LIMIT: int = int(os.getenv("ANPR_LOGIN_RATE_LIMIT", "10"))
    LOGIN_RATE_WINDOW_SECONDS: int = int(
        os.getenv("ANPR_LOGIN_RATE_WINDOW_SECONDS", "60")
    )
    MAX_LOGOS_PER_COMPANY: int = 5


settings = Settings()
