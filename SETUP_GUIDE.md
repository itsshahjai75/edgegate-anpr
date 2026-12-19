# EdgeGate ANPR — Complete Client Installation, Parameter & Operations Guide

> **Estimated Total Setup Time:** **15 – 25 minutes** (zero coding required — auto-discovery pre-fills hardware automatically)  
> **24×7 Internet-Proof Operation:** Runs continuously in the background even when monitors sleep or internet disconnects.

---

## End-to-End Setup & 24×7 Gate Flowchart

![EdgeGate End-to-End Flowchart](docs/screenshots/00_end_to_end_flowchart.png)

### How the End-to-End Flow Works
1. **Install on Client PC:** Run `EdgeGate-ANPR-Setup.exe` (or `Install-EdgeGate-Desktop.bat` / `Install-EdgeGate-macOS.command`). The app registers in System Settings, starts its 24×7 keep-awake background service, and assigns port `18472`.
2. **3-Step Setup Wizard:** Create your Admin login, verify the **Live Video Preview** from auto-detected LAN CCTV/USB cameras, and confirm the auto-detected USB COM + HTTP barrier relay.
3. **Add Residents & Bulk Excel:** Create Resident Profiles (Name, Flat, Mobile, Email) and map vehicles — or download the Excel template, upload in bulk, and fix/export any flagged duplicates or syntax errors.
4. **24×7 Live Scanning (20–25 km/h):** Cameras capture frames continuously in a ring buffer (`0.08s` motion check), snap **3 angles** (Approach, Center, Pass-through), run PaddleOCR, and handle **back-to-back vehicles** via per-plate cooldown even while the barrier stays open.
5. **Dynamic Gate Decision (Default 50% Rule):** **>=50%** (`Auto-Open Threshold`, configurable in Setup & Settings) opens the gate automatically for active members; **<50%** holds the gate **CLOSED** and triggers **Guard Confirmation** (`Confirm & Open Gate` / `Reject`).
6. **Resident App & 90-Day Analysis:** Mapped residents get instant Check-In/Check-Out push alerts with photo and timestamp; admins filter 90-day logs and export **PDF** or **Excel**. Old data (>90 days) auto-deletes FIFO.

---

## Highlighted Parameter Master Guide (What, Why, Where to Get & How to Set)

> [!IMPORTANT]
> Review these highlighted parameters before setting up a client site. Leaving **20–25 km/h Shutter Speed** or **Camera Type (Entry/Exit)** misconfigured is the #1 cause of blurry plates or inverted Check-In/Check-Out logs.

### A. Network & Server Parameters

| Parameter | Importance (Why It Matters) | Where to Get It | How to Set / Recommended Value |
| :--- | :--- | :--- | :--- |
| **`Edge PC LAN IP`** | Required by Resident App & Guard App on Wi-Fi to reach the Edge Server | Windows: `cmd` → `ipconfig` → **IPv4 Address** (e.g. `192.168.1.50`). Also saved in `EdgeGate-Port-Info.txt` | Reserve a **Static DHCP Lease** in your router so the PC IP never changes after power cuts |
| **`Server Port`** | Uncommon port avoids clashes with other CCTV/web software | Pre-checked automatically at install (`EdgeGate-Port-Info.txt`) | Default **`18472`** (auto-reassigns if busy). Allow TCP `18472` in Windows Firewall |
| **`Machine ID`** | Binds your paid AMC license to this specific PC hardware (reinstall-safe) | **Settings & Health → Hardware-Locked AMC & IP License** (e.g. `EG-8F3A...`) | Send `Machine ID` to vendor → receive signed key → paste in **Activate** |

### B. Camera & 20–25 km/h High-Speed Parameters

