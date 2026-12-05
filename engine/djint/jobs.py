"""Background jobs: one scan and one analysis at a time; the UI polls progress.
A finished scan automatically queues analysis of new or changed tracks."""
from __future__ import annotations

import logging
import threading

from .analysis.runner import AnalysisProgress, AnalysisRunner
from .scanner import ScanProgress, Scanner

log = logging.getLogger(__name__)


class JobManager:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._scanner: Scanner | None = None
        self._scan_thread: threading.Thread | None = None
        self._analyzer: AnalysisRunner | None = None
        self._analysis_thread: threading.Thread | None = None
        self.auto_analyze = True

    @property
    def busy(self) -> bool:
        return self._scan_thread is not None and self._scan_thread.is_alive()

    @property
    def analysing(self) -> bool:
        return self._analysis_thread is not None and self._analysis_thread.is_alive()

    # ---- scan
    def start_scan(self, folder_ids: list[int] | None = None) -> bool:
        with self._lock:
            if self.busy:
                return False
            self._scanner = Scanner(folder_ids)
            self._scan_thread = threading.Thread(target=self._scan_then_analyse, name="scan", daemon=True)
            self._scan_thread.start()
            return True

    def _scan_then_analyse(self) -> None:
        assert self._scanner
        p = self._scanner.run()
        if self.auto_analyze and p.state == "done":
            self.start_analysis()

    def cancel_scan(self) -> None:
        if self._scanner:
            self._scanner.cancel.set()

    def status(self) -> dict:
        p = self._scanner.progress if self._scanner else ScanProgress(state="idle")
        d = p.to_dict()
        d["busy"] = self.busy
        return d

    # ---- analysis
    def start_analysis(self, track_ids: list[int] | None = None, force: bool = False) -> bool:
        with self._lock:
            if self.analysing:
                return False
            self._analyzer = AnalysisRunner(track_ids, force)
            self._analysis_thread = threading.Thread(target=self._analyzer.run, name="analysis", daemon=True)
            self._analysis_thread.start()
            return True

    def cancel_analysis(self) -> None:
        if self._analyzer:
            self._analyzer.cancel.set()

    def analysis_status(self) -> dict:
        p = self._analyzer.progress if self._analyzer else AnalysisProgress(state="idle")
        d = p.to_dict()
        d["busy"] = self.analysing
        return d


jobs = JobManager()
