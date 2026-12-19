"""Offline-resilient webhook and FCM alert queue dispatcher."""

from __future__ import annotations

import json
import logging
import threading
import time
from datetime import datetime, timezone

import httpx
from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models import AlertQueue, SystemSetting


logger = logging.getLogger(__name__)


def _load_alert_targets(db: Session) -> tuple[str, bool]:
    rows = db.query(SystemSetting).filter(
        SystemSetting.key.in_(["webhook_url", "fcm_enabled"])
    ).all()
    webhook_url = ""
    fcm_enabled = False
    for row in rows:
        try:
            val = json.loads(row.value)
        except json.JSONDecodeError:
            val = row.value
        if row.key == "webhook_url":
            webhook_url = str(val or "").strip()
        elif row.key == "fcm_enabled":
            fcm_enabled = bool(val)
    return webhook_url, fcm_enabled


class AlertDispatcher:
    """Queues internet alerts in SQLite and retries automatically when connectivity returns."""

    def __init__(self, retry_interval_seconds: float = 15.0) -> None:
        self.retry_interval_seconds = retry_interval_seconds
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._worker_loop, name="alert-dispatcher", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=3.0)
            self._thread = None

    def enqueue_scan_alert(self, db: Session, event_payload: dict) -> None:
        """Persist outbound webhook/FCM alerts to SQLite if configured."""
        webhook_url, fcm_enabled = _load_alert_targets(db)
        if not webhook_url and not fcm_enabled:
            return
        if webhook_url:
            db.add(
                AlertQueue(
                    target_type="webhook",
                    payload_json=json.dumps(event_payload),
                    status="PENDING",
                )
            )
            db.commit()

    def _worker_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self.flush_pending()
            except Exception as exc:
                logger.debug("Alert dispatcher cycle error: %s", exc)
            self._stop_event.wait(self.retry_interval_seconds)

    def flush_pending(self) -> int:
        """Attempt delivery of pending queued alerts; keep pending on network outage."""
        sent_count = 0
        with SessionLocal() as db:
            webhook_url, _ = _load_alert_targets(db)
            if not webhook_url:
                return 0

            pending = (
                db.query(AlertQueue)
                .filter(AlertQueue.status == "PENDING")
                .order_by(AlertQueue.id.asc())
                .limit(20)
                .all()
            )
            if not pending:
                return 0

            with httpx.Client(trust_env=False, timeout=4.0) as client:
                for item in pending:
                    item.attempts += 1
                    try:
                        payload = json.loads(item.payload_json)
                        resp = client.post(webhook_url, json=payload)
                        resp.raise_for_status()
                        item.status = "SENT"
                        item.sent_at = datetime.now(timezone.utc).replace(tzinfo=None)
                        item.last_error = None
                        sent_count += 1
                    except Exception as exc:
                        item.last_error = str(exc)[:500]
                        if item.attempts >= 50:
                            item.status = "FAILED"
                db.commit()
        return sent_count


alert_dispatcher = AlertDispatcher()