| Parameter | Importance (Why It Matters) | Where to Get It | How to Set / Recommended Value |
| :--- | :--- | :--- | :--- |
| **`Source URL (RTSP / Webcam)`** | Feeds live video to EdgeGate without exposing camera credentials to users | Auto-scanned in **Add Camera** (`Auto-Scan Hardware`), or Hikvision SADP / Dahua ConfigTool | Hikvision: `rtsp://admin:Pass@192.168.1.200:554/Streaming/Channels/101`<br>Dahua/CP Plus: `rtsp://admin:Pass@192.168.1.200:554/cam/realmonitor?channel=1&subtype=0`<br>USB Webcam: `webcam://0` |
| **`Camera Type (ENTRY / EXIT)`** | Determines whether Resident App & 90-day History label events as **CHECK-IN** or **CHECK-OUT** | Physical lane role of that camera | Set **`ENTRY`** on incoming gate cameras and **`EXIT`** on outgoing lane cameras |
| **`Speed Profile`** | Sets motion polling frequency (`0.08s` for 20–25 km/h vs `0.22s` standard) | **Cameras & ROIs → Add/Edit Camera** | Keep **`HIGH_SPEED_25KMH`** for moving vehicles |
| **`Camera Shutter Speed`** *(Inside CCTV Web UI)* | Prevents motion blur on cars moving at 20–25 km/h | Open camera IP (`http://192.168.1.200`) → Exposure / Image Settings | Set **Shutter = `1/1000s` (or `1/1500s`)**, **FPS = `25–30`**, **H.264 CBR** |
| **`Plate ROI & Windshield ROI`** | Restricts AI motion trigger strictly to the car lane (cuts CPU load & false triggers) | **Cameras & ROIs → Edit ROIs** visual drag box | Green Box = lower-center bumper lane; Amber Box = upper windshield zone |
| **`Per-Plate Cooldown (s)`** | Prevents scanning the *same* car twice while allowing **back-to-back cars** immediately | **Cameras & ROIs → Cooldown (s)** | Default **`5`** seconds (same plate ignored for 5s; next car behind it scans immediately) |

### C. Boom Barrier & Verification Parameters

| Parameter | Importance (Why It Matters) | Where to Get It | How to Set / Recommended Value |
| :--- | :--- | :--- | :--- |
| **`Barrier Driver`** | Controls how EdgeGate opens the boom barrier | Auto-detected in **Setup Wizard** / **Cameras & ROIs** | **`MOCK`** (testing), **`USB_RELAY`** (wired USB), **`HTTP_RELAY`** (LAN API), or **`USB_AND_HTTP`** (both wired USB + LAN API simultaneously) |
| **`USB Serial COM Port`** | Sends 1-second dry-contact trigger to wired USB relay | Auto-scanned via **Detected COM Ports** (or Windows *Device Manager → Ports*) | Assign a high port like **`COM17, COM18`** so it never clashes with standard `COM3` |
| **`HTTP Relay URL`** | Triggers LAN/Wi-Fi relay (Node-RED, ESP32, Shelly, IP Camera Alarm Out) | Relay device IP / API docs or Auto-Discovery scan | Example: `http://192.168.1.241:1880/relay/edgegate?turn=on` |
| **`Auto-Open Threshold (%)`** | Controls minimum accuracy to **open gate automatically** | **Setup Wizard (Step 3)** & **Settings & Health** | Default **`50%`**: accuracy **>= 50%** opens gate automatically for active members/logos |
| **`Guard Confirm Min (%)`** | Controls when low-accuracy scans hold **CLOSED** for Guard Confirmation | **Setup Wizard (Step 3)** & **Settings & Health** | Default **`0%`**: any plate detected **< 50%** stays **CLOSED** until guard clicks Confirm |
| **`Plate Border Colors`** | Visual confidence indicator on Dashboard & Analysis | Automatic UI indicator | **>80% Green**, **50–80% Yellow** (Verified), **<50% Red** (Unverified) |

---

## Step 1: Install EdgeGate ANPR on the Client PC *(~3 min)*

