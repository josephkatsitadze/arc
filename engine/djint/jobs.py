"""Background job runner. One scan at a time; the UI polls progress."""
from __future__ import annotations

import threading

from .scanner import ScanProgress, Scanner


class JobManager:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._scanner: Scanner | None = None
        self._thread: threading.Thread | None = None
        self._last = ScanProgress()

    @property
    def busy(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start_scan(self, folder_ids: list[int] | None = None) -> bool:
        with self._lock:
            if self.busy:
                return False
            self._scanner = Scanner(folder_ids)
            self._thread = threading.Thread(target=self._scanner.run, name="scan", daemon=True)
            self._thread.start()
            return True

    def cancel_scan(self) -> None:
        if self._scanner:
            self._scanner.cancel.set()

    def status(self) -> dict:
        p = self._scanner.progress if self._scanner else self._last
        d = p.to_dict()
        d["busy"] = self.busy
        return d


jobs = JobManager()
