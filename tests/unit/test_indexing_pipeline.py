import os
import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest
from PIL import Image

from src.app.indexing import IndexingPipeline
from src.color_extractor.extractor import PillowColorExtractor
from src.contracts.models import (
    AnalysisError,
    FileScanFailed,
    FileScanIndexed,
    FileScanSkip,
    GalleryFilters,
    MetadataOnlyAnalysis,
    SceneTag,
    StoredAnalysis,
    VisionAnalysisFailed,
    VisionAnalysisResult,
    VisionAnalysisSuccess,
)
from src.folder_scanner.scanner import sha256_file
from src.sqlite_index.repository import SqliteSearchRepository


class FakeVision:
    def __init__(self, version: str = "vision-v1") -> None:
        self.available = True
        self.calls = 0
        self.version = version
        self.results: list[VisionAnalysisResult] = []

    @property
    def is_available(self) -> bool:
        return self.available

    @property
    def model_version(self) -> str:
        return self.version

    def analyze_image(self, image_path: Path) -> VisionAnalysisResult:
        self.calls += 1
        if self.results:
            return self.results.pop(0)
        return VisionAnalysisSuccess(
            reasoning=f"description of {image_path.name}",
            objects=(),
            scene_tags=(SceneTag(tag="indoor", score=0.9),),
            model_version=self.version,
        )


class FakeEmbedder:
    def __init__(self) -> None:
        self.fail = False
        self.calls = 0

    @property
    def is_available(self) -> bool:
        return True

    @property
    def model_version(self) -> str:
        return "clip-v1"

    @property
    def dimensions(self) -> int:
        return 3

    def embed_image(self, image_path: Path) -> tuple[float, ...]:
        self.calls += 1
        if self.fail:
            raise RuntimeError("embedding failed")
        return (1.0, 0.0, 0.0)

    def embed_query(self, query_text: str) -> tuple[float, ...]:
        return (1.0, 0.0, 0.0)


class Clock:
    def __init__(self) -> None:
        self.value = 0

    def __call__(self) -> int:
        self.value += 1
        return self.value


def save_image(path: Path, color: tuple[int, int, int] = (20, 30, 40)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (16, 16), color).save(path)
    return path


def make_pipeline(
    repository: SqliteSearchRepository,
    vision: FakeVision | None,
    embedder: FakeEmbedder | None,
    clock: Clock,
) -> IndexingPipeline:
    return IndexingPipeline(
        repository=repository,
        color_extractor=PillowColorExtractor(),
        vision=vision,
        embedder=embedder,
        clock=clock,
    )


def bump_mtime(path: Path) -> None:
    info = path.stat()
    os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns + 2_000_000_000))


@pytest.fixture
def repository(tmp_path: Path) -> Iterator[SqliteSearchRepository]:
    repo = SqliteSearchRepository(tmp_path / "index.sqlite3")
    yield repo
    repo.close()


@pytest.fixture
def library(tmp_path: Path) -> Path:
    return tmp_path / "library"


@pytest.fixture
def clock() -> Clock:
    return Clock()


def test_first_scan_indexes_image(
    repository: SqliteSearchRepository, library: Path, clock: Clock
) -> None:
    image = save_image(library / "photo.png")
    pipeline = make_pipeline(repository, FakeVision(), FakeEmbedder(), clock)
    report = pipeline.scan_root(library)

    assert report.indexed == 1
    assert report.failed == 0
    assert report.skipped == 0
    assert report.root.is_available is True
    record = repository.get_by_path(str(image))
    assert record is not None
    assert record.sha256 == sha256_file(image)
    assert isinstance(record.analysis, VisionAnalysisSuccess)
    assert repository.get_embedding(record.sha256, "clip-v1") is not None
    assert repository.get_cached_analysis(record.sha256, "vision-v1") is not None


def test_second_scan_skips_unchanged_image(
    repository: SqliteSearchRepository, library: Path, clock: Clock
) -> None:
    save_image(library / "photo.png")
    pipeline = make_pipeline(repository, FakeVision(), FakeEmbedder(), clock)
    pipeline.scan_root(library)
    report = pipeline.scan_root(library)
    assert report.skipped == 1
    assert report.indexed == 0
    outcome = report.outcomes[0]
    assert isinstance(outcome, FileScanSkip)
    assert outcome.reason == "unchanged_fingerprint"