### Windows Client Installation (Shows in Windows Settings)
1. Copy the built installer **`EdgeGate-ANPR-Setup.exe`** (from `desktop/dist_installer/`) OR the **`EdgeGateANPR`** folder (from `desktop/dist/EdgeGateANPR/`) to the client's Gate PC.
2. Double-click **`EdgeGate-ANPR-Setup.exe`** (or **`Install-EdgeGate-Desktop.bat`** inside the folder).
3. The installer automatically:
   - Installs into `%LOCALAPPDATA%\Programs\EdgeGateANPR`
   - Registers **EdgeGate ANPR & Boom Barrier** in **Windows Settings → Apps → Installed apps**
   - Creates a **24×7 Background Task (`EdgeGateANPR24x7`)** and keeps the PC awake even when the monitor sleeps
   - Verifies port **`18472`** (or prompts if busy) and saves **`EdgeGate-Port-Info.txt`**

### macOS Client Installation
1. Open **`EdgeGate-ANPR-macOS.dmg`** and double-click **`Install-EdgeGate-macOS.command`**.
2. Installs `EdgeGateANPR.app` to `/Applications/`, creates a 24×7 `LaunchAgent` (`com.edgegate.anpr`), and starts `caffeinate` sleep prevention.

### How to Completely Uninstall (Shift+Delete Wipe)
- **Windows:** Open **Windows Settings → Apps → Installed apps → EdgeGate ANPR & Boom Barrier → Uninstall** (or double-click `Uninstall-EdgeGate-Desktop.bat`).
- **macOS:** Double-click **`Uninstall-EdgeGate-macOS.command`**.
- **Result:** Stops all background processes, removes Startup/LaunchAgent/Registry entries, and permanently deletes `%LOCALAPPDATA%\EdgeGateANPR` (or `~/Library/Application Support/EdgeGateANPR`) including DB, cache, snapshots, logs, and setup files.

---

## Step 2: Complete the 3-Step First-Time Setup Wizard *(~3 min)*

On first launch, EdgeGate opens the **First-Time Setup Wizard** (no default passwords exist):

![First-Time Setup Wizard](docs/screenshots/01_setup_wizard.png)

- **Step 1 — Create Admin Account:** Enter a secure username (e.g., `gateadmin`) and password (min 6 characters).
- **Step 2 — Connect First Camera (with Live Video Preview):**
  - EdgeGate **auto-scans** LAN IP cameras and local webcams.
  - Select **`ENTRY Gate`** or **`EXIT Gate`**, click **Show Live Stream** / **Save & Test Connection**, and confirm you see live video + `ACTIVE! Resolution ... FPS`.
- **Step 3 — Barrier, Dynamic Thresholds & Cooldown:**
  - Auto-detected USB COM ports and LAN HTTP relays are pre-filled. Choose `MOCK` for initial dry-run or `USB_AND_HTTP` / `USB_RELAY` / `HTTP_RELAY` for live hardware, review **`Auto-Open Threshold` (default `50%`)** and **`Guard Confirm Min` (default `0%`)**, keep cooldown at **`5`** seconds, and click **Finish & Launch Dashboard**.

---

## Step 3: Monitor the Live 24×7 Gate Dashboard *(Daily Operations)*

Sign in on the Login screen to open the **Live 24×7 Gate Dashboard**:

![Login Screen](docs/screenshots/02_login.png)

![Live 24x7 Gate Dashboard](docs/screenshots/03_dashboard.png)

### Highlighted Dashboard Areas
1. **24-Hour Live KPI Bar (Top):** Shows **Last 24h Entries**, **Verified (>=50%)**, **Unverified (<50%)**, **Guard Confirm (50–80%)**, and **Avg Scan Response** (`1.36s`).
2. **Camera Health Cards & Blinking Issue Alerts:**
   - Displays **Connectivity Badge** (`STRONG`, `GOOD`, `POOR`, `OFFLINE`), **Entry/Exit Tag**, **FPS**, **Average Accuracy %**, and **Avg Scan Response Time**.
   - **Blinking Red Alert:** If any camera goes `OFFLINE`, `RECONNECTING`, or drops to `POOR` connectivity, its card pulses red with an explicit **Camera Issue** banner so CCTV staff fix it immediately.
