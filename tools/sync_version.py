"""Single-source version synchronizer driven strictly by root VERSION.json."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
VERSION_FILE = ROOT / "VERSION.json"


def main() -> int:
    data = json.loads(VERSION_FILE.read_text(encoding="utf-8"))
    version = str(data["version"]).strip()
    build_date = str(data["build_date"]).strip()
    build_parts = [int(p) for p in version.split(".")[:3]]
    build_num = build_parts[0] * 10000 + build_parts[1] * 100 + build_parts[2]

    # 1. web/src/version.js (fallback constants; Vite build also injects VERSION.json directly)
    (ROOT / "web" / "src" / "version.js").write_text(
        f"export const WEB_VERSION = typeof __APP_VERSION__ !== 'undefined' ? __APP_VERSION__ : '{version}';\n"
        f"export const BUILD_DATE = typeof __BUILD_DATE__ !== 'undefined' ? __BUILD_DATE__ : '{build_date}';\n",
        encoding="utf-8",
    )

    # 2. web/package.json
    pkg_path = ROOT / "web" / "package.json"
    pkg = json.loads(pkg_path.read_text(encoding="utf-8"))
    pkg["version"] = version
    pkg_path.write_text(json.dumps(pkg, indent=2) + "\n", encoding="utf-8")

    # 3. desktop/installer.iss
    iss_path = ROOT / "desktop" / "installer.iss"
    iss_text = iss_path.read_text(encoding="utf-8")
    iss_text = re.sub(r"(?m)^AppVersion=.*$", f"AppVersion={version}", iss_text)
    iss_path.write_text(iss_text, encoding="utf-8")

    # 4. desktop/Setup.bat
    setup_bat = ROOT / "desktop" / "Setup.bat"
    sb_text = setup_bat.read_text(encoding="utf-8")
    sb_text = re.sub(r"Unified Setup v[0-9]+\.[0-9]+\.[0-9]+", f"Unified Setup v{version}", sb_text)
    setup_bat.write_text(sb_text, encoding="utf-8")

    # 5. mobile/pubspec.yaml & resident_app/pubspec.yaml
    for app_dir, offset in (("mobile", 10), ("resident_app", 2)):
        pub_path = ROOT / app_dir / "pubspec.yaml"
        pub_text = pub_path.read_text(encoding="utf-8")
        pub_text = re.sub(r"(?m)^version:\s*.*$", f"version: {version}+{build_num % 100 + offset}", pub_text)
        pub_path.write_text(pub_text, encoding="utf-8")

    # 6. mobile Dart version strings
    models_path = ROOT / "mobile" / "lib" / "models" / "anpr_models.dart"
    m_text = models_path.read_text(encoding="utf-8")
    m_text = re.sub(
        r"mobileAppVersion\s*=\s*'[^']*'",
        f"mobileAppVersion = '{version}'",
        m_text,
    )
    models_path.write_text(m_text, encoding="utf-8")

    login_dart = ROOT / "mobile" / "lib" / "screens" / "login_screen.dart"
    l_text = login_dart.read_text(encoding="utf-8")
    l_text = re.sub(
        r"EdgeGate Mobile v[0-9]+\.[0-9]+\.[0-9]+",
        f"EdgeGate Mobile v{version}",
        l_text,
    )
    login_dart.write_text(l_text, encoding="utf-8")

    print(f"Synchronized all modules to v{version} (build {build_date})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
