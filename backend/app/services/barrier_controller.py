"""Boom barrier controller supporting MOCK, 2+ USB_RELAY, 2+ HTTP_RELAY, and simultaneous USB_AND_HTTP drivers."""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Literal, Optional
from urllib.parse import unquote, urlsplit, urlunsplit

import httpx

from app.database import SessionLocal
from app.models import SystemSetting
from app.services.trace_logger import trace_logger
from app.services.ws_hub import iso_utc_now, ws_hub


logger = logging.getLogger(__name__)

BarrierState = Literal["CLOSED", "OPENING", "OPEN", "CLOSING", "ERROR", "NO_BARRIER"]
DEFAULT_NON_CLASH_COM_PORT = "COM17"
_SPLIT_RE = re.compile(r"[\n,;]+")


def _resolve_driver_name(driver: Optional[str]) -> str:
    raw = (driver or "MOCK").strip().upper().replace("-", "_").replace("+", "_")
    if raw in ("NONE", "NO_BARRIER", "MONITOR", "MONITOR_ONLY"):
        return "NONE"
    if raw in ("DUAL", "BOTH", "USB_HTTP", "USB_AND_HTTP"):
        return "USB_AND_HTTP"
    if raw in ("USB", "USB_RELAY"):
        return "USB_RELAY"
    if raw in ("HTTP", "HTTP_RELAY"):
        return "HTTP_RELAY"
    return raw


def _parse_multi_targets(raw: Any) -> list[str]:
    """Parse a string (comma/newline/semicolon separated) or list into clean unique targets."""
    items: list[str] = []
    if isinstance(raw, list):
        for entry in raw:
            items.extend(_SPLIT_RE.split(str(entry or "")))
    elif isinstance(raw, str):
        items.extend(_SPLIT_RE.split(raw))

    seen: set[str] = set()
    cleaned: list[str] = []
    for item in items:
        s = item.strip()
        if s and s not in seen:
            seen.add(s)
            cleaned.append(s)
    return cleaned


def _merge_global_relay_defaults(config: Optional[dict[str, Any]]) -> dict[str, Any]:
    """Merge global USB COM ports / HTTP relay URLs when per-camera config omits them."""
    merged = dict(config or {})
    has_usb = bool(_parse_multi_targets(merged.get("usb_ports") or merged.get("serial_port")))
    has_http = bool(
        _parse_multi_targets(
            merged.get("http_open_urls")
            or merged.get("http_open_url")
            or merged.get("http_relay_url")
        )
    )
    if has_usb and has_http:
        return merged

    try:
        with SessionLocal() as db:
            rows = (
                db.query(SystemSetting)
                .filter(SystemSetting.key.in_(["usb_relay_port", "http_relay_url"]))
                .all()
            )
            for row in rows:
                try:
                    val = json.loads(row.value)
                except Exception:
                    val = row.value
                if row.key == "usb_relay_port" and val and not has_usb:
                    ports = _parse_multi_targets(val)
                    if ports:
                        merged["usb_ports"] = ports
                        merged.setdefault("serial_port", ports[0])
                elif row.key == "http_relay_url" and val and not has_http:
                    urls = _parse_multi_targets(val)
                    if urls:
                        merged["http_open_urls"] = urls
                        merged.setdefault("http_open_url", urls[0])
                        if not merged.get("http_close_urls") and not merged.get("http_close_url"):
                            merged["http_close_urls"] = urls
                            merged.setdefault("http_close_url", urls[0])
    except Exception:
        pass
    return merged


