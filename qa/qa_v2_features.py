"""Comprehensive End-to-End Verification for EdgeGate ANPR v2 Upgrades."""

from __future__ import annotations

import io
import os
import shutil
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import cv2
import numpy as np
from fastapi.testclient import TestClient
from openpyxl import Workbook


ROOT_DIR = Path(__file__).resolve().parent.parent
TMP_DIR = Path(tempfile.mkdtemp(prefix="edgegate_qa_v2_"))
os.environ["ANPR_DATA_DIR"] = str(TMP_DIR / "data")
os.environ["ANPR_STORAGE_DIR"] = str(TMP_DIR / "storage")
os.environ["ANPR_LOGS_DIR"] = str(TMP_DIR / "logs")
os.environ["ANPR_JWT_SECRET"] = "qa-v2-test-secret-key"

sys.path.insert(0, str(ROOT_DIR / "backend"))
sys.path.insert(0, str(ROOT_DIR))

from app.config import SNAPSHOTS_DIR  # noqa: E402
from app.database import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Camera, ScanLog  # noqa: E402
from app.services.motion_detector import ROIMotionDetector  # noqa: E402
from app.services.retention_manager import retention_manager  # noqa: E402
from app.services.scan_processor import classify_verification_tier, scan_processor  # noqa: E402
from tools.generate_license import generate_license  # noqa: E402


def _make_dummy_frame(label: str) -> np.ndarray:
    img = np.full((360, 640, 3), 240, dtype=np.uint8)
    cv2.putText(img, label, (120, 190), cv2.FONT_HERSHEY_SIMPLEX, 1.5, (20, 20, 20), 3)
    return img


