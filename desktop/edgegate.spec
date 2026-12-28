# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec bundling Backend + Offline PaddleOCR Models + PaddleX configs + Built React UI."""

import importlib.metadata
import os
import sys
from pathlib import Path
from PyInstaller.utils.hooks import (
    collect_data_files,
    collect_dynamic_libs,
    collect_submodules,
    copy_metadata,
)

os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")

ROOT = Path(SPECPATH).parent
PROTECTED_BACKEND = ROOT / "desktop" / "build_protected" / "backend"
BACKEND = PROTECTED_BACKEND if (PROTECTED_BACKEND / "app").is_dir() else (ROOT / "backend")
WEB_DIST = ROOT / "web" / "dist"
PADDLEX_MODELS = ROOT / "backend" / "models" / ".paddlex"

datas = []
version_file = ROOT / "VERSION.json"
if version_file.is_file():
    datas.append((str(version_file), "."))
if WEB_DIST.exists():
    datas.append((str(WEB_DIST), "web_dist"))
if PADDLEX_MODELS.exists():
    datas.append((str(PADDLEX_MODELS), "paddlex_models"))

datas += collect_data_files("paddlex")
datas += collect_data_files("paddleocr")
for dist in importlib.metadata.distributions():
    dist_name = dist.metadata.get("Name")
    if dist_name:
        try:
            datas += copy_metadata(dist_name)
        except Exception:
            pass

paddlex_submodules = collect_submodules(
    "paddlex", filter=lambda name: not name.startswith("paddlex.ops")
)
paddleocr_submodules = collect_submodules("paddleocr")

binaries = collect_dynamic_libs("paddle")

a = Analysis(
    [str(ROOT / "desktop" / "launcher.py")],
    pathex=[str(BACKEND)],
    binaries=binaries,
    datas=datas,
    hiddenimports=[
        "uvicorn.logging",
        "uvicorn.loops",
        "uvicorn.loops.auto",
        "uvicorn.protocols",
        "uvicorn.protocols.http",
        "uvicorn.protocols.http.auto",
        "uvicorn.protocols.websockets",
        "uvicorn.protocols.websockets.auto",
        "uvicorn.lifespan",
        "uvicorn.lifespan.on",
        "sqlalchemy.sql.default_comparator",
        "serial",
        "serial.tools.list_ports",
        "psutil",
        "openpyxl",
        "fpdf",
        "cryptography",
        "app.main",
        "app.routers.analysis",
        "app.routers.auth",
        "app.routers.barrier",
        "app.routers.bulk_vehicles",
        "app.routers.cameras",
        "app.routers.companies",
        "app.routers.health",
        "app.routers.license",
        "app.routers.logs",
        "app.routers.resident_app",
        "app.routers.residents",
        "app.routers.scans",
        "app.routers.settings",
        "app.routers.stream",
        "app.routers.test_lab",
        "app.routers.tunnel",
        "app.routers.vehicles",
        "app.routers.ws",
        "app.services.auto_discovery",
        "app.services.brand_recognizer",
        "app.services.license_manager",
        "app.services.maintenance_scheduler",
        "app.services.retention_manager",
        "app.services.service_control",
        "app.services.trace_logger",
        "app.services.tunnel_manager",
        *paddlex_submodules,
        *paddleocr_submodules,
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="EdgeGateANPR",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="EdgeGateANPR",
)

if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="EdgeGateANPR.app",
        bundle_identifier="com.edgegate.anpr",
        info_plist={
            "CFBundleName": "EdgeGate ANPR",
            "CFBundleDisplayName": "EdgeGate ANPR & Boom Barrier",
            "CFBundleShortVersionString": "1.0.0",
            "NSHighResolutionCapable": True,
            "LSUIElement": False,
        },
    )