3. **3-Angle Activity Feed & Color-Coded Number Plates:**
   - **Green Border (>80%) / Yellow Border (50–80%):** Verified OCR — auto-opens gate by default (`>=50%` `Auto-Open Threshold`) for registered members/logos.
   - **Red Border (<50%) / Below `Auto-Open Threshold`:** Holds gate **CLOSED** and shows **Confirm & Open Gate / Reject** buttons for the security guard (`PENDING_GUARD_CONFIRM`).
   - **3-Angle Photos + Zoomed Plate Crop:** Every row shows Approach, Center, Pass-through frames + bordered plate crop.
   - **Click Any Plate Number:** Opens the **90-Day Unique Plate Identity History** modal showing Entry/Exit counts, verified/unverified totals, and full timeline.
   - **Map Resident Button:** For any unregistered plate, click **Map Resident** to link it to an existing resident or create a new resident inline.

---

## Step 4: Analysis & Reports Tab (90-Day Filtering + PDF & Excel Export)

Open **Analysis & Reports** in the left sidebar:

![Analysis and Reports Tab](docs/screenshots/09_analysis.png)

### Available Filters, Guard Tags & Sorting
- **1-Click Guard Tag Chips:** Instantly isolate **`All Reverse / Manual / Guard`**, **`IR Remote Open`**, **`Manual Open`**, **`Reverse Unverified`**, **`Guard Confirmed`**, **`Auto ANPR`**, or **`Denied / Unread`** so guards can generate reports for the society/owner independently without vendor support.
- **Search / Field Filters:** Plate Number, Flat Number, Member Name, Status (`Verified >=50%`, `Unverified <50%`, `Green >80%`, `Yellow 50-80%`, `Red <50%`, `Pending Guard Confirm`, `IR Remote / Manual`), Gate Type (`ENTRY` / `EXIT`), Date From/To, and Time Window (`HH:MM` From/To).
- **Sorting:** Most Recent, Oldest First, Member Name (`A → Z` / `Z → A`), Flat (`A → Z` / `Z → A`), Highest Accuracy, and Fastest Response Time.
- **Exports (Self-Contained Owner Reports):** Click **Export Filtered Excel (`.xlsx`)** or **Export Filtered PDF** at the top-right to download formatted reports containing the **Log Tag** column and applied filter summary header ready to share with the owner/client.

---

## Step 5: Residents, Vehicle Mapping & Bulk Excel Upload

Open **Residents & Vehicles**:

![Bulk Excel Upload and Validation](docs/screenshots/10_bulk_excel.png)

1. **Create Resident Profiles:** Store **Member Name**, **Flat Number**, **Mobile Number**, **Email**, and **Resident App Login** (defaults to Mobile Number + PIN).
2. **Map Vehicles:** Every number plate maps to a Resident Profile. When adding a vehicle manually, pick an existing resident or enter new resident details inline.
3. **Bulk Excel Upload & Error Triage:**
   - Click **Download Excel Template (`.xlsx`)** and fill in `Plate Number`, `Member Name`, `Flat Number`, `Mobile Number`, `Email`, `Vehicle Type`.
   - Click **Upload Filled Excel (`.xlsx`)**.
   - Valid rows immediately register as active **Members**.
   - **Duplicates**, **Wrong Plate Syntax** (e.g., invalid symbols/length), and **Missing Fields** are automatically flagged as **Non-Member** in the review table:
     - Click **Fix Row** to edit inline and promote straight to Member, **Delete All Invalid**, or **Export Invalid (`.xlsx`)** to send back for correction and re-upload.

---

## Step 6: Company Logos, Cameras & Live Setup Stream, and Test Lab

### 5-Angle Company Windshield Logos
For fleet/corporate vehicles with windshield stickers, upload up to 5 angles (`front`, `left_angle`, `right_angle`, `night_glare`, `closeup`) under **Company Logos**:

![Company Logos 5-Angle Gallery](docs/screenshots/05_companies.png)

### Add / Edit Cameras with Live Stream Preview & Auto-Discovery
Open **Cameras & ROIs** and click **Add Camera** (or **Edit ROIs**):

![Cameras and Visual ROI Editor](docs/screenshots/06_cameras_roi.png)

