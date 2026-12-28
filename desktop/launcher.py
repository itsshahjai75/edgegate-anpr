"""Zero-CLI Desktop App Launcher for EdgeGate ANPR (Windows & macOS).

Features:
- Uses uncommon 5-digit default port (18472) to avoid clashes with common services.
- Pre-checks port availability at install & launch time; if another application
  owns the port, identifies it, finds a free port, prompts/notifies the user so
  they can note the assigned port, and persists it in config.json + server-info.txt.
- Uses dedicated OS user-writable directories for DB, media storage, and standalone
  point-to-point diagnostic trace logs (logs/edgegate_trace.log).
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import platform
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path
from typing import Optional


def _load_central_version() -> tuple[str, str]:
    """Read single-source version & build_date from bundled or repo-root VERSION.json."""
    candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "VERSION.json")
    exe_dir = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
    candidates.extend(
        [
            exe_dir / "_internal" / "VERSION.json",
            exe_dir / "VERSION.json",
            Path(__file__).resolve().parent.parent / "VERSION.json",
        ]
    )
    for p in candidates:
        if p.is_file():
            try:
                d = json.loads(p.read_text(encoding="utf-8"))
                return str(d["version"]).strip(), str(d["build_date"]).strip()
            except Exception:
                pass
    return "2.1.8", "2026-12-28"


APP_VERSION, APP_BUILD_DATE = _load_central_version()
DEFAULT_PORT = 18472
APP_DISPLAY_NAME = "EdgeGate ANPR & Boom Barrier"
APP_PUBLISHER = "EdgeGate Security Systems"
WIN_UNINSTALL_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\EdgeGateANPR"
WIN_RUN_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
WIN_TASK_NAME = "EdgeGateANPR24x7"


def enable_24x7_keep_awake() -> Optional[subprocess.Popen]:
    """Prevent OS sleep/hibernation 24x7 even when display sleeps or screen is locked."""
    system = platform.system()
    if system == "Windows":
        try:
            # ES_CONTINUOUS | ES_SYSTEM_REQUIRED (allows monitor off, prevents PC sleep)
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000001)
        except Exception:
            pass
        return None
    if system == "Darwin":
        try:
            return subprocess.Popen(
                ["caffeinate", "-i", "-s", "-w", str(os.getpid())],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except Exception:
            pass
    return None


def register_windows_installed_app(exe_path: Path, install_dir: Path) -> None:
    """Register EdgeGate ANPR in Windows Settings -> Apps & Features + 24x7 background startup."""
    if platform.system() != "Windows":
        return
    import winreg

    uninstall_bat = install_dir / "Uninstall.bat"
    uninstall_cmd = (
        f'"{uninstall_bat}"'
        if uninstall_bat.is_file()
        else f'"{exe_path}" --uninstall-windows'
    )
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, WIN_UNINSTALL_REG_PATH) as key:
        winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, APP_DISPLAY_NAME)
        winreg.SetValueEx(key, "DisplayVersion", 0, winreg.REG_SZ, APP_VERSION)
        winreg.SetValueEx(key, "Publisher", 0, winreg.REG_SZ, APP_PUBLISHER)
        winreg.SetValueEx(key, "InstallLocation", 0, winreg.REG_SZ, str(install_dir))
        winreg.SetValueEx(key, "DisplayIcon", 0, winreg.REG_SZ, str(exe_path))
        winreg.SetValueEx(key, "UninstallString", 0, winreg.REG_SZ, uninstall_cmd)
        winreg.SetValueEx(key, "QuietUninstallString", 0, winreg.REG_SZ, f'"{exe_path}" --uninstall-windows --quiet')
        winreg.SetValueEx(key, "NoModify", 0, winreg.REG_DWORD, 1)
        winreg.SetValueEx(key, "NoRepair", 0, winreg.REG_DWORD, 1)

    # Auto-start headless 24x7 background service on user logon
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, WIN_RUN_REG_PATH) as key:
        winreg.SetValueEx(
            key,
            "EdgeGateANPR",
            0,
            winreg.REG_SZ,
            f'"{exe_path}" --headless-server --no-prompt',
        )

    # Best-effort Scheduled Task for resilient 24x7 background execution
    try:
        subprocess.run(
            [
                "schtasks",
                "/Create",
                "/TN",
                WIN_TASK_NAME,
                "/TR",
                f'"{exe_path}" --headless-server --no-prompt',
                "/SC",
                "ONLOGON",
                "/RL",
                "LIMITED",
                "/F",
            ],
            capture_output=True,
            creationflags=0x08000000,
            check=False,
        )
    except Exception:
        pass


def _is_safe_system_install_dir(path: Path) -> bool:
    """Only allow deleting a local fixed-drive EdgeGate system install directory (never a USB pendrive)."""
    try:
        resolved = path.resolve()
    except OSError:
        return False
    drive = resolved.drive
    if not drive:
        return False
    try:
        # GetDriveTypeW returns 3 (DRIVE_FIXED) for local hard drives; 2 is DRIVE_REMOVABLE (USB pendrive)
        drive_type = ctypes.windll.kernel32.GetDriveTypeW(f"{drive}\\")
        if drive_type != 3:
            return False
    except Exception:
        return False

    allowed_roots = [
        Path(os.path.expandvars(r"%LOCALAPPDATA%\Programs\EdgeGateANPR")).resolve(),
        Path(os.path.expandvars(r"%ProgramFiles%\EdgeGateANPR")).resolve(),
    ]
    return any(resolved == root for root in allowed_roots)


def _resolve_registered_install_dir() -> Optional[Path]:
    """Read InstallLocation from registry or return default local system install path."""
    if platform.system() != "Windows":
        return None
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, WIN_UNINSTALL_REG_PATH, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, "InstallLocation")
            if val:
                candidate = Path(str(val))
                if _is_safe_system_install_dir(candidate):
                    return candidate.resolve()
    except OSError:
        pass

    default_local = Path(os.path.expandvars(r"%LOCALAPPDATA%\Programs\EdgeGateANPR"))
    if _is_safe_system_install_dir(default_local):
        return default_local.resolve()
    return None


def _inspect_sqlite_counts(db_path: Path) -> dict[str, int]:
    """Read row counts from an existing SQLite DB safely in read-only mode."""
    counts = {"users": 0, "cameras": 0, "vehicles": 0, "scans": 0}
    if not db_path.is_file():
        return counts
    try:
        import sqlite3

        conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True, timeout=2.0)
        try:
            cur = conn.cursor()
            for key, table in (
                ("users", "users"),
                ("cameras", "cameras"),
                ("vehicles", "authorized_vehicles"),
                ("scans", "scan_logs"),
            ):
                try:
                    row = cur.execute(f"SELECT COUNT(*) FROM {table}").fetchone()
                    counts[key] = int(row[0]) if row else 0
                except Exception:
                    counts[key] = 0
        finally:
            conn.close()
    except Exception:
        pass
    return counts


def _backup_existing_site_data(app_data: Path, old_ver: str) -> Optional[Path]:
    """Create a timestamped pre-upgrade backup of DB, config, and license state."""
    data_dir = app_data / "data"
    if not data_dir.exists() and not (app_data / "config.json").exists():
        return None
    stamp = time.strftime("%Y%m%d_%H%M%S")
    safe_ver = "".join(c if (c.isalnum() or c in "._-") else "_" for c in (old_ver or "unknown"))
    backup_dir = app_data / "backups" / f"pre_upgrade_v{safe_ver}_{stamp}"
    backup_dir.mkdir(parents=True, exist_ok=True)
    for fname in ("anpr.db", "anpr.db-wal", "anpr.db-shm", ".jwt_secret", ".license.json", ".license_state.json"):
        src = data_dir / fname
        if src.is_file():
            try:
                shutil.copy2(src, backup_dir / fname)
            except OSError:
                pass
    cfg_src = app_data / "config.json"
    if cfg_src.is_file():
        try:
            shutil.copy2(cfg_src, backup_dir / "config.json")
        except OSError:
            pass
    return backup_dir


def perform_upgrade_check_and_backup(interactive: bool = True) -> int:
    """Detect prior installation/DB, confirm upgrade & merge with Admin, backup DB, and stop old server."""
    app_data = get_app_data_root()
    cfg = load_desktop_config(app_data)
    port = int(cfg.get("port", DEFAULT_PORT))
    db_path = app_data / "data" / "anpr.db"

    old_ver = ""
    old_loc = ""
    if platform.system() == "Windows":
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, WIN_UNINSTALL_REG_PATH, 0, winreg.KEY_READ) as key:
                try:
                    old_ver = str(winreg.QueryValueEx(key, "DisplayVersion")[0] or "").strip()
                except OSError:
                    pass
                try:
                    old_loc = str(winreg.QueryValueEx(key, "InstallLocation")[0] or "").strip()
                except OSError:
                    pass
        except OSError:
            pass

    live_info = get_running_edgegate_info(port)
    if live_info and live_info.get("version"):
        old_ver = str(live_info["version"]).strip()

    candidate_dirs = [
        Path(old_loc) if old_loc else None,
        Path(os.path.expandvars(r"%LOCALAPPDATA%\Programs\EdgeGateANPR")),
        Path(os.path.expandvars(r"%ProgramFiles%\EdgeGateANPR")),
    ]
    legacy_db: Optional[Path] = None
    legacy_storage: Optional[Path] = None
    for d in candidate_dirs:
        if d is None or not d.exists():
            continue
        if not old_loc:
            old_loc = str(d)
        for rel_db in (d / "data" / "anpr.db", d / "backend" / "data" / "anpr.db"):
            if rel_db.is_file() and legacy_db is None:
                legacy_db = rel_db
                cand_st = rel_db.parent.parent / "storage"
                if cand_st.is_dir():
                    legacy_storage = cand_st

    active_db = db_path if db_path.is_file() else legacy_db
    has_existing_data = active_db is not None and active_db.is_file()
    has_existing_install = bool(old_ver or old_loc or live_info)

    if not has_existing_install and not has_existing_data:
        return 0

    counts = _inspect_sqlite_counts(active_db) if active_db else {"users": 0, "cameras": 0, "vehicles": 0, "scans": 0}
    ver_label = f"v{old_ver}" if old_ver else "Existing Installation"
    loc_label = old_loc or str(app_data)

    if interactive and platform.system() == "Windows":
        try:
            prompt_msg = (
                f"Existing EdgeGate ANPR detected ({ver_label})!\\n"
                f"Location: {loc_label}\\n"
                f"Saved Data: {counts['users']} user(s), {counts['cameras']} camera(s), "
                f"{counts['vehicles']} vehicle(s), {counts['scans']} scan(s)\\n\\n"
                f"Upgrade to v{APP_VERSION} and safely MERGE/PRESERVE all existing cameras, vehicles, scans, snapshots, and license?\\n"
                f"(Yes = Backup, Upgrade & Keep Data | No = Cancel Setup)"
            )
            ps_ask = (
                "Add-Type -AssemblyName System.Windows.Forms; "
                f"$r = [System.Windows.Forms.MessageBox]::Show('{prompt_msg}', "
                f"'EdgeGate ANPR - Upgrade to v{APP_VERSION}', "
                "[System.Windows.Forms.MessageBoxButtons]::YesNo, "
                "[System.Windows.Forms.MessageBoxIcon]::Question); "
                "Write-Output $r"
            )
            ans = subprocess.check_output(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_ask],
                text=True,
                timeout=120,
                creationflags=0x08000000,
            ).strip()
            if ans.lower() != "yes":
                print("UPGRADE_CANCELLED_BY_USER=True")
                return 2
        except Exception:
            pass

    _stop_existing_edgegate_processes(port)
    _wait_for_port_free(port, timeout=6.0)
    backup_dir = _backup_existing_site_data(app_data, old_ver or "legacy")

    # Migrate legacy DB/storage from old folder if canonical app_data DB doesn't exist yet
    if not db_path.is_file() and legacy_db is not None and legacy_db.is_file():
        db_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(legacy_db, db_path)
        if legacy_storage is not None and legacy_storage.is_dir():
            shutil.copytree(legacy_storage, app_data / "storage", dirs_exist_ok=True)

    cfg["installed_version"] = APP_VERSION
    if old_ver:
        cfg["last_upgraded_from"] = old_ver
    if backup_dir is not None:
        cfg["last_backup_dir"] = str(backup_dir)
    save_desktop_config(app_data, cfg)
    print(f"UPGRADE_READY=True\nOLD_VERSION={old_ver or 'none'}\nNEW_VERSION={APP_VERSION}")
    return 0


def perform_windows_full_uninstall(
    install_dir: Optional[Path] = None,
    quiet: bool = False,
    purge_data: bool = False,
) -> int:
    """Stop, unregister, and remove program files while preserving site DB/data unless explicitly purged."""
    if platform.system() != "Windows":
        return 0
    import winreg

    target_install_dir = _resolve_registered_install_dir()
    if target_install_dir is None and install_dir is not None and _is_safe_system_install_dir(install_dir):
        target_install_dir = install_dir.resolve()

    cfg = load_desktop_config(get_app_data_root())
    _stop_existing_edgegate_processes(int(cfg.get("port", DEFAULT_PORT)))

    # Remove Scheduled Task & Registry keys
    try:
        subprocess.run(
            ["schtasks", "/Delete", "/TN", WIN_TASK_NAME, "/F"],
            capture_output=True,
            creationflags=0x08000000,
            check=False,
        )
    except Exception:
        pass

    for reg_path, val_name in ((WIN_RUN_REG_PATH, "EdgeGateANPR"),):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, reg_path, 0, winreg.KEY_SET_VALUE) as k:
                winreg.DeleteValue(k, val_name)
        except OSError:
            pass
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, WIN_UNINSTALL_REG_PATH)
    except OSError:
        pass

    # Remove Desktop, Start Menu, and Startup shortcuts
    desktop_lnk = Path(os.path.expandvars(r"%USERPROFILE%\Desktop\EdgeGate ANPR.lnk"))
    startup_lnk = Path(os.path.expandvars(r"%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\EdgeGate ANPR.lnk"))
    start_menu_dir = Path(os.path.expandvars(r"%APPDATA%\Microsoft\Windows\Start Menu\Programs\EdgeGate ANPR"))
    for lnk in (desktop_lnk, startup_lnk):
        try:
            lnk.unlink(missing_ok=True)
        except OSError:
            pass
    shutil.rmtree(start_menu_dir, ignore_errors=True)

    app_data = get_app_data_root()
    should_wipe_data = bool(purge_data)
    if not should_wipe_data and not quiet and app_data.exists():
        try:
            ps_ask = (
                "Add-Type -AssemblyName System.Windows.Forms; "
                "$r = [System.Windows.Forms.MessageBox]::Show("
                "'EdgeGate ANPR program files are being uninstalled.`n`n"
                "Do you ALSO want to PERMANENTLY DELETE your database (cameras, vehicles, scans, snapshots, license)?`n`n"
                "Click NO (Recommended) to KEEP your data safe for future upgrades/reinstalls.', "
                "'EdgeGate ANPR - Keep Existing Data?', "
                "[System.Windows.Forms.MessageBoxButtons]::YesNo, "
                "[System.Windows.Forms.MessageBoxIcon]::Question, "
                "[System.Windows.Forms.MessageBoxDefaultButton]::Button2); "
                "Write-Output $r"
            )
            ans = subprocess.check_output(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_ask],
                text=True,
                timeout=120,
                creationflags=0x08000000,
            ).strip()
            should_wipe_data = ans.lower() == "yes"
        except Exception:
            should_wipe_data = False

    if should_wipe_data:
        shutil.rmtree(app_data, ignore_errors=True)

    # Schedule deletion ONLY of verified fixed-drive system program folders (never pendrive/installer media)
    for prog_dir in {
        target_install_dir,
        Path(os.path.expandvars(r"%LOCALAPPDATA%\Programs\EdgeGateANPR")),
        Path(os.path.expandvars(r"%ProgramFiles%\EdgeGateANPR")),
    }:
        if prog_dir is not None and prog_dir.exists() and _is_safe_system_install_dir(prog_dir):
            try:
                subprocess.Popen(
                    f'cmd /c ping 127.0.0.1 -n 3 >nul & rmdir /S /Q "{prog_dir}"',
                    shell=True,
                    creationflags=0x08000000,
                )
            except Exception:
                pass

    if not quiet:
        try:
            data_note = (
                "All program files and local site data have been removed."
                if should_wipe_data
                else f"Program files removed cleanly. Your database, cameras, vehicles & license remain safely preserved in:\\n{app_data}"
            )
            ps_msg = (
                "Add-Type -AssemblyName System.Windows.Forms; "
                f"[System.Windows.Forms.MessageBox]::Show('{data_note}', "
                "'EdgeGate ANPR - Uninstalled', "
                "[System.Windows.Forms.MessageBoxButtons]::OK, "
                "[System.Windows.Forms.MessageBoxIcon]::Information) | Out-Null"
            )
            subprocess.run(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_msg],
                creationflags=0x08000000,
                check=False,
            )
        except Exception:
            pass
    return 0


def get_app_data_root() -> Path:
    override = os.getenv("ANPR_APP_DATA_DIR", "").strip()
    if override:
        return Path(override)
    system = platform.system()
    if system == "Windows":
        base = Path(os.getenv("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        return base / "EdgeGateANPR"
    if system == "Darwin":
        return Path.home() / "Library" / "Application Support" / "EdgeGateANPR"
    return Path.home() / ".local" / "share" / "EdgeGateANPR"


def resolve_bundle_root() -> Path:
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass)
    return Path(__file__).resolve().parent.parent


def resolve_exe_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def get_lan_ip() -> str:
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


def is_port_listening(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.4)
        return s.connect_ex(("127.0.0.1", port)) == 0


def is_port_free(port: int) -> bool:
    """Verify nobody is listening on 127.0.0.1:port AND we can exclusively bind 0.0.0.0:port."""
    if not (1024 <= port <= 65535):
        return False
    if is_port_listening(port):
        return False
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            try:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            except OSError:
                pass
        try:
            s.bind(("0.0.0.0", port))
            return True
        except OSError:
            return False


def get_running_edgegate_info(port: int) -> Optional[dict]:
    """Return /health payload if an EdgeGate ANPR server is active on `port`, else None."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"http://127.0.0.1:{port}/health", timeout=1.5) as resp:
            if resp.status == 200:
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
                if "Edge ANPR" in str(data.get("app", "")):
                    return data
    except Exception:
        pass
    return None


