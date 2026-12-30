# EdgeGate ANPR — 24×7 Autonomous Gate, Optional Boom Barrier & Alert System

A self-contained, edge-first **ANPR + 5-Angle Company Windshield Logo + Optional Boom Barrier + Resident Alert** platform engineered for **20–25 km/h vehicle speeds**, **all vehicle classes (2-Wheeler, 3-Wheeler, 4-Wheeler, Heavy)**, and **back-to-back traffic**. All camera streams, SQLite WAL lookups, PaddleOCR/ONNX inference, 3-type image captures (`Main`, `Marked Plate & Status`, `Pure Plate`), and USB/HTTP relay triggers execute **100% locally** on the client's Edge PC (`192.168.1.x`) and stay awake **24×7** even when monitors sleep or internet drops.

> ### Download Compiled Client Packages (`v2.1.10`)
> Ready-to-deploy builds (Windows PC Edge System + Android Guard & Member APKs) are published under **GitHub Releases**:
> - **[Download Windows System `EdgeGateANPR-Windows-v2.1.10.zip`](https://github.com/itsshahjai75/edgegate-anpr/releases/download/v2.1.10/EdgeGateANPR-Windows-v2.1.10.zip)** — extract and double-click **`Setup.bat`** on the client PC (detects & preserves existing DB on upgrade; `Uninstall.bat` keeps data by default).
> - **[Download Guard Android App `EdgeGate-Guard-App-v2.1.10.apk`](https://github.com/itsshahjai75/edgegate-anpr/releases/download/v2.1.10/EdgeGate-Guard-App-v2.1.10.apk)** — gate monitor, Wi-Fi/Internet failover, boom barrier control, vehicle confirm/reject, PDF/Excel download & WhatsApp sharing.
> - **[Download Member Android App `EdgeGate-Resident-App-v2.1.10.apk`](https://github.com/itsshahjai75/edgegate-anpr/releases/download/v2.1.10/EdgeGate-Resident-App-v2.1.10.apk)** — resident entry/exit logs over Gate Wi-Fi or Internet HTTPS.
> - **[Download `EdgeGate_ANPR_Setup_Guide.pdf`](https://github.com/itsshahjai75/edgegate-anpr/releases/latest)** | **[All Releases](https://github.com/itsshahjai75/edgegate-anpr/releases)**

> **New to EdgeGate or installing on a client site?** Follow the **[Complete DIY Step-by-Step Setup & Parameter Guide (SETUP_GUIDE.md)](SETUP_GUIDE.md)** with live UI screenshots, highlighted parameter tables (what it does, where to get it, how to set it), and FAQ. PDF manuals with all images are available in [`docs/EdgeGate_ANPR_README.pdf`](docs/EdgeGate_ANPR_README.pdf) and [`docs/EdgeGate_ANPR_Setup_Guide.pdf`](docs/EdgeGate_ANPR_Setup_Guide.pdf).

---

## End-to-End Client Setup & 24×7 Gate Flowchart

![EdgeGate ANPR End-to-End Flowchart](docs/screenshots/00_end_to_end_flowchart.png)

---

## Architecture Overview

| Layer | Folder | Role |
| :--- | :--- | :--- |
| **Edge Backend & AI** | [`backend/`](backend/) | FastAPI, SQLite (WAL mode + auto-migrations), decoupled vehicle-only ROI capture (2W/3W/4W/Heavy auto-classification), 3-image capture (`Main`, `Marked Plate & Status`, `Pure Plate`), PaddleOCR + 5-angle cosine logo matcher, per-plate back-to-back cooldown, optional boom barrier (`NONE`/`MOCK`/`USB_RELAY`/`HTTP_RELAY`/`USB_AND_HTTP`), 30-day default FIFO retention + filtered/bulk delete, bulk Excel validation, PDF/Excel reports, hardware-locked Ed25519 AMC licensing, and Cloudflare Tunnel manager |
| **Web Admin Console** | [`web/`](web/) | React + Vite + Tailwind CSS console served on port `18472` with **Dashboard** (24h KPIs, blinking camera issue alerts, `Vehicle Type` / `Owner Name` / `Flat No.` + 3-thumbnail lightbox, color-coded plate borders, Guard Confirm, audio/Windows unverified alarms), **Analysis & Reports** (all filters + single/bulk/filtered delete + PDF/Excel export), **Residents & Vehicles**, **Cameras & ROIs**, **Test Lab**, and **Settings & Health** |
| **Desktop 24×7 Installer** | [`desktop/`](desktop/) | Unified Windows package (`EdgeGateANPR.exe` + generic **`Setup.bat`** + pendrive-safe **`Uninstall.bat`**); macOS `.app` / `.dmg` scripts; OS System Settings registration, 24×7 sleep prevention, and permanent Shift+Delete wipe of PC files |
| **Admin / Guard App** | [`mobile/`](mobile/) | Flutter Material 3 guard & admin console with Local LAN / Remote HTTPS switcher, live proxied CCTV, manual barrier override, and high-priority alarms for unverified / pending / reverse events |
| **Resident User App** | [`resident_app/`](resident_app/) | Dedicated Flutter Resident-only app strictly scoped to the resident's mapped vehicles, showing Check-In / Check-Out logs with photos, plate crops, timestamps, and real-time push alerts |
| **Vendor Licensing Tool** | [`tools/`](tools/) | Build & documentation helpers (`build_docs_pdf.py`; vendor signing key script stays excluded from public git) |
| **Automated QA Gates** | [`qa/`](qa/) | Phase 1–5 verification scripts + [`qa_v2_features.py`](qa/qa_v2_features.py) (21 integration checks) |

---

## 1. How to Build & Install on a Client System

### Step A — Build the Protected Client Package (On Your Developer PC)
1. **Windows Build:**
   Run [`desktop/build_windows.bat`](desktop/build_windows.bat):
   - Builds the React Admin UI (`web/dist/`).
   - Runs [`desktop/compile_ip.py`](desktop/compile_ip.py) (compiles `backend/app/services/*` and `backend/app/routers/*` to native `.pyd` binaries if a C compiler is available).
   - Packages the single clean client folder `desktop/dist/EdgeGateANPR/` (`EdgeGateANPR.exe` + `_internal/` + **`Setup.bat`** + **`Uninstall.bat`**).
   - If Inno Setup (`iscc`) is installed, also builds `desktop/dist_installer/Setup.exe`.
2. **macOS Build:**
   Run [`desktop/build_mac.sh`](desktop/build_mac.sh) on macOS to produce `desktop/dist_installer/EdgeGate-ANPR-macOS.dmg` containing `EdgeGateANPR.app`, `Install-EdgeGate-macOS.command`, and `Uninstall-EdgeGate-macOS.command`.

> [!IMPORTANT]
> **Protect Your IP & AMC:** Ship **only** `EdgeGateANPR-Windows.zip` (or the `desktop/dist/EdgeGateANPR/` folder) to the client PC. **Never** copy `tools/generate_license.py`, raw `.py` source folders, or `qa/` onto the client system.

---

### Step B — Install on the Client Gate PC (Zero-CLI)

#### On Windows (Client PC)
- **Option 1 (Download Release ZIP):** Extract `EdgeGateANPR-Windows.zip`, open `EdgeGateANPR/`, and double-click **`Setup.bat`**.
- **Option 2 (Pendrive Folder Installer):** Copy `desktop/dist/EdgeGateANPR/` onto a pendrive and double-click **`Setup.bat`** (eject pendrive safely after setup completes). **`Uninstall.bat`** uninstalls only from the PC and never deletes pendrive files.
- **What happens automatically:**
  1. Installs into `%LOCALAPPDATA%\Programs\EdgeGateANPR`.
  2. Registers **EdgeGate ANPR & Boom Barrier** in **Windows Settings → Apps → Installed apps** (so it appears natively in System Settings).
  3. Registers a **24×7 background service** (`EdgeGateANPR24x7` Scheduled Task + Startup Registry entry running `--headless-server --no-prompt`) and enables Windows `ES_SYSTEM_REQUIRED` so scanning continues 24×7 even when monitors turn off.
  4. Pre-checks uncommon port **`18472`**; if occupied, prompts for a free port and writes `EdgeGate-Port-Info.txt` + `%LOCALAPPDATA%\EdgeGateANPR\config.json`.
  5. Opens the **3-Step First-Time Setup Wizard** in the browser/window.

#### On macOS (Client Mac)
1. Open `EdgeGate-ANPR-macOS.dmg` and double-click **`Install-EdgeGate-macOS.command`**.
2. Copies `EdgeGateANPR.app` to `/Applications/`, registers `~/Library/LaunchAgents/com.edgegate.anpr.plist` (`KeepAlive=true`, `RunAtLoad=true`), starts `caffeinate -i -s` to prevent system sleep, and launches the Console.

---

### Step C — Activate Hardware-Locked AMC License (Reinstall-Safe)
1. On the client PC, open **Settings & Health → Hardware-Locked AMC & IP License** and copy the client's **Machine ID** (example: `EG-8F3A12B9C4D0E123`).
2. On your developer PC, run [`tools/generate_license.py`](tools/generate_license.py):
   ```bash
   backend\.venv\Scripts\python.exe tools\generate_license.py --machine-id EG-8F3A12B9C4D0E123 --client "Skyline Residency" --days 365
   ```
3. Paste the generated signed key into **Settings & Health → Activate**.
   - Works **100% offline** via embedded Ed25519 public key.
   - If the client uninstalls and later re-installs on the **same PC**, the `Machine ID` remains identical so renewal/re-activation works seamlessly without hardware conflict.

---

### Step D — Complete Permanent Uninstall (Client Offboarding / Wipe)
- **Windows:** Open **Windows Settings → Apps → Installed apps → EdgeGate ANPR & Boom Barrier → Uninstall** (or run `Uninstall-EdgeGate-Desktop.bat`).
- **macOS:** Double-click **`Uninstall-EdgeGate-macOS.command`**.
- **Permanent Shift+Delete Wipe:** Stops `EdgeGateANPR` & `cloudflared`, removes the Scheduled Task / LaunchAgent / Registry keys / Shortcuts, and **permanently deletes** the install directory, `%LOCALAPPDATA%\EdgeGateANPR` (`anpr.db`, snapshots, logs, cache, license state), and setup files.

---

## 2. Dynamic Gate Decision Rules & 90-Day Identity Model

EdgeGate's gate opening threshold is **dynamically configurable** during **Setup Wizard (Step 3)** and anytime in **Settings & Health**:

| Condition (Default Rule) | Plate Border Color | Verification Status | Boom Barrier Behavior |
| :--- | :--- | :--- | :--- |
| **≥ 50%** *(Configurable `Auto-Open Threshold`, default `50%`)* | **>80% Green**, **50–80% Yellow** | **Verified** (`GREEN_AUTO` / `YELLOW_GUARD`) | **Auto-opens gate immediately** for active Residents / Company Logos (unregistered stays **CLOSED**) |
| **< 50%** *(Below `Auto-Open Threshold`, ≥ `Guard Confirm Min` default `0%`)* | **Red** (`<50%`) | **Guard Confirmation** (`PENDING_GUARD_CONFIRM`) | Barrier stays **CLOSED (not open)** until Guard clicks **Confirm & Open Gate** on Dashboard |
| **Below `Guard Confirm Min` / Unread** | **Red** | **Unverified / Denied** (`RED_DENIED`) | Barrier stays **CLOSED**; logged with 3-angle evidence |

- **3-Angle Capture:** Every trigger saves 3 sequential views (Approach, Center, Pass-through) plus a zoomed color-bordered plate crop.
- **Reverse Logging (Manual / IR Remote Open):** When a guard opens the gate manually or via an IR remote (wired via Boom Limit Switch / IP Cam Alarm-In to `POST /api/barrier/{id}/reverse-trigger`, polled via `reverse_sensor_url`, or triggered by ROI motion), EdgeGate snaps all 3 angle images, attempts OCR, and if unreadable logs it as **`REVERSE_UNVERIFIED`** (`Unverified`) with all 3 photos stored for 90 days.
- **90-Day Unique Plate Identity & FIFO Loop:** Clicking any number plate opens its 90-day Entry/Exit timeline and verified/unverified counts. Records & images older than 90 days are purged automatically FIFO.

---

## 3. Running from Source & Automated QA Gates

- **Windows Source Launch:** `deploy\start.bat`
- **Linux / macOS Source Launch:** `./deploy/start.sh`
- **Docker Compose:** `cd deploy && docker compose up -d --build`
- **Automated QA Suite:**
  ```bash
  backend\.venv\Scripts\python.exe -u qa\qa_phase1.py
  backend\.venv\Scripts\python.exe -u qa\qa_phase2.py
  backend\.venv\Scripts\python.exe -u qa\qa_phase3.py
  backend\.venv\Scripts\python.exe -u qa\qa_v2_features.py
  ```
