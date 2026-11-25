import logging
import time
from collections.abc import Callable
from pathlib import Path
from uuid import uuid4

from src.color_extractor.buckets import classify_color
from src.contracts.models import (
    AnalysisError,
    ColorProfile,
    ColorResult,
    EmbeddingRecord,
    FileScanFailed,
    FileScanIndexed,
    FileScanOutcome,
    FileScanSkip,
    GalleryFilters,
    IndexedImageRecord,
    LibraryRoot,
    ScanReport,
    StoredAnalysis,
    VisionAnalysisSuccess,
)
from src.contracts.ports import (
    ColorExtractor,
    SearchRepository,
    SemanticEmbedder,
    VisionIndexer,
)
from src.folder_scanner.geometry import classify_orientation, classify_resolution
from src.folder_scanner.metadata import build_metadata_analysis, extract_metadata_tags
from src.folder_scanner.scanner import (
    FileFingerprint,
    fingerprint_matches,
    iter_image_paths,
    read_image_dimensions,
    sha256_for_file,
)

EMBEDDING_ERRORS = (OSError, RuntimeError, ValueError)
LOGGER = logging.getLogger(__name__)


class IndexingPipeline:
    def __init__(
        self,
        repository: SearchRepository,
        color_extractor: ColorExtractor,
        vision: VisionIndexer | None,
        embedder: SemanticEmbedder | None,
        clock: Callable[[], int] | None = None,
    ) -> None:
        self._repository = repository
        self._color_extractor = color_extractor
        self._vision = vision
        self._embedder = embedder
        self._clock = clock if clock is not None else lambda: int(time.time() * 1000)

    def scan_root(self, root_path: Path) -> ScanReport:
        resolved = root_path.resolve()
        if not resolved.is_dir():
            root = self._mark_unavailable(resolved)
            return ScanReport(
                root=root,
                outcomes=(),
                indexed=0,
                upgraded=0,
                skipped=0,
                failed=0,
                removed=0,
                embedding_failures=0,
            )
        root = self._ensure_root(resolved)
        seen: set[str] = set()
        outcomes: list[FileScanOutcome] = []
        indexed = 0
        upgraded = 0
        skipped = 0
        failed = 0
        embedding_failures = 0
        for path in iter_image_paths(resolved):
            seen.add(str(path))
            try:
                outcome = self._index_file(root, path)
            except Exception as error:
                LOGGER.exception("Scan failed for %s (%s)", path, type(error).__name__)
                outcome = FileScanFailed(
                    file_path=str(path), error=AnalysisError.INTERNAL_ERROR
                )
            outcomes.append(outcome)
            if isinstance(outcome, FileScanIndexed):
                indexed += 1
                upgraded += int(outcome.upgraded)
                embedding_failures += int(outcome.embedding_failed)
            elif isinstance(outcome, FileScanSkip):
                skipped += 1
            else:
                failed += 1
        if upgraded > 0:
            self._repository.rebuild_fts()
        removed = self._remove_missing(root, seen)
        return ScanReport(
            root=root,
            outcomes=tuple(outcomes),
            indexed=indexed,
            upgraded=upgraded,
            skipped=skipped,
            failed=failed,
            removed=removed,
            embedding_failures=embedding_failures,
        )

    def _index_file(self, root: LibraryRoot, path: Path) -> FileScanOutcome:
        existing = self._repository.get_by_path(str(path))
        hashed = sha256_for_file(path, existing)
        if hashed is None:
            return FileScanFailed(file_path=str(path), error=AnalysisError.IO_ERROR)
        fingerprint, sha256 = hashed
        if self._is_unchanged(existing, fingerprint):
            return FileScanSkip(file_path=str(path), reason="unchanged_fingerprint")
        dimensions = read_image_dimensions(path)
        if dimensions is None:
            return FileScanFailed(file_path=str(path), error=AnalysisError.DECODE_FAILED)
        width, height = dimensions
        analysis, used_cache, upgraded = self._analysis_for(path, existing, sha256, width, height)
        color = self._color_for(path, existing, sha256)
        metadata_tags = extract_metadata_tags(path, width, height)
        embedding_failed = not self._embedding_for(path, sha256)
        record = IndexedImageRecord(
            id=existing.id if existing is not None else uuid4(),
            root_id=root.id,
            sha256=sha256,
            file_path=str(path),
            width=width,
            height=height,
            orientation=classify_orientation(width, height),
            resolution_class=classify_resolution(width, height),
            color_bucket=classify_color(color),
            file_size_bytes=max(1, fingerprint.file_size_bytes),
            file_mtime_ms=max(1, fingerprint.file_mtime_ms),
            color=color,
            analysis=analysis,
            metadata_tags=metadata_tags,
            manual_tags=existing.manual_tags if existing is not None else (),
            is_favorite=existing.is_favorite if existing is not None else False,
            indexed_at_ms=max(1, self._clock()),
        )
        self._repository.upsert_record(record)
        return FileScanIndexed(
            record=record,
            used_cached_analysis=used_cache,
            upgraded=upgraded,
            embedding_failed=embedding_failed,
        )

    def _is_unchanged(
        self, existing: IndexedImageRecord | None, fingerprint: FileFingerprint
    ) -> bool:
        if existing is None or not fingerprint_matches(existing, fingerprint):
            return False
        vision = self._vision
        if vision is None or not vision.is_available:
            return True
        if isinstance(existing.analysis, VisionAnalysisSuccess):
            return existing.analysis.model_version == vision.model_version
        return False

    def _analysis_for(
        self,
        path: Path,
        existing: IndexedImageRecord | None,
        sha256: str,
        width: int,
        height: int,
    ) -> tuple[StoredAnalysis, bool, bool]:
        if self._vision is None or not self._vision.is_available:
            fallback = build_metadata_analysis(
                path, width, height, AnalysisError.MODEL_LOAD_FAILED
            )
            return fallback, False, False
        cached = self._repository.get_cached_analysis(sha256, self._vision.model_version)
        if cached is not None:
            return cached, True, self._is_upgrade(existing, cached)
        result = self._vision.analyze_image(path)
        if isinstance(result, VisionAnalysisSuccess):
            self._repository.put_cached_analysis(sha256, result)
            return result, False, self._is_upgrade(existing, result)
        if existing is not None and isinstance(existing.analysis, VisionAnalysisSuccess):
            return existing.analysis, False, False
        fallback = build_metadata_analysis(path, width, height, result.error)
        return fallback, False, False

    def _is_upgrade(
        self, existing: IndexedImageRecord | None, analysis: VisionAnalysisSuccess
    ) -> bool:
        if existing is None:
            return False
        return existing.analysis.model_version != analysis.model_version

    def _color_for(
        self,
        path: Path,
        existing: IndexedImageRecord | None,
        sha256: str,
    ) -> ColorResult:
        if (
            existing is not None
            and existing.sha256 == sha256
            and isinstance(existing.color, ColorProfile)
        ):
            return existing.color
        for record in self._repository.get_records_by_sha256_list(
            [sha256], GalleryFilters()
        ):
            if isinstance(record.color, ColorProfile):
                return record.color
        return self._color_extractor.extract_profile(path)

    def _embedding_for(self, path: Path, sha256: str) -> bool:
        embedder = self._embedder
        if embedder is None or not embedder.is_available:
            return True
        if self._repository.get_embedding(sha256, embedder.model_version) is not None:
            return True
        try:
            vector = embedder.embed_image(path)
        except EMBEDDING_ERRORS:
            return False
        self._repository.put_embedding(
            EmbeddingRecord(
                sha256=sha256,
                model_version=embedder.model_version,
                dimensions=embedder.dimensions,
                vector=vector,
            )
        )
        return True

    def _remove_missing(self, root: LibraryRoot, seen: set[str]) -> int:
        stale = [
            stored.image_id
            for stored in self._repository.list_records_for_root(root.id)
            if stored.file_path not in seen
        ]
        if not stale:
            return 0
        return self._repository.delete_by_ids(stale)

    def _ensure_root(self, resolved: Path) -> LibraryRoot:
        now = max(1, self._clock())
        for root in self._repository.list_roots():
            if root.root_path == str(resolved):
                updated = root.model_copy(
                    update={"is_available": True, "last_scanned_ms": now}
                )
                self._repository.upsert_root(updated)
                return updated
        root = LibraryRoot(
            id=uuid4(),
            root_path=str(resolved),
            is_available=True,
            last_scanned_ms=now,
        )
        self._repository.upsert_root(root)
        return root

    def _mark_unavailable(self, resolved: Path) -> LibraryRoot:
        for root in self._repository.list_roots():
            if root.root_path == str(resolved):
                self._repository.set_root_availability(root.id, False)
                return root.model_copy(update={"is_available": False})
        return LibraryRoot(
            id=uuid4(),
            root_path=str(resolved),
            is_available=False,
            last_scanned_ms=max(1, self._clock()),
        )