def is_edgegate_running_on_port(port: int) -> bool:
    return get_running_edgegate_info(port) is not None


def identify_port_owner(port: int) -> str:
    """Identify the local process currently holding `port`, if inspectable."""
    try:
        import psutil  # type: ignore

        for conn in psutil.net_connections(kind="inet"):
            if conn.laddr and conn.laddr.port == port and conn.status == "LISTEN":
                if conn.pid:
                    try:
                        proc = psutil.Process(conn.pid)
                        return f"{proc.name()} (PID {conn.pid})"
                    except Exception:
                        return f"PID {conn.pid}"
    except Exception:
        pass
    return "another application"


def find_next_free_port(start_port: int = DEFAULT_PORT + 1) -> int:
    start = max(1024, start_port)
    for candidate in range(start, 49000):
        if is_port_free(candidate):
            return candidate
    for candidate in range(DEFAULT_PORT, min(start, 49000)):
        if is_port_free(candidate):
            return candidate
    raise RuntimeError("No free TCP port found between 1024 and 49000")


def load_desktop_config(app_data: Path) -> dict:
    cfg_path = app_data / "config.json"
    if cfg_path.is_file():
        try:
            return json.loads(cfg_path.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}


def save_desktop_config(app_data: Path, cfg: dict) -> Path:
    app_data.mkdir(parents=True, exist_ok=True)
    cfg_path = app_data / "config.json"
    cfg_path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    return cfg_path