def test_duplicate_content_shares_cache_but_keeps_paths(
    repository: SqliteSearchRepository, library: Path, clock: Clock
) -> None:
    first = save_image(library / "one.png")
    second = save_image(library / "two.png")
    vision = FakeVision()
    report = make_pipeline(repository, vision, FakeEmbedder(), clock).scan_root(library)

    indexed = [
        outcome for outcome in report.outcomes if isinstance(outcome, FileScanIndexed)
    ]
    assert {outcome.record.file_path for outcome in indexed} == {str(first), str(second)}
    assert indexed[0].record.sha256 == indexed[1].record.sha256
    assert indexed[1].used_cached_analysis is True
    assert vision.calls == 1


def test_metadata_only_record_upgrades_when_vision_returns(
    repository: SqliteSearchRepository, library: Path, clock: Clock
) -> None:
    image = save_image(library / "photo.png")
    vision = FakeVision()
    vision.available = False
    pipeline = make_pipeline(repository, vision, FakeEmbedder(), clock)
    first = pipeline.scan_root(library)
    assert first.indexed == 1
    record = repository.get_by_path(str(image))
    assert record is not None
    assert isinstance(record.analysis, MetadataOnlyAnalysis)

    vision.available = True
    second = pipeline.scan_root(library)
    assert second.upgraded == 1
    upgraded = repository.get_by_path(str(image))
    assert upgraded is not None
    assert isinstance(upgraded.analysis, VisionAnalysisSuccess)


def test_vision_failure_falls_back_to_metadata(
    repository: SqliteSearchRepository, library: Path, clock: Clock
) -> None:
    image = save_image(library / "photo.png")
    vision = FakeVision()
    vision.results = [VisionAnalysisFailed(error=AnalysisError.INVALID_JSON)]
    pipeline = make_pipeline(repository, vision, FakeEmbedder(), clock)
    report = pipeline.scan_root(library)

    assert report.indexed == 1
    record = repository.get_by_path(str(image))
    assert record is not None
    analysis = record.analysis
    assert isinstance(analysis, MetadataOnlyAnalysis)
    assert analysis.fallback_reason == AnalysisError.INVALID_JSON
    assert repository.get_embedding(record.sha256, "clip-v1") is not None


def test_embedding_failure_is_counted(
    repository: SqliteSearchRepository, library: Path, clock: Clock
) -> None:
    image = save_image(library / "photo.png")
    embedder = FakeEmbedder()
    embedder.fail = True
    report = make_pipeline(repository, FakeVision(), embedder, clock).scan_root(library)

    assert report.indexed == 1
    assert report.embedding_failures == 1
    record = repository.get_by_path(str(image))
    assert record is not None
    assert repository.get_embedding(record.sha256, "clip-v1") is None


def test_missing_root_marks_unavailable_and_preserves_records(
    repository: SqliteSearchRepository, library: Path, clock: Clock
) -> None:
    image = save_image(library / "photo.png")
    pipeline = make_pipeline(repository, FakeVision(), FakeEmbedder(), clock)
    pipeline.scan_root(library)

    shutil.rmtree(library)
    report = pipeline.scan_root(library)

    assert report.root.is_available is False
    assert repository.get_by_path(str(image)) is not None
    assert all(not root.is_available for root in repository.list_roots())


def test_reconcile_removes_deleted_files(
    repository: SqliteSearchRepository, library: Path, clock: Clock
) -> None:
    kept = save_image(library / "kept.png")
    removed = save_image(library / "removed.png")
    pipeline = make_pipeline(repository, FakeVision(), FakeEmbedder(), clock)
    pipeline.scan_root(library)

    removed.unlink()
    report = pipeline.scan_root(library)

    assert report.removed == 1
    assert repository.get_by_path(str(kept)) is not None
    assert repository.get_by_path(str(removed)) is None


def test_annotations_survive_reindex(
    repository: SqliteSearchRepository, library: Path, clock: Clock
) -> None:
    image = save_image(library / "photo.png")
    pipeline = make_pipeline(repository, FakeVision(), FakeEmbedder(), clock)
    pipeline.scan_root(library)
    record = repository.get_by_path(str(image))
    assert record is not None
    repository.update_user_annotations(record.id, ("sunset",), True)

    bump_mtime(image)
    report = pipeline.scan_root(library)

    assert report.indexed == 1
    updated = repository.get_by_path(str(image))
    assert updated is not None
    assert updated.manual_tags == ("sunset",)
    assert updated.is_favorite is True
    assert updated.analysis == record.analysis


