import threading
from pathlib import Path
from uuid import uuid4

from src.app.scan_runner import ScanRunner
from src.contracts.models import LibraryRoot, ScanReport


def make_report(root_path: Path) -> ScanReport:
    return ScanReport(
        root=LibraryRoot(
            id=uuid4(),
            root_path=str(root_path),
            is_available=True,
            last_scanned_ms=1,
        ),
        outcomes=(),
        indexed=3,
        upgraded=1,
        skipped=2,
        failed=0,
        removed=4,
        embedding_failures=1,
    )


class FakePipeline:
    def __init__(self, report: ScanReport) -> None:
        self._report = report

    def scan_root(self, root_path: Path) -> ScanReport:
        return self._report


class BlockingPipeline:
    def __init__(self, report: ScanReport) -> None:
        self._report = report
        self.started = threading.Event()
        self.release = threading.Event()

    def scan_root(self, root_path: Path) -> ScanReport:
        self.started.set()
        self.release.wait(timeout=5.0)
        return self._report


class FailingPipeline:
    def scan_root(self, root_path: Path) -> ScanReport:
        raise RuntimeError("scan exploded")


def test_initial_status_is_idle() -> None:
    runner = ScanRunner(FakePipeline(make_report(Path("/library"))))
    assert runner.status().state == "idle"


def test_completed_scan_reports_counts() -> None:
    report = make_report(Path("/library"))
    runner = ScanRunner(FakePipeline(report))
    started = runner.start(Path("/library"))
    assert started.state in ("running", "completed")
    status = runner.wait(timeout=5.0)
    assert status.state == "completed"
    assert status.indexed == 3
    assert status.upgraded == 1
    assert status.skipped == 2
    assert status.removed == 4
    assert status.embedding_failures == 1
    assert status.root_path == "/library"


def test_second_start_is_ignored_while_running(tmp_path: Path) -> None:
    pipeline = BlockingPipeline(make_report(tmp_path))
    runner = ScanRunner(pipeline)
    first = runner.start(tmp_path)
    assert first.state == "running"
    assert pipeline.started.wait(timeout=5.0)
    second = runner.start(tmp_path)
    assert second.state == "running"
    pipeline.release.set()
    assert runner.wait(timeout=5.0).state == "completed"


def test_failure_is_reported() -> None:
    runner = ScanRunner(FailingPipeline())
    runner.start(Path("/library"))
    status = runner.wait(timeout=5.0)
    assert status.state == "failed"
    assert status.error == "RuntimeError"