def write_server_info_files(app_data: Path, port: int, lan_ip: str, note: str) -> None:
    logs_dir = app_data / "logs"
    content = (
        "============================================================\n"
        "EdgeGate ANPR & Boom Barrier — Assigned Network & Log Info\n"
        "============================================================\n"
        f"Assigned Port    : {port}\n"
        f"Local PC URL     : http://127.0.0.1:{port}\n"
        f"Local Wi-Fi URL  : http://{lan_ip}:{port}  (Use this in Android App)\n"
        f"Trace Logs Dir   : {logs_dir}\n"
        f"Trace Log File   : {logs_dir / 'edgegate_trace.log'}\n"
        f"Port Check Note  : {note}\n"
        "============================================================\n"
    )
    (app_data / "server-info.txt").write_text(content, encoding="utf-8")
    exe_info = resolve_exe_dir() / "EdgeGate-Port-Info.txt"
    try:
        exe_info.write_text(content, encoding="utf-8")
    except OSError:
        pass


def _stop_existing_edgegate_processes(port: Optional[int] = None) -> None:
    """Stop other EdgeGateANPR / cloudflared / stale EdgeGate port-owner processes cleanly."""
    current_pid = os.getpid()
    extra_pid: Optional[int] = None
    if port is not None and is_edgegate_running_on_port(port):
        try:
            import psutil  # type: ignore

            for conn in psutil.net_connections(kind="inet"):
                if conn.laddr and conn.laddr.port == port and conn.status == "LISTEN" and conn.pid:
                    if conn.pid != current_pid:
                        extra_pid = int(conn.pid)
                        break
        except Exception:
            pass

    if platform.system() == "Windows":
        try:
            subprocess.run(
                ["taskkill", "/F", "/IM", "cloudflared.exe", "/T"],
                capture_output=True,
                creationflags=0x08000000,
                check=False,
            )
            kill_extra = f"; if ({extra_pid or 0} -gt 0) {{ Stop-Process -Id {extra_pid or 0} -Force -ErrorAction SilentlyContinue }}"
            ps_kill = (
                f"Get-Process -Name 'EdgeGateANPR' -ErrorAction SilentlyContinue | "
                f"Where-Object {{ $_.Id -ne {current_pid} }} | Stop-Process -Force{kill_extra}"
            )
            subprocess.run(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_kill],
                capture_output=True,
                creationflags=0x08000000,
                check=False,
            )
        except Exception:
            pass
    else:
        try:
            import psutil  # type: ignore

            for proc in psutil.process_iter(["pid", "name"]):
                if proc.info["pid"] != current_pid and (
                    proc.info["pid"] == extra_pid
                    or "edgegate" in str(proc.info.get("name") or "").lower()
                ):
                    proc.terminate()
        except Exception:
            pass


