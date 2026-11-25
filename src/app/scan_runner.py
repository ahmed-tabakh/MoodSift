import threading
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from src.contracts.models import ScanReport
from src.contracts.ports import IndexingService


class ScanStatus(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    state: Literal["idle", "running", "completed", "failed"]
    root_path: str
    indexed: int = Field(ge=0)
    upgraded: int = Field(ge=0)
    skipped: int = Field(ge=0)
    failed: int = Field(ge=0)
    removed: int = Field(ge=0)
    embedding_failures: int = Field(ge=0)
    error: str | None = None


def _idle(root_path: str) -> ScanStatus:
    return ScanStatus(
        state="idle",
        root_path=root_path,
        indexed=0,
        upgraded=0,
        skipped=0,
        failed=0,
        removed=0,
        embedding_failures=0,
    )


class ScanRunner:
    def __init__(self, pipeline: IndexingService) -> None:
        self._pipeline = pipeline
        self._lock = threading.Lock()
        self._status = _idle("")
        self._thread: threading.Thread | None = None

    def status(self) -> ScanStatus:
        with self._lock:
            return self._status

    def start(self, root_path: Path) -> ScanStatus:
        resolved = root_path.resolve()
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return self._status
            start = _idle(str(resolved))
            self._status = start.model_copy(update={"state": "running"})
            thread = threading.Thread(
                target=self._run,
                args=(resolved,),
                name="moodsift-scan",
                daemon=True,
            )
            self._thread = thread
            thread.start()
        return self.status()

    def wait(self, timeout: float | None = None) -> ScanStatus:
        thread = self._thread
        if thread is not None:
            thread.join(timeout)
        return self.status()

    def _run(self, root_path: Path) -> None:
        try:
            report = self._pipeline.scan_root(root_path)
        except Exception as error:
            with self._lock:
                self._status = self._status.model_copy(
                    update={"state": "failed", "error": type(error).__name__}
                )
            return
        self._complete(report)

    def _complete(self, report: ScanReport) -> None:
        with self._lock:
            self._status = ScanStatus(
                state="completed",
                root_path=report.root.root_path,
                indexed=report.indexed,
                upgraded=report.upgraded,
                skipped=report.skipped,
                failed=report.failed,
                removed=report.removed,
                embedding_failures=report.embedding_failures,
            )
