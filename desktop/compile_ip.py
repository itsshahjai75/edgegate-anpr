"""Optional Cython IP Binary Compiler for EdgeGate ANPR Core Modules.

Compiles backend/app/services/*.py and backend/app/routers/*.py into native .pyd/.so
machine binaries in desktop/build_protected/backend so source code cannot be decompiled
from PyInstaller bundles. Falls back gracefully if no C compiler is available.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

from setuptools import Extension, setup


ROOT = Path(__file__).resolve().parent.parent
SRC_BACKEND = ROOT / "backend"
STAGING = ROOT / "desktop" / "build_protected" / "backend"


def main() -> int:
    try:
        from Cython.Build import cythonize  # type: ignore
    except ImportError:
        print("[compile_ip] Cython not installed; skipping native IP compilation.")
        return 0

    if STAGING.exists():
        shutil.rmtree(STAGING, ignore_errors=True)
    shutil.copytree(
        SRC_BACKEND,
        STAGING,
        ignore=shutil.ignore_patterns(".venv", "__pycache__", "data", "storage", "logs", "*.pyc"),
    )

    targets: list[Extension] = []
    for sub in ("services", "routers"):
        folder = STAGING / "app" / sub
        for py_file in folder.glob("*.py"):
            if py_file.name == "__init__.py":
                continue
            mod_name = f"app.{sub}.{py_file.stem}"
            targets.append(Extension(mod_name, [str(py_file)]))

    try:
        orig_argv = list(sys.argv)
        sys.argv = ["compile_ip.py", "build_ext", "--inplace"]
        import os

        os.chdir(STAGING)
        setup(
            name="edgegate_ip",
            ext_modules=cythonize(
                targets,
                compiler_directives={"language_level": "3"},
                quiet=True,
            ),
        )
        sys.argv = orig_argv
    except (Exception, SystemExit) as exc:
        print(f"[compile_ip] Native C compiler unavailable or failed ({exc}); using standard bundle.")
        shutil.rmtree(STAGING.parent, ignore_errors=True)
        return 0

    # Remove plain .py source for compiled modules so only native .pyd/.so binaries ship
    for ext_mod in targets:
        src_py = Path(ext_mod.sources[0])
        c_file = src_py.with_suffix(".c")
        if any(src_py.parent.glob(f"{src_py.stem}.*.pyd")) or any(
            src_py.parent.glob(f"{src_py.stem}.*.so")
        ):
            src_py.unlink(missing_ok=True)
            c_file.unlink(missing_ok=True)
    print(f"[compile_ip] Successfully compiled {len(targets)} core IP modules to native binaries.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