![Add Camera Live Preview Modal](docs/screenshots/11_camera_live_add.png)

- Clicking **Add Camera** runs **Auto-Scan Hardware** to detect LAN IP cameras, local webcams, USB COM ports, and LAN relays automatically.
- **Live Camera Preview** renders right inside the modal so installers verify the live video and click **Check Active Status** *before* saving.
- Select **`ENTRY`** or **`EXIT`** and **`20-25 km/h Fast Gate Scan`**, then draw the Green (Plate) and Amber (Windshield) ROIs visually.

### Test Lab (Offline Image Simulation)
Before testing with real cars, upload any vehicle image in **Test Lab** to verify bounding boxes, OCR accuracy %, 5-angle logo scores, and barrier simulation:

![Test Lab Inspection](docs/screenshots/07_test_lab.png)

---

## Step 7: Settings, 90-Day FIFO Retention & Hardware AMC Licensing

Open **Settings & Health**:

![Settings and Health Top](docs/screenshots/08_settings.png)

![Settings 90-Day Retention and AMC License](docs/screenshots/08b_settings_license.png)

- **Master Service Pause:** Pause/Resume all cameras and relays in 1 click without uninstalling.
- **Global Relays (`USB_AND_HTTP`):** Configure default non-clash USB ports (`COM17, COM18`) and HTTP relay URLs.
- **90-Day Rolling Loop Storage:** Shows snapshot file count & storage MB; auto-purges records >90 days FIFO (or click **Run 90-Day Cleanup Now**).
- **Hardware-Locked AMC & IP License:** Displays your **Machine ID** (`EG-...`), AMC expiry status, and **Activate** input for signed vendor keys.
- **Cloudflare Tunnel & Trace Log:** Enable zero-port-forwarding HTTPS remote access and download `edgegate_trace.log`.

---

## Step 8: Mobile Apps (Resident User App vs. Admin/Guard App)

### A. EdgeGate Resident App (`resident_app/`) — For Flat Members
- **Purpose:** Individual log & live Check-In / Check-Out push alerts strictly for the logged-in resident's own mapped vehicles.
- **How Residents Sign In:**
  1. Install the **EdgeGate Resident** APK built from `resident_app/`.
  2. Enter the **Gate Server URL** (e.g., `http://192.168.1.50:18472` on Wi-Fi or `https://gate.yourdomain.com` remotely).
  3. Sign in with their **Mobile Number** (or assigned `app_username`) and **PIN / Password**.
  4. View their registered plates, filter **All / Check-In / Check-Out**, inspect vehicle photos + plate crops + exact timestamps, and receive real-time alerts whenever their car enters or exits.

### B. EdgeGate Guard / Admin App (`mobile/`) — For Security Staff
- Install `mobile/build/app/outputs/flutter-apk/app-release.apk` for guards to view live CCTV streams, override boom barriers manually, and hear high-priority denied alarms.

---

## Frequently Asked Questions (FAQ) & Troubleshooting

### 1. Why didn't EdgeGate show up in Windows Settings → Installed Apps earlier?
Older `.bat` installs only created shortcuts. The updated **`EdgeGate-ANPR-Setup.exe`** and **`Install-EdgeGate-Desktop.bat`** register `EdgeGateANPR` in `HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\EdgeGateANPR` so it appears natively in Windows Settings and uninstalls cleanly with full Shift+Delete cleanup.

### 2. Does EdgeGate stop scanning if the monitor turns off or Windows goes idle?
No. EdgeGate registers a **24×7 headless background service** (`EdgeGateANPR24x7` on Windows / `LaunchAgent` on macOS) and asserts OS keep-awake (`ES_SYSTEM_REQUIRED` on Windows, `caffeinate` on macOS). The screen can turn off to save power while ANPR continues 24×7.

### 3. Why is a car driving at 20–25 km/h blurry or unread?
Most CCTV cameras ship with slow night/auto shutter speeds (1/25s–1/50s), which smear license plates at 25 km/h. Log into the camera's web page (`http://192.168.1.200`), set **Shutter Speed = `1/1000s` (or faster)**, **FPS = `25–30`**, and keep EdgeGate's **Speed Profile** on **`HIGH_SPEED_25KMH`**.

