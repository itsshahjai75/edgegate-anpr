# EdgeGate Gated Community Platform — Complete Engineering Plan (Member App + Guard App + Admin Web)

**Status:** DRAFT FOR APPROVAL (NO CODE CHANGES STARTED PER REQUEST #7)
**Target Platform:** Unified EdgeGate Ecosystem (`Member App` + `Guard App` — brother/sister apps powered by the existing offline-first EdgeGate Server, ANPR Engine, and SQLite/PostgreSQL Sync)

---

## 1. Vision & Product Architecture

Transform EdgeGate from an ANPR + Boom Barrier controller into a **full-featured MyGate-equivalent Gated Community Operating System** consisting of two tightly coupled, role-isolated companion apps plus the Admin Control Panel:

1. **EdgeGate Resident / Member App (Flutter Mobile + Resident Web Portal)**
   - **Pre-Approve Visitors, Deliveries, Cabs & Daily Help** (OTP / 6-digit Passcode, QR Gate Pass, Frequent/Recurring Passes)
   - **Instant Interactive Entry Approval Ring / Push Notification:** When a visitor/delivery/cab arrives at the gate, Resident receives a live ring/alert with photo, name, phone, purpose, and **Approve / Deny / Leave at Gate** buttons — updating the Guard's tablet/phone and ANPR barrier in `< 1s`.
   - **ANPR Vehicle & Family Hub:** Live IN/OUT alerts with 3-angle snapshots, one-tap **Lock/Unlock Vehicle Access**, add family vehicles/drivers, Kid Exit Approval alerts, Guest Vehicle Temporary ANPR Whitelist (auto-opens barrier only for approved date/time window!).
   - **Daily Help & Staff Attendance:** Maid/Cook/Driver/Nanny passcodes, live Check-In/Check-Out attendance alerts, ratings, and availability across flats.
   - **Community Noticeboard, Helpdesk Complaints, Amenity Booking, Maintenance Billing & Polls/Intercom.**

2. **EdgeGate Guard App (Android Tablet / Gate Mobile — Kiosk-First Zero-Training UI)**
   - **1-Tap Entry Flows (Zero Typing Where Possible):** Cab (last-4-digit plate), Delivery (Swiggy/Zomato/Amazon/Flipkart/Blinkit brand selector -> automatic "Leave at Gate" or Ring), Guest (Passcode/QR scan or 1-tap photo + Flat select -> triggers Resident ring), Daily Help / Vendor (Passcode/Face/Quick Search).
   - **Integrated ANPR & Boom Barrier Cockpit:** Shows live verified/unverified vehicle detections, Yellow-tier Confirm Open / Reject buttons, Reverse-Logging capture button, Expected Visitors & Pre-Approved Guest Vehicles list.
   - **Parcel & Drop-at-Gate Management:** Collect parcel photo + handover OTP to flat resident.
   - **Guard Patrol / Checkpoint NFC/QR Scanning, Overstay Alerts, Emergency SOS Dispatch, Shift Handover Log.**

3. **EdgeGate Admin Panel (Existing Web + Desktop Master Console)**
   - Centralized Society/Tower/Flat directory, RBAC User & Committee management, ANPR camera/barrier engine, Society Accounting/Notices, Multi-Gate rules, Guard roster & SLA monitoring, and Audit Trails — with **instant real-time sync** to every Member and Guard app via WebSockets + Offline Alert Queue.

---

## 2. Database & Authorization Architecture (RBAC + Isolation)

### 2.1 Roles & Strict Data Access Matrix
| Role | Access Scope | Portal / App |
|---|---|---|
| `superadmin` / `society_admin` | Full Society config, billing, towers/flats, cameras, ANPR, guards, notices, audit logs | Web Admin + Desktop + Mobile |
| `committee` | Notices, complaints, amenity approvals, society reports (read-only on hardware) | Web Admin + Member App |
| `guard` | Gate Check-In/Out, Passcode/QR validation, ANPR Confirm/Reject, Manual Barrier, SOS, Patrol | Guard App + Gate Kiosk Web |
| `resident` (Owner / Tenant / Family Member) | **Strictly isolated to own Flat(s)**: Family members, Vehicles, Visitors, Daily Help, Parcels, Complaints, Dues, Personal ANPR logs | Member App + Resident Web |

### 2.2 New Relational Data Models (Backward-Compatible SQLite WAL / PostgreSQL)
1. `societies`, `towers_blocks`, `flats_units` (Wing, Floor, Unit, Intercom Ext, Owner vs Tenant occupancy)
2. `visitor_passes` (`id`, `flat_id`, `created_by_user_id`, `visitor_type` [GUEST/DELIVERY/CAB/SERVICE/VIP], `visitor_name`, `visitor_phone`, `company_brand`, `vehicle_plate`, `passcode_6digit`, `qr_token`, `valid_from`, `valid_until`, `max_entries`, `allow_anpr_auto_open`, `status` [ACTIVE/USED/EXPIRED/REVOKED])
3. `gate_visits` (`id`, `flat_id`, `camera_id`, `guard_user_id`, `visitor_name`, `visitor_phone`, `visitor_type`, `company_brand`, `vehicle_plate`, `photo_path`, `entry_time`, `exit_time`, `approval_status` [PRE_APPROVED/PENDING_RESIDENT/APPROVED/DENIED/LEAVE_AT_GATE/OVERSTAY], `scan_log_id`)
4. `daily_help_staff` & `flat_staff_links` (Maid/Driver/Cook passcode, category, photo, daily IN/OUT log, linked flats)
5. `parcels` (Courier company, tracking photo, gate pickup vs handover OTP, collector guard, status)
6. `helpdesk_tickets`, `ticket_comments` (Plumbing/Electrical/Security/ANPR complaints, SLA timers, photos)
7. `notices`, `polls`, `amenities`, `amenity_bookings`, `patrol_checkpoints`, `patrol_logs`, `sos_alerts`
8. `device_tokens` (FCM / APNS / WebPush tokens per user + flat for Wake-Up Call / Ring Alerts)

---

## 3. Complete Feature Matrix (MyGate Member + Guard Parity)

### A. Resident / Member App Features
1. **Visitor & Gate Management**
   - 1-Tap **Invite Guest / Party / Group Pass** (Share Passcode/QR via WhatsApp/SMS).
   - **Pre-Approve Delivery / Cab / Urban Company** (Single / Recurring schedule, Option: "Always Leave at Gate").
   - **Real-Time Entry Ring Screen:** Full-screen Allow / Deny / Call Guard / Leave at Gate prompt on arrival.
   - **Temporary Guest Vehicle ANPR Access:** Attach visitor's plate number to an invite so ANPR automatically recognizes and opens the gate for that visitor within the permitted time window!
2. **Vehicle & ANPR Security (Already Integrated!)**
   - Live Check-In / Check-Out feed with 3-angle photos & camera timestamp.
   - **Vehicle Lock / Vacation Mode:** Lock any owned vehicle in 1 tap so even valid ANPR reads hold the barrier CLOSED & trigger theft alert!
   - Resident-only **90-day Vehicle Timeline** & Downloadable History.
3. **Daily Help & Staff**
   - View assigned Maid/Cook/Nanny/Driver Check-In & Check-Out times live.
   - Search society-verified helpers available in the complex, rate & manage access passcodes.
4. **Parcel & Delivery Tracking**
   - Instant alert when parcel is collected at gate; pickup OTP verification.
5. **Society & Community**
   - Official Noticeboard, Emergency Contacts directory, Maintenance Due View & Payment Receipts, Amenity Booking (Clubhouse/Court/Hall), Helpdesk Ticketing, Community Polls & Marketplace.
6. **Panic / SOS Button**
   - Instant silent or siren SOS trigger to Guard Room & nearby Security Supervisor with Flat number & medical/fire/intrusion category.

### B. Guard App Features (Fast 3-Second Gate Handling)
1. **Visual Entry Tiles:** `Guest` · `Delivery` · `Cab` · `Service/Worker` · `Daily Help` · `Vehicle/ANPR`
2. **6-Digit Passcode & QR Scanner:** Instant Offline Validation against SQLite cache even if internet drops!
3. **Smart ANPR + Unverified Gate Console:**
   - Live stream of ANPR detections, Yellow-tier **Confirm / Reject**, Reverse Log capture, Expecting Guest Vehicle tags.
   - Alerts when a locked resident vehicle attempts exit (`THEFT / LOCKED VEHICLE ALERT`).
4. **Inside Complex / Exit Checkout:** One-tap "Vehicles & Visitors Inside Now", Overstay highlighting (`>4h` delivery/cab alerts), Bulk Exit clearance.
5. **Guard Patrol & Attendance:** Selfie check-in/out at shift change + NFC/QR patrol tour verification across perimeter checkpoints.

---

## 4. Real-Time End-to-End Flow Example (Visitor + Vehicle)

1. **Member creates Guest Pass** for Flat `A-402` (`Rohan Sharma`, Plate `GJ01AB9999`, Auto-ANPR valid Today 10:00–22:00).
   -> Edge Server stores `VisitorPass` + syncs via `WebSocket (data_sync)` to **all Guard Apps** and **ANPR Engine** in `< 200ms`.
2. **Scenario A (With Vehicle at ANPR Gate):**
   - `GJ01AB9999` approaches Entry Camera (`20–25 km/h`).
   - `PlateRecognizer` reads `GJ01AB9999` -> matches active `VisitorPass` -> marks `AUTHORIZED_GUEST_VEHICLE` -> opens boom barrier (if enabled) -> pushes Check-In alert + 3 snapshots to **Flat A-402 Member App** & updates **Guard App "Visitors Inside"** list.
3. **Scenario B (Walk-In Delivery / Unapproved Cab):**
   - Guard taps **Delivery -> Zomato**, taps Flat **A-402**, snaps photo (optional).
   - Edge Server stores `PENDING_RESIDENT` `GateVisit` and fires WebSocket + FCM **Interactive Approval Ring** to every registered device of **A-402**.
   - Member taps **Approve** (or **Leave at Gate**) -> Edge Server updates `GateVisit` -> pushes instant green ding + popup to Guard tablet -> Guard opens boom barrier (logged cleanly as `RESIDENT_APPROVED`) -> Member sees `Checked In at 14:32`.

---

## 5. Phased Implementation Task List (Awaiting Approval)

| Phase | Deliverables | Key Modules | Est. Scope |
|---|---|---|---|
| **Phase 1: Core Gated Schema, RBAC & Auth** | `societies`, `towers`, `flats`, `guard` role, `visitor_passes`, `gate_visits`, multi-user flat access | `models.py`, `schemas.py`, `routers/community_auth.py` | 3–4 days |
| **Phase 2: Visitor Passes, Passcode/QR & Approval Ring** | Visitor invite API, Passcode/QR offline validation, ANPR Guest Vehicle whitelist integration, WS Approval Ring + FCM | `routers/visitors.py`, `routers/guard_gate.py`, `scan_processor.py`, `ws_hub.py` | 4–5 days |
| **Phase 3: EdgeGate Guard App (Flutter + Web Kiosk)** | Fast-tile Guard UI, QR Scanner, ANPR Confirm Cockpit, Delivery/Parcel, Inside/Overstay tracker, SOS Receiver, Patrol | `mobile/lib/screens/guard/*`, `web/src/pages/guard/*` | 5–6 days |
| **Phase 4: EdgeGate Member App (Flutter + Resident Web)** | MyGate-style Home Hub, Quick Pass/Invite, Vehicle Lock/Timeline, Daily Help, Notices, Helpdesk, Amenities, SOS Button | `mobile/lib/screens/member/*`, `web/src/pages/member/*` | 6–7 days |
| **Phase 5: Daily Help, Parcels, Helpdesk & Society Admin** | Maid/Staff attendance, Parcel OTP, Ticket SLA tracking, Amenity calendar, Patrol QR checkpoints, E2E QA & Release | `routers/daily_help.py`, `routers/helpdesk.py`, `qa/qa_gated_e2e.py` | 4–5 days |

---

## 6. Offline Resilience & Privacy Guarantees
- **100% LAN Offline Operation:** All Passcodes, QR validation, ANPR vehicle checks, Guard-to-Resident rings on local Wi-Fi, and SQLite WAL writes work with **zero internet**.
- **Strict Tenant Privacy:** Residents ONLY receive events and snapshots for their own `flat_id` / `resident_id` enforced at JWT + SQL query + WebSocket Hub layers (`ws_hub.py`). CCTV camera RTSP credentials remain encrypted/hidden strictly on the Edge Server.
- **Zero Impact on ANPR / Third-Party CCTV:** Community features reuse SQLite/FastAPI event loops asynchronously without touching camera frame pipelines.

---
**Next Step:** Review and approve Phases 1–5 (or prioritize specific modules such as Visitor/Guard Flow first), and implementation can begin cleanly on top of the stabilized `v2.1.x` ANPR core.
