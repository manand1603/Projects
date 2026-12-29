"""Periodic in-process evaluations with a last-known-good dashboard snapshot."""

import threading

from .audit import write_event
from .platform import PlatformError


class MonitoringService:
    def __init__(self, supervisor, interval_seconds=300):
        if type(interval_seconds) is not int or interval_seconds < 30:
            raise ValueError("Monitor interval must be an integer of at least 30 seconds.")
        self.supervisor = supervisor
        self.interval_seconds = interval_seconds
        self._snapshot = None
        self._snapshot_lock = threading.Lock()
        self._evaluation_lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="governance-monitor", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)

    def refresh(self):
        with self._evaluation_lock:
            snapshot = self.supervisor.dashboard()
            with self._snapshot_lock:
                self._snapshot = snapshot
            return snapshot

    def snapshot(self):
        with self._snapshot_lock:
            current = self._snapshot
        return current if current is not None else self.refresh()

    def _run(self):
        while not self._stop.is_set():
            try:
                self.refresh()
            except (PlatformError, RuntimeError, ValueError) as error:
                write_event(
                    {"type": "monitoring_error", "error": str(error)[:500]},
                    self.supervisor.audit_path,
                )
            if self._stop.wait(self.interval_seconds):
                break
