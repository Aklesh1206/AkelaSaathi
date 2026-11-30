"""Background Scheduled Jobs Worker (nightly_drift, evening_digest, schedule_calls)."""

from __future__ import annotations

import sqlite3
import threading
from datetime import datetime, timezone

from app.config import AppConfig
from app.services.digest_service import build_evening_digest
from app.services.drift_service import recompute_parent_drift
from app.services.linucb_scheduler import select_social_slot
from app.services.settings_service import get_effective_config


def run_scheduled_jobs_once(db: sqlite3.Connection, config: AppConfig) -> dict[str, object]:
    """Executes all 3 periodic jobs across active parents."""
    effective_cfg = get_effective_config(db, config)
    parents = [
        dict(r)
        for r in db.execute("SELECT parent_id, name FROM parents WHERE status = 'active' ORDER BY created_at ASC").fetchall()
    ]
    results = []
    for p in parents:
        pid = p["parent_id"]
        drift = recompute_parent_drift(db, pid)
        plan = select_social_slot(db, pid)
        digest = build_evening_digest(db, pid, effective_cfg)
        results.append(
            {
                "parentId": pid,
                "parentName": p["name"],
                "nightlyDriftStatus": drift["status"],
                "scheduledSlot": plan["chosenSlot"],
                "digestStatus": "paused" if digest.get("stopped") else digest.get("deliveryStatus"),
            }
        )

    return {
        "ranAt": datetime.now(timezone.utc).isoformat(),
        "jobs": ["nightly_drift", "schedule_calls", "evening_digest"],
        "parentsProcessed": len(results),
        "results": results,
    }


class ScheduledJobsWorker:
    """Lightweight daemon thread running periodic jobs under the shared DB lock."""

    def __init__(
        self,
        db: sqlite3.Connection,
        config: AppConfig,
        db_lock: threading.Lock,
        interval_seconds: int = 3600,
    ) -> None:
        self._db = db
        self._config = config
        self._lock = db_lock
        self._interval = interval_seconds
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self.last_run: dict[str, object] | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._loop, name="akelasaathi-jobs", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=2.0)

    def run_now(self) -> dict[str, object]:
        with self._lock:
            self.last_run = run_scheduled_jobs_once(self._db, self._config)
        return self.last_run

    def status(self) -> dict[str, object]:
        return {
            "workerRunning": bool(self._thread and self._thread.is_alive()),
            "intervalSeconds": self._interval,
            "digestHourLocal": self._config.digest_hour_local,
            "timezone": self._config.timezone,
            "lastRun": self.last_run,
        }

    def _loop(self) -> None:
        # Initial warm pass shortly after boot, then periodic interval
        if not self._stop_event.wait(2.0):
            try:
                self.run_now()
            except Exception:
                pass
        while not self._stop_event.wait(self._interval):
            try:
                self.run_now()
            except Exception:
                pass
