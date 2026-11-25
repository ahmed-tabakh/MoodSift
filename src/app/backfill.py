from collections.abc import Callable
from pathlib import Path

from src.color_extractor.buckets import classify_color
from src.contracts.models import BackfillReport
from src.contracts.ports import SearchRepository
from src.folder_scanner.geometry import classify_orientation, classify_resolution
from src.folder_scanner.scanner import read_image_dimensions

ProgressCallback = Callable[[int, int], None]


class MetadataBackfill:
    def __init__(
        self,
        repository: SearchRepository,
        progress: ProgressCallback | None = None,
    ) -> None:
        self._repository = repository
        self._progress = progress

    def run(self) -> BackfillReport:
        roots = {root.id: root for root in self._repository.list_roots()}
        records = self._repository.list_records_missing_metadata()
        total = len(records)
        repaired = 0
        skipped = 0
        failed = 0
        for index, record in enumerate(records, start=1):
            root = roots.get(record.root_id)
            if root is None or not root.is_available:
                skipped += 1
            else:
                dimensions = read_image_dimensions(Path(record.file_path))
                if dimensions is None:
                    failed += 1
                else:
                    width, height = dimensions
                    self._repository.update_metadata(
                        record.id,
                        width,
                        height,
                        classify_orientation(width, height),
                        classify_resolution(width, height),
                        classify_color(record.color),
                    )
                    repaired += 1
            if self._progress is not None:
                self._progress(index, total)
        return BackfillReport(
            candidates=total,
            repaired=repaired,
            skipped_unavailable=skipped,
            failed=failed,
        )