def run_all() -> None:
    import time
    with TestClient(app) as client:
        # Wait briefly for PaddleOCR cold warmup so OCR worker isn't blocked on first load
        deadline = time.monotonic() + 90.0
        while time.monotonic() < deadline:
            h = client.get("/health").json()
            if h.get("ocr_ready"):
                break
            time.sleep(0.5)

        # 1. Setup Admin
        r = client.post(
            "/api/auth/setup",
            json={"username": "admin", "password": "StrongPassword123"},
        )
        assert r.status_code == 201, r.text
        admin_token = r.json()["access_token"]
        admin_hdr = {"Authorization": f"Bearer {admin_token}"}

        # 2. Resident Profile + Vehicle Mapping + Resident Isolation
        res_resp = client.post(
            "/api/residents",
            headers=admin_hdr,
            json={
                "name": "Amitabh Kumar",
                "flat_number": "A-304",
                "mobile_number": "9811223344",
                "email": "amitabh@example.com",
                "app_password": "respass123",
            },
        )
        assert res_resp.status_code == 201, res_resp.text
        res_id = res_resp.json()["id"]

        map_resp = client.post(
            "/api/residents/map-plate",
            headers=admin_hdr,
            json={
                "plate_number": "MH12AB1234",
                "resident_id": res_id,
                "vehicle_type": "SUV",
            },
        )
        assert map_resp.status_code == 200, map_resp.text

        # Second resident for isolation test
        res2_resp = client.post(
            "/api/residents",
            headers=admin_hdr,
            json={
                "name": "Neha Verma",
                "flat_number": "B-102",
                "mobile_number": "9900112233",
                "app_password": "res2pass123",
            },
        )
        assert res2_resp.status_code == 201, res2_resp.text
        client.post(
            "/api/residents/map-plate",
            headers=admin_hdr,
            json={
                "plate_number": "DL3CAB9999",
                "resident_id": res2_resp.json()["id"],
            },
        )

        # 3. Camera with ENTRY type & 20-25km/h profile + preview/test-url
        cam_resp = client.post(
            "/api/cameras",
            headers=admin_hdr,
            json={
                "name": "North Entry Cam",
                "source_url": "file://nonexistent_for_unit.mp4",
                "gate_name": "North Gate",
                "camera_type": "ENTRY",
                "speed_profile": "HIGH_SPEED_25KMH",
                "is_active": False,
                "barrier_driver": "MOCK",
                "cooldown_seconds": 5,
            },
        )
        assert cam_resp.status_code == 201, cam_resp.text
        cam_id = cam_resp.json()["id"]
        assert cam_resp.json()["camera_type"] == "ENTRY"

        # 4. 3-tier classification verification
        assert classify_verification_tier(0.91) == ("GREEN_AUTO", True)
        assert classify_verification_tier(0.65) == ("YELLOW_GUARD", True)
        assert classify_verification_tier(0.42) == ("RED_DENIED", False)

        # 5. Back-to-back Car A vs Car B + 3-angle capture + Guard confirm
        with SessionLocal() as db:
            cam_obj = db.query(Camera).filter(Camera.id == cam_id).first()
            f_a = _make_dummy_frame("MH12AB1234")
            f_b = _make_dummy_frame("DL3CAB9999")
            res_a = scan_processor.process_frame(
                f_a,
                cam_obj,
                apply_rois=False,
                bypass_cooldown=False,
                source_label="ROI_MOTION_TRIGGER",
                extra_frames=[_make_dummy_frame("APPROACH"), _make_dummy_frame("PASS")],
            )
            assert not res_a.get("cooldown_blocked"), res_a
            assert len(res_a.get("snapshot_urls", [])) == 3, res_a
            assert res_a.get("response_time_ms", 0) > 0, res_a

            # Back-to-back Car B immediately after Car A MUST NOT be blocked by gate cooldown
            res_b = scan_processor.process_frame(
                f_b,
                cam_obj,
                apply_rois=False,
                bypass_cooldown=False,
                source_label="ROI_MOTION_TRIGGER",
            )
            assert not res_b.get("cooldown_blocked"), f"Back-to-back car B blocked: {res_b}"

            # Seed an old (>90 days) scan and a yellow pending scan
            old_scan = ScanLog(
                camera_id=cam_id,
                camera_name="North Entry Cam",
                camera_type="ENTRY",
                timestamp=datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=95),
                scan_status="AUTHORIZED_PLATE",
                match_type="PLATE",
                detected_text="MH12AB1234",
                resident_id=res_id,
                member_name="Amitabh Kumar",
                flat_number="A-304",
                confidence=0.92,
                verification_tier="GREEN_AUTO",
                is_verified=True,
                is_member_matched=True,
                guard_action="AUTO_OPEN",
                response_time_ms=850.0,
                barrier_action="OPEN",
            )
            yellow_scan = ScanLog(
                camera_id=cam_id,
                camera_name="North Entry Cam",
                camera_type="ENTRY",
                scan_status="PENDING_GUARD_CONFIRM",
                match_type="PLATE",
                detected_text="MH12AB1234",
                resident_id=res_id,
                member_name="Amitabh Kumar",
                flat_number="A-304",
                confidence=0.68,
                verification_tier="YELLOW_GUARD",
                is_verified=True,
                is_member_matched=True,
                guard_action="PENDING_CONFIRM",
                response_time_ms=1200.0,
                barrier_action="CLOSED",
            )
            db.add_all([old_scan, yellow_scan])
            db.commit()
            db.refresh(yellow_scan)
            yellow_id = yellow_scan.id

        # 6. Dynamic Open-Gate Thresholds (Default >=50% opens, <50% guard confirm) + Guard Confirm
        s_def = client.get("/api/settings", headers=admin_hdr).json()
        assert s_def["auto_open_threshold"] == 0.50, s_def
        assert s_def["guard_confirm_threshold"] == 0.0, s_def

        # Update dynamically to 80% auto-open / 40% guard-confirm min and verify persistence
        s_upd = client.put(
            "/api/settings",
            headers=admin_hdr,
            json={"auto_open_threshold": 0.80, "guard_confirm_threshold": 0.40},
        ).json()
        assert s_upd["auto_open_threshold"] == 0.80
        assert s_upd["guard_confirm_threshold"] == 0.40

        # Reset back to default 50% / 0%
        client.put(
            "/api/settings",
            headers=admin_hdr,
            json={"auto_open_threshold": 0.50, "guard_confirm_threshold": 0.0},
        )

        # Guard Confirm Yellow/Pending Scan
        conf_resp = client.post(f"/api/scans/{yellow_id}/confirm", headers=admin_hdr)
        assert conf_resp.status_code == 200, conf_resp.text
        assert conf_resp.json()["guard_action"] == "GUARD_CONFIRMED"
        assert conf_resp.json()["barrier_action"] == "OPEN"

        # 7. 90-Day FIFO Retention Purge removes 95-day old scan
        purge = retention_manager.purge_expired(days=90)
        assert purge["deleted_scans"] >= 1, purge

        # 8. Unique Plate 90-day Identity History
        hist = client.get("/api/scans/plate/MH12AB1234/history", headers=admin_hdr)
        assert hist.status_code == 200, hist.text
        assert hist.json()["plate_number"] == "MH12AB1234"
        assert hist.json()["resident"]["flat_number"] == "A-304"

        # 9. Resident App Login & Strict Isolation
        res_login = client.post(
            "/api/auth/login",
            json={"username": "9811223344", "password": "respass123"},
        )
        assert res_login.status_code == 200, res_login.text
        res_hdr = {"Authorization": f"Bearer {res_login.json()['access_token']}"}
        me = client.get("/api/resident/me", headers=res_hdr)
        assert me.status_code == 200 and me.json()["flat_number"] == "A-304"
        rlogs = client.get("/api/resident/logs", headers=res_hdr)
        assert rlogs.status_code == 200
        assert all(row["plate_number"] == "MH12AB1234" for row in rlogs.json())

        # 10. Analysis Query + Excel & PDF Export
        an = client.get(
            "/api/analysis/logs",
            headers=admin_hdr,
            params={"sort": "member_asc", "status": "verified"},
        )
        assert an.status_code == 200 and "summary" in an.json()
        xlsx_exp = client.get("/api/analysis/export/excel", headers=admin_hdr)
        assert xlsx_exp.status_code == 200 and len(xlsx_exp.content) > 500
        pdf_exp = client.get("/api/analysis/export/pdf", headers=admin_hdr)
        assert pdf_exp.status_code == 200 and pdf_exp.content.startswith(b"%PDF")

        # 11. Bulk Excel Template + Upload (Valid + Duplicate + Invalid Syntax + Missing Fields)
        tmpl = client.get("/api/vehicles/bulk/template", headers=admin_hdr)
        assert tmpl.status_code == 200 and len(tmpl.content) > 500

        wb = Workbook()
        ws = wb.active
        ws.append(["Plate Number", "Member Name", "Flat Number", "Mobile Number", "Email", "Vehicle Type"])
        ws.append(["KA01MN4321", "Suresh Raina", "C-501", "9876501234", "suresh@example.com", "Car"])
        ws.append(["22BH1234AA", "", "D-404", "", "", "Car"])  # Optional Name/Mobile -> valid!
        ws.append(["MH12AB1234", "Duplicate Plate", "A-101", "9876543210", "", "Car"])
        ws.append(["BAD@@12", "Wrong Syntax", "C-502", "9876509999", "", "Car"])
        ws.append(["GJ05XY1111", "Missing Flat Member", "", "", "", "Bike"])
        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)

        up = client.post(
            "/api/vehicles/bulk/upload",
            headers=admin_hdr,
            files={"file": ("bulk.xlsx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )
        assert up.status_code == 200, up.text
        bdata = up.json()
        assert bdata["imported_count"] == 2, bdata
        assert bdata["duplicate_count"] == 1, bdata
        assert bdata["pending_duplicate_count"] == 1, bdata
        assert bdata["invalid_syntax_count"] == 1, bdata
        assert bdata["missing_fields_count"] == 1, bdata
        assert bdata["unresolved_count"] == 3, bdata

        # Resolve duplicates via explicit choice (skip)
        dup_skip = client.post(
            f"/api/vehicles/bulk/batches/{bdata['id']}/resolve-duplicates",
            headers=admin_hdr,
            json={"action": "skip"},
        )
        assert dup_skip.status_code == 200 and dup_skip.json()["pending_duplicate_count"] == 0, dup_skip.text

        # Unsupported file upload returns friendly 400 (never 500)
        bad_file = client.post(
            "/api/vehicles/bulk/upload",
            headers=admin_hdr,
            files={"file": ("bad.pdf", b"%PDF-1.4", "application/pdf")},
        )
        assert bad_file.status_code == 400 and "Excel (.xlsx) or CSV" in bad_file.json()["detail"], bad_file.text

        # Fix the invalid syntax row inline -> promotes to member!
        bad_item = next(i for i in bdata["items"] if i["validation_status"] == "INVALID_SYNTAX")
        fix = client.put(
            f"/api/vehicles/bulk/items/{bad_item['id']}",
            headers=admin_hdr,
            json={"raw_plate": "KA02AB7777"},
        )
        assert fix.status_code == 200 and fix.json()["resolved"] is True, fix.text

        inv_exp = client.get(f"/api/vehicles/bulk/batches/{bdata['id']}/export-invalid", headers=admin_hdr)
        assert inv_exp.status_code == 200 and len(inv_exp.content) > 500

        # 12. Hardware Auto-Discovery
        disc = client.get("/api/system/auto-discover?include_lan=false", headers=admin_hdr)
        assert disc.status_code == 200 and "recommended_barrier_driver" in disc.json()

        # 13. Hardware-Locked Ed25519 AMC License Activation & Foreign Machine Rejection
        lic_status = client.get("/api/system/license", headers=admin_hdr).json()
        machine_id = lic_status["machine_id"]
        valid_key = generate_license(machine_id=machine_id, client_name="Skyline Society", days=365)
        act = client.post(
            "/api/system/license/activate",
            headers=admin_hdr,
            json={"license_key": valid_key},
        )
        assert act.status_code == 200 and act.json()["status"] == "ACTIVE", act.text

        wrong_key = generate_license(machine_id="EG-0000000000000000", client_name="Other PC", days=365)
        bad_act = client.post(
            "/api/system/license/activate",
            headers=admin_hdr,
            json={"license_key": wrong_key},
        )
        assert bad_act.status_code == 400, "Foreign machine key should be rejected"

        # 14. Reverse Logging (IR Remote / Manual Open with unreadable plate -> still stores 3-angle Unverified log)
        with SessionLocal() as db:
            cam_obj = db.query(Camera).filter(Camera.id == cam_id).first()
            blank_car = _make_dummy_frame("NO_PLATE_CAR")
            rev_res = scan_processor.record_reverse_log(
                blank_car,
                cam_obj,
                trigger_source="IR_REMOTE",
                operator="IR_REMOTE",
                extra_frames=[_make_dummy_frame("REV_ANG1"), _make_dummy_frame("REV_ANG3")],
            )
            assert rev_res["scan_status"] == "REVERSE_UNVERIFIED", rev_res
            assert rev_res["is_verified"] is False, rev_res
            assert len(rev_res["snapshot_urls"]) == 3, rev_res
            assert rev_res["guard_action"] == "REVERSE_IR_REMOTE", rev_res

        rev_api = client.post(
            f"/api/barrier/{cam_id}/reverse-trigger",
            headers=admin_hdr,
            json={"trigger_source": "IR_REMOTE"},
        )
        assert rev_api.status_code == 200, rev_api.text

        rev_an = client.get("/api/analysis/logs", headers=admin_hdr, params={"trigger_tag": "ir_remote"})
        assert rev_an.status_code == 200 and rev_an.json()["summary"]["ir_remote_count"] >= 1, rev_an.text
        assert rev_an.json()["items"][0]["log_tag"] == "IR REMOTE", rev_an.json()["items"][0]

        rev_xlsx = client.get("/api/analysis/export/excel", headers=admin_hdr, params={"trigger_tag": "ir_remote"})
        assert rev_xlsx.status_code == 200 and len(rev_xlsx.content) > 500
        rev_pdf = client.get("/api/analysis/export/pdf", headers=admin_hdr, params={"trigger_tag": "all_reverse"})
        assert rev_pdf.status_code == 200 and rev_pdf.content.startswith(b"%PDF")

        # 15. Vehicle-Only ROI Motion Filtering & Skipping Empty Human Triggers
        md = ROIMotionDetector()
        base_frame = np.full((360, 640, 3), 220, dtype=np.uint8)
        roi_box = {"x": 0.0, "y": 0.0, "w": 1.0, "h": 1.0}
        assert md.has_motion(99, base_frame, roi_box, roi_box)[0] is False
        # Tall narrow pedestrian silhouette should be rejected by vehicle-only filter
        human_frame = base_frame.copy()
        cv2.rectangle(human_frame, (300, 30), (336, 330), (20, 20, 20), -1)
        assert md.has_motion(99, human_frame, roi_box, roi_box)[0] is False, "Human silhouette should be skipped"
        # Reset & feed wide horizontal vehicle bumper + plate box -> accepted
        md.reset(99)
        md.has_motion(99, base_frame, roi_box, roi_box)
        car_frame = base_frame.copy()
        cv2.rectangle(car_frame, (140, 120), (500, 220), (30, 30, 30), -1)
        assert md.has_motion(99, car_frame, roi_box, roi_box)[0] is True, "Wide vehicle motion should trigger"

        # Empty ROI_MOTION_TRIGGER must not save garbage ScanLog or snapshots when vehicle_only_mode=True
        with SessionLocal() as db:
            cam_obj = db.query(Camera).filter(Camera.id == cam_id).first()
            empty_bgr = np.full((360, 640, 3), 230, dtype=np.uint8)
            skipped = scan_processor.process_frame(
                empty_bgr,
                cam_obj,
                apply_rois=False,
                bypass_cooldown=True,
                source_label="ROI_MOTION_TRIGGER",
            )
            assert skipped.get("skipped_non_vehicle") is True, skipped
            assert skipped.get("scan_log_id") is None, skipped

        # 16. Default 30-Day Retention + Single, Multi-Select & Filtered Delete (reclaims files)
        ret_stat = client.get("/api/system/retention", headers=admin_hdr)
        assert ret_stat.status_code == 200 and ret_stat.json()["retention_days"] == 30, ret_stat.text
        assert s_def["retention_days"] == 30 and s_def["vehicle_only_mode"] is True, s_def

        # Delete single scan row and verify its snapshot files are removed from disk
        with SessionLocal() as db:
            cam_obj = db.query(Camera).filter(Camera.id == cam_id).first()
            rev1 = scan_processor.record_reverse_log(
                _make_dummy_frame("DEL_ONE"), cam_obj, trigger_source="MANUAL_OPEN"
            )
            rev2 = scan_processor.record_reverse_log(
                _make_dummy_frame("DEL_TWO"), cam_obj, trigger_source="MANUAL_OPEN"
            )
            rev3 = scan_processor.record_reverse_log(
                _make_dummy_frame("DEL_THREE"), cam_obj, trigger_source="MANUAL_OPEN"
            )
            row1 = db.query(ScanLog).filter(ScanLog.id == rev1["scan_log_id"]).first()
            snap1_path = SNAPSHOTS_DIR / row1.snapshot_path
            assert snap1_path.is_file()

        del_one = client.delete(f"/api/scans/{rev1['scan_log_id']}", headers=admin_hdr)
        assert del_one.status_code == 200 and del_one.json()["deleted_scans"] == 1, del_one.text
        assert not snap1_path.exists(), "Snapshot file must be deleted from disk"

        del_bulk = client.post(
            "/api/scans/bulk-delete",
            headers=admin_hdr,
            json={"scan_ids": [rev2["scan_log_id"], rev3["scan_log_id"]]},
        )
        assert del_bulk.status_code == 200 and del_bulk.json()["deleted_scans"] == 2, del_bulk.text

        del_filt = client.post(
            "/api/analysis/delete-filtered",
            headers=admin_hdr,
            params={"trigger_tag": "ir_remote"},
        )
        assert del_filt.status_code == 200 and del_filt.json()["deleted_scans"] >= 1, del_filt.text

        # 17. Check Content-Disposition exposed on template & excel export
        assert "content-disposition" in {k.lower() for k in tmpl.headers.keys()}, tmpl.headers
        assert "content-disposition" in {k.lower() for k in rev_xlsx.headers.keys()}, rev_xlsx.headers

        # 18. 3-Image Evidence Mode: (1) Main Raw, (2) Marked Plate + Status, (3) Pure Tight Plate Crop
        with SessionLocal() as db:
            cam_obj = db.query(Camera).filter(Camera.id == cam_id).first()
            ev_res = scan_processor.process_frame(
                _make_dummy_frame("MH12AB1234"),
                cam_obj,
                apply_rois=False,
                bypass_cooldown=True,
                source_label="TEST_3_IMAGE_EVIDENCE",
            )
            ev_id = ev_res["scan_log_id"]
            assert ev_id is not None and len(ev_res["snapshot_urls"]) == 3, ev_res
        s1 = client.get(f"/api/scans/{ev_id}/snapshot/1", headers=admin_hdr)
        s2 = client.get(f"/api/scans/{ev_id}/snapshot/2", headers=admin_hdr)
        s3 = client.get(f"/api/scans/{ev_id}/snapshot/3", headers=admin_hdr)
        assert s1.status_code == 200 and s2.status_code == 200 and s3.status_code == 200
        assert s1.content != s2.content, "Marked frame (#2) must include bbox/status annotations distinct from raw frame (#1)"
        assert s3.content != s1.content and len(s3.content) > 400, "Pure plate crop (#3) must be served cleanly"

        # 19. Optional Boom Barrier (barrier_driver="NONE" Monitor Only)
        mon_cam = client.post(
            "/api/cameras",
            headers=admin_hdr,
            json={
                "name": "Monitor Lane 2",
                "source_url": "file://dummy_monitor.mp4",
                "gate_name": "Lane 2 Open",
                "camera_type": "ENTRY",
                "barrier_driver": "NONE",
            },
        )
        assert mon_cam.status_code == 201, mon_cam.text
        mon_cam_id = mon_cam.json()["id"]
        assert mon_cam.json()["barrier_driver"] == "NONE"

        with SessionLocal() as db:
            mon_obj = db.query(Camera).filter(Camera.id == mon_cam_id).first()
            mon_res = scan_processor.process_frame(
                _make_dummy_frame("MH12AB1234"),
                mon_obj,
                apply_rois=False,
                bypass_cooldown=True,
                source_label="TEST_NO_BARRIER",
            )
            assert mon_res["scan_status"] == "AUTHORIZED_PLATE", mon_res
            assert mon_res["barrier_action"] == "NO_BARRIER", mon_res
            assert mon_res["guard_action"] == "MONITOR_ONLY", mon_res

        # 20. Auto-Detect Vehicle Types (2W/3W/4W) + Vehicle Filter APIs
        from app.services.vehicle_classifier import classify_vehicle_type

        bike_scene = np.full((360, 640, 3), 235, dtype=np.uint8)
        cv2.rectangle(bike_scene, (285, 110), (355, 290), (40, 40, 40), -1)  # narrow 2-wheeler body
        bike_type = classify_vehicle_type(bike_scene, [295, 210, 345, 248])
        assert bike_type == "2-Wheeler", f"Expected 2-Wheeler, got {bike_type}"

        car_scene = np.full((360, 640, 3), 235, dtype=np.uint8)
        cv2.rectangle(car_scene, (120, 120), (520, 290), (40, 40, 40), -1)  # wide 4-wheeler body
        car_type = classify_vehicle_type(car_scene, [260, 220, 380, 252])
        assert car_type == "4-Wheeler", f"Expected 4-Wheeler, got {car_type}"

        # Add a registered 2-Wheeler and verify filter works in both /api/scans and /api/analysis/logs
        bike_map = client.post(
            "/api/residents/map-plate",
            headers=admin_hdr,
            json={"plate_number": "GJ01BK2020", "resident_id": res_id, "vehicle_type": "2-Wheeler"},
        )
        assert bike_map.status_code == 200
        with SessionLocal() as db:
            mon_obj = db.query(Camera).filter(Camera.id == mon_cam_id).first()
            b_res = scan_processor.process_frame(
                _make_dummy_frame("GJ01BK2020"),
                mon_obj,
                apply_rois=False,
                bypass_cooldown=True,
                source_label="TEST_2W",
            )
            assert b_res["vehicle_type"] == "2-Wheeler", b_res

        filt_2w = client.get("/api/scans", headers=admin_hdr, params={"vehicle_type": "2-Wheeler"})
        assert filt_2w.status_code == 200 and any(x["detected_text"] == "GJ01BK2020" for x in filt_2w.json())
        an_2w = client.get("/api/analysis/logs", headers=admin_hdr, params={"vehicle_type": "2-Wheeler"})
        assert an_2w.status_code == 200 and an_2w.json()["summary"]["total"] >= 1

        # 21. Pendrive Uninstall Protection Check
        sys.path.insert(0, str(ROOT_DIR / "desktop"))
        import launcher as desktop_launcher  # noqa: E402

        assert desktop_launcher._is_safe_system_install_dir(Path(r"E:\Pendrive\EdgeGateANPR")) is False
        assert desktop_launcher._is_safe_system_install_dir(Path(r"C:\Temp\Setup")) is False

        # 22. Quick CSV / Text Paste Upload + Partial Import + Duplicate Replace
        txt_up = client.post(
            "/api/vehicles/bulk/text-upload",
            headers=admin_hdr,
            json={
                "text": "gj013ab1234 a-101,\ngj02cd2345 b-101,\nMH12AB1234 Z-999,\nbad@@line",
                "column_order": "auto",
                "duplicate_action": "ask",
            },
        )
        assert txt_up.status_code == 200, txt_up.text
        tdata = txt_up.json()
        assert tdata["imported_count"] == 2, tdata
        assert tdata["pending_duplicate_count"] == 1, tdata
        assert tdata["unresolved_count"] >= 2, tdata

        dup_rep = client.post(
            f"/api/vehicles/bulk/batches/{tdata['id']}/resolve-duplicates",
            headers=admin_hdr,
            json={"action": "replace"},
        )
        assert dup_rep.status_code == 200 and dup_rep.json()["pending_duplicate_count"] == 0, dup_rep.text

        # 23. Optional Vehicle & Resident Fields (No DB app_username collision)
        v_opt = client.post(
            "/api/vehicles",
            headers=admin_hdr,
            json={"plate_number": "GJ013OPT99", "flat_number": "E-505"},
        )
        assert v_opt.status_code == 201, v_opt.text
        r_opt1 = client.post(
            "/api/residents",
            headers=admin_hdr,
            json={"name": "Optional Member 1", "plate_number": "GJ01OPT01"},
        )
        assert r_opt1.status_code == 201, r_opt1.text
        r_opt2 = client.post(
            "/api/residents",
            headers=admin_hdr,
            json={"name": "Shared Mobile Member", "plate_number": "GJ01OPT02", "mobile_number": "9811223344"},
        )
        assert r_opt2.status_code == 201, r_opt2.text

        # 24. Unified System Logs + Dynamic Low-Accuracy Action & Barrier Hold Seconds
        logs_res = client.get("/api/logs/system", headers=admin_hdr, params={"limit": 50})
        assert logs_res.status_code == 200 and logs_res.json()["total"] >= 1, logs_res.text

        # 25. Human-Silhouette Motion Skip + Lightweight Mobile OCR + Status/Error Reason Exposure
        human_scene = np.full((360, 640, 3), 230, dtype=np.uint8)
        cv2.rectangle(human_scene, (300, 40), (345, 340), (50, 50, 60), -1)  # vertical pedestrian silhouette
        with SessionLocal() as db:
            cam_obj = db.query(Camera).filter(Camera.id == cam_id).first()
            t_hum = time.perf_counter()
            hum_res = scan_processor.process_frame(
                human_scene,
                cam_obj,
                apply_rois=True,
                bypass_cooldown=True,
                source_label="ROI_MOTION_TRIGGER",
            )
            hum_ms = (time.perf_counter() - t_hum) * 1000.0
            assert hum_res.get("skipped_non_vehicle") is True, hum_res
            assert hum_ms < 1500.0, f"Human frame took too long: {hum_ms}ms"

        scans_list = client.get("/api/scans", headers=admin_hdr, params={"limit": 10}).json()
        assert scans_list and "status_reason" in scans_list[0], scans_list[0]

        s_low = client.put(
            "/api/settings",
            headers=admin_hdr,
            json={
                "auto_open_threshold": 0.10,
                "barrier_hold_seconds": 12.0,
                "low_accuracy_action": "AUTO_OPEN",
            },
        )
        assert s_low.status_code == 200 and s_low.json()["barrier_hold_seconds"] == 12.0
        assert s_low.json()["low_accuracy_action"] == "AUTO_OPEN"
        client.put(
            "/api/settings",
            headers=admin_hdr,
            json={
                "auto_open_threshold": 0.50,
                "barrier_hold_seconds": 6.0,
                "low_accuracy_action": "WAIT_GUARD_REMOTE",
            },
        )

        # 26. 1-Click UI Boom Barrier Test Endpoint (MOCK, NONE, and HTTP @ password handling)
        bt_mock = client.post(
            "/api/barrier/test",
            headers=admin_hdr,
            json={"action": "open", "barrier_driver": "MOCK", "barrier_config": {}},
        )
        assert bt_mock.status_code == 200 and bt_mock.json()["accepted"] is True, bt_mock.text

        bt_none = client.post(
            "/api/barrier/test",
            headers=admin_hdr,
            json={"action": "open", "barrier_driver": "NONE", "barrier_config": {}},
        )
        assert bt_none.status_code == 200 and bt_none.json()["status"] == "NO_BARRIER", bt_none.text

        bt_http_bad = client.post(
            "/api/barrier/test",
            headers=admin_hdr,
            json={
                "action": "open",
                "barrier_driver": "HTTP_RELAY",
                "barrier_config": {"http_open_urls": ["http://admin:Pass@123@127.0.0.1:59999/open"]},
            },
        )
        assert bt_http_bad.status_code == 200 and bt_http_bad.json()["accepted"] is False, bt_http_bad.text
        assert bt_http_bad.json()["driver_results"][0]["target"].endswith(":59999/open"), bt_http_bad.text

        print("ALL 26 V2/V3 INTEGRATION CHECKS PASSED!")


if __name__ == "__main__":
    try:
        run_all()
    finally:
        shutil.rmtree(TMP_DIR, ignore_errors=True)