def test_changed_mtime_reindexes(
    repository: SqliteSearchRepository, library: Path, clock: Clock
) -> None:
    image = save_image(library / "photo.png")
    pipeline = make_pipeline(repository, FakeVision(), FakeEmbedder(), clock)
    pipeline.scan_root(library)

    bump_mtime(image)
    report = pipeline.scan_root(library)

    assert report.indexed == 1
    assert report.skipped == 0


def test_metadata_fallback_keeps_semantic_filename_and_folder_tags(
    repository: SqliteSearchRepository, library: Path, clock: Clock
) -> None:
    image = save_image(library / "sunset_alps.png")
    vision = FakeVision()
    vision.available = False
    pipeline = make_pipeline(repository, vision, None, clock)
    pipeline.scan_root(library)
    record = repository.get_by_path(str(image))
    assert record is not None
    analysis: StoredAnalysis = record.analysis
    assert analysis.status == "metadata_only"
    tags = {tag.tag for tag in analysis.scene_tags}
    assert {"sunset", "alps", "library"} <= tags
    assert "image" not in tags
    assert "landscape" not in tags
    assert repository.list_recent(GalleryFilters(), 10, 0)[0].file_path == str(image)


def test_model_version_bump_reanalyzes_existing_records(
    repository: SqliteSearchRepository, library: Path, clock: Clock
) -> None:
    image = save_image(library / "sunset_alps.png")
    vision = FakeVision()
    pipeline = make_pipeline(repository, vision, FakeEmbedder(), clock)
    first = pipeline.scan_root(library)
    assert first.indexed == 1
    assert first.upgraded == 0
    original = repository.get_by_path(str(image))
    assert original is not None
    assert isinstance(original.analysis, VisionAnalysisSuccess)
    assert original.analysis.model_version == "vision-v1"

    vision.version = "vision-v2"
    vision.results = [
        VisionAnalysisSuccess(
            reasoning="alpine ridge at dusk",
            objects=(),
            scene_tags=(SceneTag(tag="alpine", score=0.9),),
            model_version="vision-v2",
        )
    ]
    second = pipeline.scan_root(library)

    assert second.skipped == 0
    assert second.upgraded == 1
    updated = repository.get_by_path(str(image))
    assert updated is not None
    assert isinstance(updated.analysis, VisionAnalysisSuccess)
    assert updated.analysis.model_version == "vision-v2"
    assert repository.get_cached_analysis(updated.sha256, "vision-v1") is not None
    hits = repository.search_fts("alpine", GalleryFilters(), 10, 0)
    assert [hit.record.file_path for hit in hits] == [str(image)]


def test_failed_upgrade_keeps_previous_analysis(
    repository: SqliteSearchRepository, library: Path, clock: Clock
) -> None:
    image = save_image(library / "sunset_alps.png")
    vision = FakeVision()
    pipeline = make_pipeline(repository, vision, FakeEmbedder(), clock)
    pipeline.scan_root(library)

    vision.version = "vision-v2"
    vision.results = [VisionAnalysisFailed(error=AnalysisError.INVALID_JSON)]
    report = pipeline.scan_root(library)

    assert report.upgraded == 0
    record = repository.get_by_path(str(image))
    assert record is not None
    assert isinstance(record.analysis, VisionAnalysisSuccess)
    assert record.analysis.model_version == "vision-v1"


def test_unexpected_index_error_is_isolated(
    repository: SqliteSearchRepository,
    library: Path,
    clock: Clock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    good = save_image(library / "sunset_alps.png")
    broken = save_image(library / "harbor_lights.png")
    pipeline = make_pipeline(repository, FakeVision(), FakeEmbedder(), clock)
    original = pipeline._index_file

    def failing(root: object, path: Path) -> object:
        if path == broken:
            raise RuntimeError("unexpected parser failure")
        return original(root, path)

    monkeypatch.setattr(pipeline, "_index_file", failing)
    report = pipeline.scan_root(library)

    assert report.indexed == 1
    assert report.failed == 1
    failed = next(
        outcome
        for outcome in report.outcomes
        if isinstance(outcome, FileScanFailed)
    )
    assert failed.file_path == str(broken)
    assert failed.error == AnalysisError.INTERNAL_ERROR
    assert repository.get_by_path(str(good)) is not None