### 4. What happens if two cars enter back-to-back while the boom barrier is still open?
EdgeGate uses **per-plate cooldown** rather than freezing the entire gate. Car A triggers and opens the barrier; Car B entering 1.5 seconds behind Car A has a different plate, so it is **immediately scanned, verified/unverified, logged, and keeps the barrier open**.

### 5. How do the dynamic Open Gate threshold (default 50%) and plate border colors work?
- **Auto-Open Threshold (Default `50%`, adjustable in Setup Wizard & Settings):** Active members/logos detected at **>= 50%** open the boom barrier automatically.
- **Below Auto-Open (`< 50%` by default):** The boom barrier stays **CLOSED** (not open) and triggers **Guard Confirmation** (`PENDING_GUARD_CONFIRM`) on the Dashboard so a guard can verify the photo and click **Confirm & Open Gate**.
- **Plate Border Colors:** **Green (> 80%)**, **Yellow (50% – 80%)**, **Red (< 50%)** give instant visual accuracy feedback.

### 6. How does the 90-day data limit work?
EdgeGate tracks every unique number plate across a **90-day rolling window**. Any scan logs, 3-angle snapshots, and plate crops older than 90 days are automatically deleted **first-in-first-out (FIFO)** for all users to protect local disk space.

### 7. What happens to bulk-uploaded Excel rows with wrong syntax or duplicates?
Valid rows are immediately imported as **Members** and linked to Resident Profiles. Duplicates, badly formatted plates, or missing fields are separated into the **Flagged / Non-Member** list where admins can fix them inline, delete all invalid rows, or **Export Invalid (`.xlsx`)** to send back for correction.

### 8. Will uninstalling and reinstalling on the same client PC break their AMC license?
No. The `Machine ID` (`EG-...`) is computed from the PC's hardware UUIDs. Uninstalling wipes all local data (`%LOCALAPPDATA%\EdgeGateANPR`), and if the client re-approaches you and re-installs on the **same PC**, their `Machine ID` stays identical so their signed AMC key activates cleanly.

### 9. Why did a camera card start blinking red on the Dashboard?
Any camera that goes `OFFLINE`, `RECONNECTING`, or drops to `POOR` connectivity (`<4 FPS` or stale frames) flashes a red alert border with the exact error reason (e.g., wrong password, PoE switch unplugged, or IP changed) so CCTV staff notice immediately.

### 10. How do I trigger both a wired USB relay and a network/API boom barrier together?
Select **`USB_AND_HTTP`** as the Barrier Driver in **Cameras & ROIs** (or **Settings & Health**), verify the auto-detected USB port (e.g. `COM17`) and LAN HTTP URL, and choose **`ANY`** (Either/Or) or **`ALL`** policy. EdgeGate dispatches both simultaneously in parallel threads.

### 11. What is Reverse Logging (when a guard opens with an IR remote or manual override, or OCR cannot read the plate)?
Even if the camera cannot read the number plate or a guard opens the boom barrier manually / via IR remote:
- **Software Manual Open:** Clicking **Manual Open** in Web or Guard App automatically triggers EdgeGate to grab **3-angle photos**, attempt OCR, and store the entry as **`REVERSE_UNVERIFIED`** (or Verified if matched) with all 3 images.
- **External Handheld IR Remote:** A standalone handheld IR remote talks directly to the barrier motor board. To notify EdgeGate instantaneously, wire the boom barrier's **Open Limit Switch (`AUX` / `OPEN_OUT`)** to either your IP camera's **Alarm-In** / ESP32 / Node-RED pushing `POST /api/barrier/{camera_id}/reverse-trigger`, or paste a status endpoint into **Reverse-Log Sensor URL** inside **Cameras & ROIs**. Even without extra wiring, any vehicle moving through the gate ROI whose plate cannot be read still has all **3 angle photos** saved as **Unverified** in your 90-day database.