class BarrierController:
    """Manages per-camera boom barrier drivers, per-COM locks, multi-relay dispatch, and auto-close."""

    def __init__(self, hold_open_seconds: float = 5.0) -> None:
        self._states: dict[int, dict[str, Any]] = {}
        self._timers: dict[int, threading.Timer] = {}
        self._lock = threading.Lock()
        self._com_locks: dict[str, threading.Lock] = {}
        self.hold_open_seconds = hold_open_seconds

    def _get_com_lock(self, port: str) -> threading.Lock:
        key = port.strip().upper()
        with self._lock:
            lock = self._com_locks.get(key)
            if lock is None:
                lock = threading.Lock()
                self._com_locks[key] = lock
            return lock

    def get_state(self, camera_id: int) -> dict[str, Any]:
        with self._lock:
            state = self._states.get(camera_id)
            if state is None:
                return {
                    "camera_id": camera_id,
                    "status": "CLOSED",
                    "driver": "MOCK",
                    "last_reason": "INITIAL",
                    "driver_results": [],
                    "updated_at": iso_utc_now(),
                }
            return dict(state)

    def get_all_states(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(v) for v in self._states.values()]

    def _set_state(
        self,
        camera_id: int,
        status: BarrierState,
        driver: str,
        reason: str,
        camera_name: str = "",
        error: Optional[str] = None,
        driver_results: Optional[list[dict[str, Any]]] = None,
    ) -> dict[str, Any]:
        payload = {
            "camera_id": camera_id,
            "camera_name": camera_name,
            "status": status,
            "driver": driver,
            "last_reason": reason,
            "error": error,
            "driver_results": driver_results or [],
            "updated_at": iso_utc_now(),
        }
        with self._lock:
            self._states[camera_id] = payload
        ws_hub.broadcast_threadsafe("barrier_status", payload)
        return payload

    def _cancel_timer(self, camera_id: int) -> None:
        with self._lock:
            existing = self._timers.pop(camera_id, None)
        if existing is not None:
            existing.cancel()

    def _schedule_auto_close(
        self,
        camera_id: int,
        driver: str,
        camera_name: str,
        config: dict[str, Any],
        delay: float,
        trace_id: Optional[str] = None,
    ) -> None:
        self._cancel_timer(camera_id)

        def _auto_close() -> None:
            self.close_barrier(
                camera_id=camera_id,
                driver=driver,
                config=config,
                camera_name=camera_name,
                reason="AUTO_CLOSE_TIMER",
                trace_id=trace_id,
            )

        timer = threading.Timer(delay, _auto_close)
        timer.daemon = True
        with self._lock:
            self._timers[camera_id] = timer
        timer.start()

    @staticmethod
    def _extract_usb_ports(cfg: dict[str, Any]) -> list[str]:
        ports = _parse_multi_targets(cfg.get("usb_ports")) + _parse_multi_targets(
            cfg.get("serial_port")
        )
        # Return only explicit ports configured/detected (never silently open a guessed port)
        return list(dict.fromkeys(ports))

    @staticmethod
    def _extract_http_urls(cfg: dict[str, Any], action: str) -> list[str]:
        if action == "open":
            raw_list = (
                _parse_multi_targets(cfg.get("http_open_urls"))
                + _parse_multi_targets(cfg.get("http_open_url"))
                + _parse_multi_targets(cfg.get("http_relay_url"))
            )
            return list(dict.fromkeys(raw_list))

        explicit_close = (
            _parse_multi_targets(cfg.get("http_close_urls"))
            + _parse_multi_targets(cfg.get("http_close_url"))
            + _parse_multi_targets(cfg.get("http_relay_url"))
        )
        if explicit_close:
            return list(dict.fromkeys(explicit_close))

        open_fallback = (
            _parse_multi_targets(cfg.get("http_open_urls"))
            + _parse_multi_targets(cfg.get("http_open_url"))
        )
        derived_close = [
            re.sub(r"(AlarmOut\[\d+\]\.Mode=)1\b", r"\g<1>2", u)
            for u in open_fallback
        ]
        return list(dict.fromkeys(derived_close))

    def _dispatch_command(
        self,
        *,
        camera_id: int,
        driver_upper: str,
        cfg: dict[str, Any],
        open_cmd: bool,
        reason: str,
        trace_id: Optional[str] = None,
    ) -> tuple[bool, list[dict[str, Any]], Optional[str]]:
        action_label = "OPEN" if open_cmd else "CLOSE"

        if driver_upper == "MOCK":
            t0 = time.perf_counter()
            logger.info("[MOCK BARRIER] Camera %s %s (%s)", camera_id, action_label, reason)
            dt_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            res = {
                "driver": "MOCK",
                "target": "simulation",
                "command": action_label,
                "accepted": True,
                "detail": f"Simulated {action_label} ({reason})",
                "duration_ms": dt_ms,
            }
            trace_logger.log(
                "BARRIER",
                f"Cam#{camera_id} driver=MOCK target=simulation cmd={action_label} "
                f"status=ACCEPTED reason={reason} duration={dt_ms}ms",
                trace_id=trace_id,
            )
            return True, [res], None

        usb_ports: list[str] = []
        http_urls: list[str] = []
        if driver_upper in ("USB_RELAY", "USB_AND_HTTP"):
            usb_ports = self._extract_usb_ports(cfg)
            if not usb_ports and driver_upper == "USB_RELAY":
                usb_ports = [""]  # Triggers clear missing-COM-port message
        if driver_upper in ("HTTP_RELAY", "USB_AND_HTTP"):
            http_urls = self._extract_http_urls(cfg, action_label.lower())
            if not http_urls:
                http_urls = [""]  # Triggers clear missing-URL error result

        if driver_upper not in ("USB_RELAY", "HTTP_RELAY", "USB_AND_HTTP"):
            raise ValueError(f"Unsupported barrier driver: {driver_upper}")

        total_targets = len(usb_ports) + len(http_urls)
        results: list[dict[str, Any]] = []

        # Dispatch all 2+ USB ports and 2+ HTTP URLs concurrently (per-COM-port locks prevent serial clashes)
        with ThreadPoolExecutor(
            max_workers=max(1, min(total_targets, 8)), thread_name_prefix="relay-dispatch"
        ) as pool:
            futures = []
            for idx, port in enumerate(usb_ports, start=1):
                futures.append(
                    pool.submit(
                        self._run_usb_attempt, camera_id, cfg, port, idx, open_cmd, trace_id
                    )
                )
            for idx, url in enumerate(http_urls, start=1):
                futures.append(
                    pool.submit(
                        self._run_http_attempt,
                        camera_id,
                        cfg,
                        url,
                        idx,
                        action_label.lower(),
                        trace_id,
                    )
                )
            for fut in futures:
                results.append(fut.result())

        policy = str(cfg.get("relay_policy") or cfg.get("dual_policy") or "ANY").strip().upper()
        if policy == "ALL":
            ok = bool(results) and all(r["accepted"] for r in results)
        else:
            ok = any(r["accepted"] for r in results)

        errors = [
            f"{r['driver']}({r['target']}): {r['detail']}"
            for r in results
            if not r["accepted"]
        ]
        err_msg = "; ".join(errors) if errors else None
        return ok, results, err_msg

    def _run_usb_attempt(
        self,
        camera_id: int,
        cfg: dict[str, Any],
        port: str,
        slot_num: int,
        open_cmd: bool,
        trace_id: Optional[str],
    ) -> dict[str, Any]:
        action_label = "OPEN" if open_cmd else "CLOSE"
        t0 = time.perf_counter()
        try:
            detail = self._pulse_usb_relay(cfg, port=port, open_cmd=open_cmd)
            dt_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            trace_logger.log(
                "BARRIER",
                f"Cam#{camera_id} driver=USB_RELAY#{slot_num} target={port} cmd={action_label} "
                f"status=ACCEPTED detail={detail} duration={dt_ms}ms",
                trace_id=trace_id,
            )
            return {
                "driver": "USB_RELAY",
                "slot": slot_num,
                "target": port,
                "command": action_label,
                "accepted": True,
                "detail": detail,
                "duration_ms": dt_ms,
            }
        except Exception as exc:
            dt_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            trace_logger.log(
                "BARRIER",
                f"Cam#{camera_id} driver=USB_RELAY#{slot_num} target={port} cmd={action_label} "
                f"status=FAILED error={exc} duration={dt_ms}ms",
                level="ERROR",
                trace_id=trace_id,
            )
            return {
                "driver": "USB_RELAY",
                "slot": slot_num,
                "target": port,
                "command": action_label,
                "accepted": False,
                "detail": str(exc),
                "duration_ms": dt_ms,
            }

    def _run_http_attempt(
        self,
        camera_id: int,
        cfg: dict[str, Any],
        url: str,
        slot_num: int,
        action: str,
        trace_id: Optional[str],
    ) -> dict[str, Any]:
        action_label = action.upper()
        target = str(url or "<missing-url>")
        t0 = time.perf_counter()
        try:
            detail = self._trigger_http_relay(cfg, url=url, action=action)
            dt_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            trace_logger.log(
                "BARRIER",
                f"Cam#{camera_id} driver=HTTP_RELAY#{slot_num} target={target} cmd={action_label} "
                f"status=ACCEPTED detail={detail} duration={dt_ms}ms",
                trace_id=trace_id,
            )
            return {
                "driver": "HTTP_RELAY",
                "slot": slot_num,
                "target": target,
                "command": action_label,
                "accepted": True,
                "detail": detail,
                "duration_ms": dt_ms,
            }
        except Exception as exc:
            dt_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            trace_logger.log(
                "BARRIER",
                f"Cam#{camera_id} driver=HTTP_RELAY#{slot_num} target={target} cmd={action_label} "
                f"status=FAILED error={exc} duration={dt_ms}ms",
                level="ERROR",
                trace_id=trace_id,
            )
            return {
                "driver": "HTTP_RELAY",
                "slot": slot_num,
                "target": target,
                "command": action_label,
                "accepted": False,
                "detail": str(exc),
                "duration_ms": dt_ms,
            }

    def test_command(
        self,
        *,
        driver: str = "MOCK",
        config: Optional[dict[str, Any]] = None,
        open_cmd: bool = True,
        camera_id: int = 0,
        trace_id: Optional[str] = None,
    ) -> dict[str, Any]:
        """Execute a live single-shot barrier test command without altering state timers."""
        cfg = _merge_global_relay_defaults(config)
        driver_upper = _resolve_driver_name(driver)
        action_label = "OPEN" if open_cmd else "CLOSE"

        if driver_upper == "NONE":
            return {
                "accepted": False,
                "status": "NO_BARRIER",
                "action": action_label,
                "driver": driver_upper,
                "error": "Barrier Driver is set to NONE (Monitor Only). Select HTTP_RELAY, USB_RELAY, USB_AND_HTTP, or MOCK to test.",
                "driver_results": [],
            }

        try:
            ok, driver_results, err_msg = self._dispatch_command(
                camera_id=camera_id,
                driver_upper=driver_upper,
                cfg=cfg,
                open_cmd=open_cmd,
                reason=f"UI_TEST_{action_label}",
                trace_id=trace_id,
            )
            return {
                "accepted": bool(ok),
                "status": "OK" if ok else "ERROR",
                "action": action_label,
                "driver": driver_upper,
                "error": err_msg,
                "driver_results": driver_results,
            }
        except Exception as exc:
            return {
                "accepted": False,
                "status": "ERROR",
                "action": action_label,
                "driver": driver_upper,
                "error": str(exc),
                "driver_results": [],
            }

    def open_barrier(
        self,
        camera_id: int,
        driver: str = "MOCK",
        config: Optional[dict[str, Any]] = None,
        camera_name: str = "",
        reason: str = "AUTHORIZED",
        auto_close: bool = True,
        hold_seconds: Optional[float] = None,
        trace_id: Optional[str] = None,
    ) -> dict[str, Any]:
        """Trigger barrier OPEN using MOCK, 1+ USB_RELAY, 1+ HTTP_RELAY, or USB_AND_HTTP."""
        cfg = _merge_global_relay_defaults(config)
        driver_upper = _resolve_driver_name(driver)
        if driver_upper == "NONE":
            self._cancel_timer(camera_id)
            return self._set_state(
                camera_id,
                "NO_BARRIER",
                "NONE",
                reason,
                camera_name,
                driver_results=[
                    {
                        "driver": "NONE",
                        "target": "monitor_only",
                        "command": "SKIPPED",
                        "accepted": True,
                        "detail": "Monitoring only (no boom barrier configured)",
                        "duration_ms": 0.0,
                    }
                ],
            )
        self._set_state(camera_id, "OPENING", driver_upper, reason, camera_name)

        try:
            ok, driver_results, err_msg = self._dispatch_command(
                camera_id=camera_id,
                driver_upper=driver_upper,
                cfg=cfg,
                open_cmd=True,
                reason=reason,
                trace_id=trace_id,
            )
        except Exception as exc:
            logger.error("Barrier OPEN failed for camera %s (%s): %s", camera_id, driver_upper, exc)
            trace_logger.log(
                "BARRIER",
                f"Cam#{camera_id} driver={driver_upper} cmd=OPEN status=ERROR error={exc}",
                level="ERROR",
                trace_id=trace_id,
            )
            return self._set_state(
                camera_id,
                "ERROR",
                driver_upper,
                reason,
                camera_name,
                error=str(exc),
            )

        if not ok:
            logger.error("Barrier OPEN failed for camera %s (%s): %s", camera_id, driver_upper, err_msg)
            return self._set_state(
                camera_id,
                "ERROR",
                driver_upper,
                reason,
                camera_name,
                error=err_msg,
                driver_results=driver_results,
            )

        result = self._set_state(
            camera_id,
            "OPEN",
            driver_upper,
            reason,
            camera_name,
            error=err_msg,
            driver_results=driver_results,
        )
        if auto_close:
            hold = (
                hold_seconds
                if hold_seconds is not None
                else float(cfg.get("hold_seconds", self.hold_open_seconds))
            )
            self._schedule_auto_close(
                camera_id, driver_upper, camera_name, cfg, hold, trace_id=trace_id
            )
        return result

    def close_barrier(
        self,
        camera_id: int,
        driver: str = "MOCK",
        config: Optional[dict[str, Any]] = None,
        camera_name: str = "",
        reason: str = "MANUAL_CLOSE",
        trace_id: Optional[str] = None,
    ) -> dict[str, Any]:
        """Trigger barrier CLOSE using MOCK, 1+ USB_RELAY, 1+ HTTP_RELAY, or USB_AND_HTTP."""
        cfg = _merge_global_relay_defaults(config)
        driver_upper = _resolve_driver_name(driver)
        self._cancel_timer(camera_id)
        if driver_upper == "NONE":
            return self._set_state(
                camera_id,
                "NO_BARRIER",
                "NONE",
                reason,
                camera_name,
                driver_results=[
                    {
                        "driver": "NONE",
                        "target": "monitor_only",
                        "command": "SKIPPED",
                        "accepted": True,
                        "detail": "Monitoring only (no boom barrier configured)",
                        "duration_ms": 0.0,
                    }
                ],
            )
        self._set_state(camera_id, "CLOSING", driver_upper, reason, camera_name)

        try:
            ok, driver_results, err_msg = self._dispatch_command(
                camera_id=camera_id,
                driver_upper=driver_upper,
                cfg=cfg,
                open_cmd=False,
                reason=reason,
                trace_id=trace_id,
            )
        except Exception as exc:
            logger.error("Barrier CLOSE failed for camera %s (%s): %s", camera_id, driver_upper, exc)
            trace_logger.log(
                "BARRIER",
                f"Cam#{camera_id} driver={driver_upper} cmd=CLOSE status=ERROR error={exc}",
                level="ERROR",
                trace_id=trace_id,
            )
            return self._set_state(
                camera_id,
                "ERROR",
                driver_upper,
                reason,
                camera_name,
                error=str(exc),
            )

        if not ok:
            logger.error("Barrier CLOSE failed for camera %s (%s): %s", camera_id, driver_upper, err_msg)
            return self._set_state(
                camera_id,
                "ERROR",
                driver_upper,
                reason,
                camera_name,
                error=err_msg,
                driver_results=driver_results,
            )

        return self._set_state(
            camera_id,
            "CLOSED",
            driver_upper,
            reason,
            camera_name,
            error=err_msg,
            driver_results=driver_results,
        )

    def _pulse_usb_relay(self, config: dict[str, Any], *, port: str, open_cmd: bool) -> str:
        """Send a dry-contact pulse over serial USB relay under a per-COM-port mutex lock."""
        import serial  # type: ignore

        baud = int(config.get("baud_rate") or 9600)
        pulse_seconds = float(config.get("pulse_seconds") or 1.0)
        relay_on = bytes.fromhex(config.get("on_hex", "A00101A2"))
        relay_off = bytes.fromhex(config.get("off_hex", "A00100A1"))

        com_lock = self._get_com_lock(port)
        acquired = com_lock.acquire(timeout=4.0)
        if not acquired:
            trace_logger.log(
                "BARRIER",
                f"Serial COM lock timeout on {port} (avoided deadlock)",
                level="ERROR",
            )
            raise TimeoutError(f"Serial COM port {port} busy timeout (avoided deadlock)")
        try:
            with serial.Serial(port, baudrate=baud, timeout=2) as ser:
                if open_cmd:
                    ser.write(relay_on)
                    ser.flush()
                    held = min(max(pulse_seconds, 0.1), 5.0)
                    time.sleep(held)
                    ser.write(relay_off)
                    ser.flush()
                    return f"Serial {port}@{baud} pulsed ON->OFF ({held:.2f}s)"
                ser.write(relay_off)
                ser.flush()
                return f"Serial {port}@{baud} sent OFF frame"
        finally:
            com_lock.release()

    def _trigger_http_relay(self, config: dict[str, Any], *, url: str, action: str) -> str:
        """Send a local LAN HTTP request (supporting Digest/Basic Auth for IP camera relays)."""
        if not url:
            raise ValueError(f"Missing HTTP relay URL for action '{action}'")

        target_url = str(url).strip()
        username = str(config.get("http_username") or "").strip()
        password = str(config.get("http_password") or "")
        auth_type = str(config.get("http_auth_type") or "auto").strip().lower()

        # Also extract embedded credentials from http://user:pass@ip/... if present
        if "://" in target_url:
            scheme, rest = target_url.split("://", 1)
            slash_idx = rest.find("/")
            authority = rest if slash_idx == -1 else rest[:slash_idx]
            tail = "" if slash_idx == -1 else rest[slash_idx:]
            if "@" in authority:
                userinfo, hostpart = authority.rsplit("@", 1)
                if ":" in userinfo:
                    u_part, p_part = userinfo.split(":", 1)
                    if not username:
                        username = unquote(u_part)
                    if not password:
                        password = unquote(p_part)
                elif not username:
                    username = unquote(userinfo)
                target_url = f"{scheme}://{hostpart}{tail}"

        method = str(config.get("http_method", "GET")).upper()

        def _send(client: httpx.Client, auth_obj=None) -> httpx.Response:
            if method == "POST":
                return client.post(target_url, json={"action": action}, auth=auth_obj)
            return client.get(target_url, auth=auth_obj)

        with httpx.Client(trust_env=False, timeout=4.0) as client:
            if auth_type == "digest" and username:
                resp = _send(client, httpx.DigestAuth(username, password))
            elif auth_type == "basic" and username:
                resp = _send(client, httpx.BasicAuth(username, password))
            else:
                resp = _send(client, None)
                if resp.status_code == 401 and username and auth_type != "none":
                    www_auth = resp.headers.get("www-authenticate", "").lower()
                    if "digest" in www_auth:
                        resp = _send(client, httpx.DigestAuth(username, password))
                    else:
                        resp = _send(client, httpx.BasicAuth(username, password))

            resp.raise_for_status()
            body_preview = resp.text.strip().replace("\n", " ")[:80]
            return f"HTTP {method} {resp.status_code}" + (
                f" ({body_preview})" if body_preview else ""
            )


barrier_controller = BarrierController()
