"""Zero-Tech Hardware Auto-Discovery for USB Relays, Webcams, and LAN RTSP Cameras."""

from __future__ import annotations

import ipaddress
import socket
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

from app.config import get_lan_ip


RELAY_USB_KEYWORDS = ("CH340", "CP210", "FTDI", "ARDUINO", "USB-SERIAL", "RELAY", "UART", "ACM")

SPEED_GUIDANCE_25KMH = [
    "Set camera Shutter Speed to 1/1000s (or faster) to freeze 20-25 km/h plates without motion blur.",
    "Set Frame Rate to 25-30 FPS with H.264 CBR encoding (avoid variable low-FPS power-saving modes).",
    "Mount camera 3-5 meters before the boom barrier at 15-30 degree downward angle.",
    "Keep Plate ROI focused on the lower-center bumper lane so EdgeGate skips background trees/pedestrians.",
]


def scan_usb_serial_ports() -> list[dict[str, Any]]:
    """Enumerate physical USB/COM serial ports and flag likely boom-barrier relay devices."""
    ports: list[dict[str, Any]] = []
    try:
        from serial.tools import list_ports  # type: ignore

        for p in list_ports.comports():
            desc = str(p.description or "")
            hwid = str(p.hwid or "")
            combined = f"{desc} {hwid}".upper()
            is_likely_relay = any(kw in combined for kw in RELAY_USB_KEYWORDS)
            ports.append(
                {
                    "device": str(p.device),
                    "description": desc,
                    "hwid": hwid,
                    "likely_relay": is_likely_relay,
                }
            )
    except Exception:
        pass
    ports.sort(key=lambda item: (not item["likely_relay"], item["device"]))
    return ports


def scan_local_webcams(max_index: int = 2) -> list[dict[str, Any]]:
    """Probe local USB/built-in webcams (webcam://0..N)."""
    found: list[dict[str, Any]] = []
    try:
        import cv2

        for idx in range(max_index + 1):
            cap = cv2.VideoCapture(idx)
            try:
                if cap.isOpened():
                    ok, frame = cap.read()
                    if ok and frame is not None:
                        h, w = frame.shape[:2]
                        found.append(
                            {
                                "source_url": f"webcam://{idx}",
                                "label": f"Local USB / Built-in Camera #{idx} ({w}x{h})",
                                "width": w,
                                "height": h,
                            }
                        )
            finally:
                cap.release()
    except Exception:
        pass
    return found


def _probe_tcp(ip: str, port: int, timeout: float = 0.22) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(timeout)
        return s.connect_ex((ip, port)) == 0


def scan_lan_devices(quick: bool = True) -> dict[str, Any]:
    """Scan local /24 subnet for RTSP cameras (554/8554) and HTTP/Node-RED barrier relays (1880/80)."""
    lan_ip = get_lan_ip()
    if lan_ip == "127.0.0.1":
        return {"lan_ip": lan_ip, "cameras": [], "http_relays": []}

    net = ipaddress.ip_network(f"{lan_ip}/24", strict=False)
    hosts = [str(ip) for ip in net.hosts() if str(ip) != lan_ip]
    if quick:
        # Prioritize common CCTV/IoT static ranges (.1-.30, .100-.254) for <1.2s scan
        hosts = [
            h
            for h in hosts
            if int(h.rsplit(".", 1)[-1]) <= 30 or int(h.rsplit(".", 1)[-1]) >= 100
        ]

    cameras: list[dict[str, Any]] = []
    http_relays: list[dict[str, Any]] = []

    def check_host(ip: str) -> list[tuple[str, int]]:
        open_ports: list[tuple[str, int]] = []
        for p in (554, 8554, 1880):
            if _probe_tcp(ip, p, timeout=0.18):
                open_ports.append((ip, p))
        return open_ports

    with ThreadPoolExecutor(max_workers=48) as pool:
        futures = [pool.submit(check_host, ip) for ip in hosts]
        for fut in as_completed(futures):
            try:
                for ip, port in fut.result():
                    if port in (554, 8554):
                        cameras.append(
                            {
                                "ip": ip,
                                "port": port,
                                "suggested_rtsp_url": f"rtsp://admin:password@{ip}:{port}/Streaming/Channels/101",
                                "label": f"IP Camera at {ip}:{port}",
                            }
                        )
                    elif port == 1880:
                        http_relays.append(
                            {
                                "ip": ip,
                                "port": port,
                                "suggested_url": f"http://{ip}:{port}/relay/edgegate?turn=on",
                                "label": f"LAN Relay Controller at {ip}:{port}",
                            }
                        )
            except Exception:
                pass

    cameras.sort(key=lambda c: c["ip"])
    http_relays.sort(key=lambda r: r["ip"])
    return {
        "lan_ip": lan_ip,
        "cameras": cameras,
        "http_relays": http_relays,
    }


def auto_discover_all(*, include_webcams: bool = False, include_lan: bool = True) -> dict[str, Any]:
    """Run hardware discovery for zero-tech automatic setup pre-filling."""
    usb_ports = scan_usb_serial_ports()
    webcams = scan_local_webcams() if include_webcams else []
    lan = scan_lan_devices(quick=True) if include_lan else {"lan_ip": get_lan_ip(), "cameras": [], "http_relays": []}

    recommended_usb = usb_ports[0]["device"] if usb_ports else ""
    recommended_http = (
        lan["http_relays"][0]["suggested_url"]
        if lan["http_relays"]
        else ""
    )
    if recommended_usb and recommended_http:
        recommended_driver = "USB_AND_HTTP"
    elif recommended_usb:
        recommended_driver = "USB_RELAY"
    elif recommended_http:
        recommended_driver = "HTTP_RELAY"
    else:
        recommended_driver = "MOCK"

    return {
        "lan_ip": lan["lan_ip"],
        "usb_ports": usb_ports,
        "webcams": webcams,
        "lan_cameras": lan["cameras"],
        "http_relays": lan["http_relays"],
        "recommended_usb_port": recommended_usb,
        "recommended_http_relay_url": recommended_http,
        "recommended_barrier_driver": recommended_driver,
        "speed_guidance_25kmh": SPEED_GUIDANCE_25KMH,
    }