def _wait_for_port_free(port: int, timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if is_port_free(port):
            return True
        time.sleep(0.25)
    return is_port_free(port)


def _prompt_port_windows(
    conflicted_port: int,
    owner: str,
    lan_ip: str,
) -> Optional[int]:
    """Ask Admin to explicitly type a custom free port when another app holds EdgeGate's port (no auto-increment)."""
    msg_extra = ""
    while True:
        prompt_text = (
            f"Port {conflicted_port} is already used by another program: {owner}.\\n\\n"
            f"EdgeGate will NOT auto-assign an incremental port.\\n"
            f"Please type the exact free port number (1024-65535) you want to assign to EdgeGate\\n"
            f"(Your URL will be http://{lan_ip}:<PORT>):"
            f"{msg_extra}"
        )
        ps_script = (
            "Add-Type -AssemblyName Microsoft.VisualBasic; "
            f"$res = [Microsoft.VisualBasic.Interaction]::InputBox('{prompt_text}', "
            "'EdgeGate ANPR - Assign Port Manually', ''); "
            "Write-Output $res"
        )
        try:
            out = subprocess.check_output(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
                text=True,
                timeout=180,
                creationflags=0x08000000,
            ).strip()
        except Exception:
            return None
        if not out:
            return None
        if out.isdigit():
            chosen = int(out)
            if 1024 <= chosen <= 65535:
                if is_port_free(chosen):
                    return chosen
                other_owner = identify_port_owner(chosen)
                msg_extra = f"\\n\\n[!] Port {chosen} is also busy ({other_owner}). Please enter another port."
                continue
        msg_extra = f"\\n\\n[!] '{out}' is not a valid port number (1024-65535)."


def _show_install_notice_windows(port: int, lan_ip: str, note: str) -> None:
    msg = (
        f"EdgeGate ANPR installation check passed!\\n\\n"
        f"Assigned Port: {port}\\n"
        f"Local Console: http://127.0.0.1:{port}\\n"
        f"Android Wi-Fi URL: http://{lan_ip}:{port}\\n\\n"
        f"Note: {note}\\n"
        f"(Saved to EdgeGate-Port-Info.txt)"
    )
    ps_script = (
        "Add-Type -AssemblyName System.Windows.Forms; "
        f"[System.Windows.Forms.MessageBox]::Show('{msg}', 'EdgeGate ANPR - Port Ready', "
        "[System.Windows.Forms.MessageBoxButtons]::OK, "
        "[System.Windows.Forms.MessageBoxIcon]::Information) | Out-Null"
    )
    try:
        subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
            timeout=60,
            creationflags=0x08000000,
            check=False,
        )
    except Exception:
        pass


def resolve_and_assign_port(
    app_data: Path,
    *,
    requested_port: Optional[int] = None,
    interactive: bool = True,
    install_check: bool = False,
    reclaim_edgegate_port: bool = False,
) -> tuple[int, bool, str]:
    """Reuse existing EdgeGate port (default 18472); if used by another app, ask Admin to type a port.

    Returns (assigned_port, already_running_edgegate, note).
    """
    cfg = load_desktop_config(app_data)
    env_port_raw = os.getenv("ANPR_PORT", "").strip()
    preferred = requested_port or (
        int(env_port_raw) if env_port_raw.isdigit() else int(cfg.get("port", DEFAULT_PORT))
    )
    lan_ip = get_lan_ip()

    live_info = get_running_edgegate_info(preferred)
    if live_info is not None:
        running_ver = str(live_info.get("version") or "").strip()
        if reclaim_edgegate_port or (running_ver and running_ver != APP_VERSION):
            _stop_existing_edgegate_processes(preferred)
            if _wait_for_port_free(preferred, timeout=6.0):
                note = f"Stopped previous EdgeGate v{running_ver or 'unknown'} and started v{APP_VERSION} on port {preferred}."
                if int(cfg.get("port", 0)) != preferred:
                    cfg["port"] = preferred
                    cfg["port_note"] = note
                    save_desktop_config(app_data, cfg)
                write_server_info_files(app_data, preferred, lan_ip, note)
                if install_check and interactive and platform.system() == "Windows":
                    _show_install_notice_windows(preferred, lan_ip, note)
                return preferred, False, note
        note = f"EdgeGate ANPR v{APP_VERSION} is already active on port {preferred} (reusing)."
        write_server_info_files(app_data, preferred, lan_ip, note)
        return preferred, True, note

    # Wait briefly in case an old EdgeGate instance was just stopped during upgrade (TIME_WAIT release)
    if _wait_for_port_free(preferred, timeout=2.5):
        note = f"Pre-check OK: Port {preferred} is free and assigned to EdgeGate ANPR."
        if int(cfg.get("port", 0)) != preferred:
            cfg["port"] = preferred
            cfg["port_note"] = note
            save_desktop_config(app_data, cfg)
        write_server_info_files(app_data, preferred, lan_ip, note)
        if install_check and interactive and platform.system() == "Windows":
            _show_install_notice_windows(preferred, lan_ip, note)
        return preferred, False, note

    owner = identify_port_owner(preferred)
    if "edgegate" in owner.lower():
        _stop_existing_edgegate_processes(preferred)
        if _wait_for_port_free(preferred, timeout=5.0):
            note = f"Stopped old EdgeGate instance and reused port {preferred}."
            cfg["port"] = preferred
            cfg["port_note"] = note
            save_desktop_config(app_data, cfg)
            write_server_info_files(app_data, preferred, lan_ip, note)
            return preferred, False, note

    # Port is genuinely held by ANOTHER application: require Admin to explicitly type a port (no incremental jump)
    chosen: Optional[int] = None
    if interactive and platform.system() == "Windows":
        chosen = _prompt_port_windows(preferred, owner, lan_ip)
    elif interactive:
        try:
            raw_in = input(
                f"Port {preferred} is used by {owner}. Type a free port (1024-65535) for EdgeGate: "
            ).strip()
            if raw_in.isdigit() and 1024 <= int(raw_in) <= 65535 and is_port_free(int(raw_in)):
                chosen = int(raw_in)
        except Exception:
            chosen = None

    if chosen is None:
        raise RuntimeError(
            f"Port {preferred} is occupied by {owner}. "
            "No incremental port was auto-assigned; please free port "
            f"{preferred} or configure a custom port explicitly."
        )

    note = (
        f"Port {preferred} was used by {owner}; "
        f"Admin assigned dedicated port {chosen} to EdgeGate ANPR."
    )
    cfg["port"] = chosen
    cfg["port_note"] = note
    save_desktop_config(app_data, cfg)
    write_server_info_files(app_data, chosen, lan_ip, note)
    if install_check and interactive and platform.system() == "Windows":
        _show_install_notice_windows(chosen, lan_ip, note)
    return chosen, False, note


def wait_until_ready(url: str, timeout: float = 30.0) -> bool:
    deadline = time.monotonic() + timeout
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    while time.monotonic() < deadline:
        try:
            with opener.open(url, timeout=2) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            pass
        time.sleep(0.35)
    return False


def open_app_window(url: str) -> None:
    """Open native desktop UI window using pywebview or browser app mode."""
    try:
        import webview  # type: ignore

        try:
            webview.settings["ALLOW_DOWNLOADS"] = True
        except Exception:
            pass
        webview.create_window(
            "EdgeGate ANPR & Boom Barrier Control",
            url,
            width=1320,
            height=840,
            min_size=(960, 640),
        )
        webview.start()
        return
    except ImportError:
        pass

    if platform.system() == "Windows":
        candidates = [
            Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
            Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
            Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
        ]
        for browser in candidates:
            if browser.exists():
                subprocess.Popen([str(browser), f"--app={url}"])
                return
    elif platform.system() == "Darwin":
        chrome = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
        if chrome.exists():
            subprocess.Popen([str(chrome), f"--app={url}"])
            return

    webbrowser.open(url)


def _ensure_stdio_streams(logs_dir: Path) -> None:
    """Ensure sys.stdout and sys.stderr are non-None in PyInstaller console=False GUI builds."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    try:
        logs_dir.mkdir(parents=True, exist_ok=True)
        runtime_log = open(
            logs_dir / "desktop_runtime.log", "a", encoding="utf-8", buffering=1
        )
    except OSError:
        runtime_log = open(os.devnull, "w", encoding="utf-8")
    if sys.stdout is None:
        sys.stdout = runtime_log
    if sys.stderr is None:
        sys.stderr = runtime_log


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="EdgeGate ANPR Desktop Launcher")
    parser.add_argument(
        "--install-check",
        action="store_true",
        help="Run port pre-check, save config/info files, and exit without launching UI.",
    )
    parser.add_argument(
        "--no-prompt",
        action="store_true",
        help="Disable interactive GUI dialogs during port pre-check.",
    )
    parser.add_argument(
        "--headless-server",
        action="store_true",
        help="Start server without opening a GUI window (for 24x7 background service).",
    )
    parser.add_argument(
        "--server-worker",
        action="store_true",
        help="Internal supervised uvicorn worker process (supports scheduled fresh OS restarts).",
    )
    parser.add_argument(
        "--install-windows",
        action="store_true",
        help="Register EdgeGate ANPR in Windows Settings (Apps & Features) and 24x7 startup.",
    )
    parser.add_argument(
        "--uninstall-windows",
        action="store_true",
        help="Stop, unregister, and remove EdgeGate ANPR program files (preserves DB unless --purge-data).",
    )
    parser.add_argument(
        "--purge-data",
        action="store_true",
        help="Used with --uninstall-windows to also permanently delete local database, snapshots & config.",
    )
    parser.add_argument(
        "--upgrade-check",
        action="store_true",
        help="Detect older install & DB, ask Admin to confirm upgrade/merge, backup old DB, and stop old server.",
    )
    parser.add_argument("--quiet", action="store_true", help="Suppress uninstall completion popup.")
    parser.add_argument("--port", type=int, default=None, help="Explicit preferred port")
    parser.add_argument(
        "--remote-server",
        type=str,
        default=None,
        help="Connect as thin desktop viewer to Dedicated Server IP/URL (disables local AI/camera RAM).",
    )
    parser.add_argument(
        "--use-local-server",
        action="store_true",
        help="Clear saved remote server URL and run EdgeGate locally.",
    )
    args = parser.parse_args(argv)

    if args.uninstall_windows:
        return perform_windows_full_uninstall(quiet=args.quiet, purge_data=args.purge_data)

    if args.upgrade_check:
        return perform_upgrade_check_and_backup(interactive=not args.no_prompt)

    if platform.system() == "Windows":
        try:
            # Keep background ANPR from starving client's foreground desktop apps (BELOW_NORMAL_PRIORITY_CLASS)
            ctypes.windll.kernel32.SetPriorityClass(
                ctypes.windll.kernel32.GetCurrentProcess(), 0x00004000
            )
        except Exception:
            pass

    bundle_root = resolve_bundle_root()
    app_data = get_app_data_root()
    data_dir = app_data / "data"
    storage_dir = app_data / "storage"
    logs_dir = app_data / "logs"
    data_dir.mkdir(parents=True, exist_ok=True)
    storage_dir.mkdir(parents=True, exist_ok=True)
    logs_dir.mkdir(parents=True, exist_ok=True)
    _ensure_stdio_streams(logs_dir)

    cfg_desktop = load_desktop_config(app_data)
    if args.use_local_server:
        cfg_desktop.pop("remote_server_url", None)
        save_desktop_config(app_data, cfg_desktop)
    elif args.remote_server:
        remote_clean = args.remote_server.strip().rstrip("/")
        if remote_clean and not remote_clean.startswith(("http://", "https://")):
            remote_clean = f"http://{remote_clean}"
        if remote_clean:
            cfg_desktop["remote_server_url"] = remote_clean
            save_desktop_config(app_data, cfg_desktop)

    saved_remote = str(cfg_desktop.get("remote_server_url") or "").strip()
    if saved_remote and not args.install_windows and not args.install_check and not args.headless_server:
        open_app_window(saved_remote)
        return 0

    if args.install_windows:
        cfg_cur = load_desktop_config(app_data)
        _stop_existing_edgegate_processes(int(cfg_cur.get("port", DEFAULT_PORT)))
        # Clean up any legacy Inno Setup ProgramFiles duplicate executable folder (never touches app_data!)
        pf_dup = Path(os.path.expandvars(r"%ProgramFiles%\EdgeGateANPR"))
        cur_dir = resolve_exe_dir().resolve()
        if pf_dup.exists() and pf_dup.resolve() != cur_dir and _is_safe_system_install_dir(pf_dup):
            shutil.rmtree(pf_dup, ignore_errors=True)
        exe_path = Path(sys.executable).resolve() if getattr(sys, "frozen", False) else Path(__file__).resolve()
        register_windows_installed_app(exe_path, resolve_exe_dir())
        port, _, port_note = resolve_and_assign_port(
            app_data,
            requested_port=args.port,
            interactive=not args.no_prompt,
            install_check=True,
            reclaim_edgegate_port=True,
        )
        print(f"REGISTERED_APP=True\nASSIGNED_PORT={port}\nPORT_NOTE={port_note}")
        return 0

    caffeinate_proc = enable_24x7_keep_awake()

    if args.server_worker:
        port = args.port or int(os.getenv("ANPR_PORT", str(load_desktop_config(app_data).get("port", DEFAULT_PORT))))
        already_running = False
        port_note = f"Supervised EdgeGate worker starting on port {port}."
    else:
        port, already_running, port_note = resolve_and_assign_port(
            app_data,
            requested_port=args.port,
            interactive=not args.no_prompt,
            install_check=args.install_check,
            reclaim_edgegate_port=args.install_check,
        )

    os.environ["ANPR_PORT"] = str(port)
    os.environ.setdefault("ANPR_DATA_DIR", str(data_dir))
    os.environ.setdefault("ANPR_STORAGE_DIR", str(storage_dir))
    os.environ.setdefault("ANPR_LOGS_DIR", str(logs_dir))
    os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")
    os.environ.setdefault("FLAGS_use_mkldnn", "0")
    os.environ.setdefault("FLAGS_eager_delete_tensor_gb", "0.0")
    os.environ.setdefault("FLAGS_memory_fraction_of_eager_deletion", "1.0")
    os.environ.setdefault("FLAGS_fraction_of_cpu_memory_to_use", "0.25")
    os.environ.setdefault("OMP_NUM_THREADS", "1")
    os.environ.setdefault("MKL_NUM_THREADS", "1")
    os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

    paddle_libs = bundle_root / "paddle" / "libs"
    if paddle_libs.is_dir():
        os.environ["PATH"] = f"{paddle_libs};{os.environ.get('PATH', '')}"
        if hasattr(os, "add_dll_directory"):
            try:
                os.add_dll_directory(str(paddle_libs))
            except OSError:
                pass

    bundled_models = bundle_root / "backend" / "models" / ".paddlex"
    if not bundled_models.exists():
        bundled_models = bundle_root / "paddlex_models"
    if bundled_models.exists():
        os.environ.setdefault("PADDLE_PDX_CACHE_HOME", str(bundled_models))

    bundled_web = bundle_root / "web_dist"
    if not bundled_web.exists():
        bundled_web = bundle_root / "web" / "dist"
    if bundled_web.exists():
        os.environ.setdefault("ANPR_WEB_DIST_DIR", str(bundled_web))

    backend_dir = bundle_root / "backend"
    if backend_dir.exists() and str(backend_dir) not in sys.path:
        sys.path.insert(0, str(backend_dir))

    if args.install_check:
        try:
            from app.services.trace_logger import trace_logger

            trace_logger.log("INSTALLER", port_note)
        except Exception:
            pass
        print(f"ASSIGNED_PORT={port}")
        print(f"PORT_NOTE={port_note}")
        return 0

    local_url = f"http://127.0.0.1:{port}"
    if args.server_worker:
        import uvicorn
        from app.main import app
        from app.services.trace_logger import trace_logger

        os.environ["ANPR_SUPERVISED"] = "1"
        trace_logger.log("LAUNCHER", port_note)
        config = uvicorn.Config(
            app,
            host="0.0.0.0",
            port=port,
            log_level="warning",
            use_colors=False,
            log_config=None,
        )
        server = uvicorn.Server(config)
        server.run()
        if caffeinate_proc is not None:
            try:
                caffeinate_proc.terminate()
            except Exception:
                pass
        return 0

    supervisor_stop = threading.Event()
    worker_proc_holder: dict[str, Optional[subprocess.Popen]] = {"proc": None}

    def _spawn_worker_process() -> subprocess.Popen:
        worker_env = os.environ.copy()
        worker_env["ANPR_SUPERVISED"] = "1"
        worker_env["ANPR_PORT"] = str(port)
        if getattr(sys, "frozen", False):
            cmd = [sys.executable, "--server-worker", "--port", str(port), "--no-prompt"]
        else:
            cmd = [sys.executable, str(Path(__file__).resolve()), "--server-worker", "--port", str(port), "--no-prompt"]
        cflags = 0x08000000 if platform.system() == "Windows" else 0
        return subprocess.Popen(cmd, env=worker_env, creationflags=cflags)

    def _supervisor_loop() -> None:
        while not supervisor_stop.is_set():
            proc = _spawn_worker_process()
            worker_proc_holder["proc"] = proc
            rc = proc.wait()
            if supervisor_stop.is_set():
                break
            # Restart cleanly on scheduled fresh restart (exit code 42) or unexpected crash
            time.sleep(0.8 if rc == 42 else 2.0)
            _wait_for_port_free(port, timeout=4.0)

    if not already_running:
        sup_thread = threading.Thread(target=_supervisor_loop, name="edgegate-supervisor", daemon=True)
        sup_thread.start()
        wait_until_ready(f"{local_url}/health", timeout=35.0)

    if not args.headless_server:
        open_app_window(local_url)

    if not already_running:
        if args.headless_server:
            try:
                while not supervisor_stop.is_set():
                    time.sleep(1.0)
            except KeyboardInterrupt:
                pass
        supervisor_stop.set()
        proc = worker_proc_holder.get("proc")
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=4.0)
            except subprocess.TimeoutExpired:
                proc.kill()
    if caffeinate_proc is not None:
        try:
            caffeinate_proc.terminate()
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
