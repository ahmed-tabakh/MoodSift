from collections.abc import Iterator
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from src.app.search import HybridSearchService
from src.contracts.models import (
    BrightnessLevel,
    ColorBucket,
    ColorProfile,
    EmbeddingRecord,
    GalleryFilters,
    IndexedImageRecord,
    LibraryRoot,
    Orientation,
    ResolutionClass,
    SaturationLevel,
    SceneTag,
    TemperatureLevel,
    VisionAnalysisSuccess,
)
from src.sqlite_index.repository import SqliteSearchRepository


class FakeEmbedder:
    def __init__(self, vectors: dict[str, tuple[float, ...]]) -> None:
        self._vectors = vectors
        self.fail = False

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
        return (1.0, 0.0, 0.0)

    def embed_query(self, query_text: str) -> tuple[float, ...]:
        if self.fail:
            raise RuntimeError("embedding unavailable")
        return self._vectors.get(query_text, (0.0, 1.0, 0.0))


def make_record(
    root_id: UUID,
    file_path: str,
    sha256: str,
    indexed_at_ms: int,
    scene_tag: str = "office",
) -> IndexedImageRecord:
    return IndexedImageRecord(
        id=uuid4(),
        root_id=root_id,
        sha256=sha256,
        file_path=file_path,
        width=10,
        height=10,
        orientation=Orientation.SQUARE,
        resolution_class=ResolutionClass.BELOW_1080P,
        color_bucket=ColorBucket.UNKNOWN,
        file_size_bytes=1,
        file_mtime_ms=1,
        color=ColorProfile(
            dominant_hex="#101010",
            palette_hex=("#101010",),
            brightness=BrightnessLevel.DARK,
            temperature=TemperatureLevel.COOL,
            saturation=SaturationLevel.MUTED,
        ),
        analysis=VisionAnalysisSuccess(
            reasoning=f"{scene_tag} scene",
            objects=(),
            scene_tags=(SceneTag(tag=scene_tag, score=0.9),),
            model_version="vision-v1",
        ),
        metadata_tags=(SceneTag(tag="desk", score=1.0),),
        indexed_at_ms=indexed_at_ms,
    )


@pytest.fixture
def repository(tmp_path: Path) -> Iterator[SqliteSearchRepository]:
    repo = SqliteSearchRepository(tmp_path / "search.sqlite3")
    yield repo
    repo.close()


def seed(
    repository: SqliteSearchRepository,
) -> tuple[LibraryRoot, IndexedImageRecord, IndexedImageRecord]:
    root = LibraryRoot(id=uuid4(), root_path="/library", is_available=True, last_scanned_ms=1)
    repository.upsert_root(root)
    laptop = make_record(root.id, "/library/laptop.jpg", "a" * 64, 1, scene_tag="laptop")
    beach = make_record(root.id, "/library/beach.jpg", "b" * 64, 2, scene_tag="beach")
    repository.upsert_record(laptop)
    repository.upsert_record(beach)
    repository.put_embedding(
        EmbeddingRecord(
            sha256=laptop.sha256,
            model_version="clip-v1",
            dimensions=3,
            vector=(1.0, 0.0, 0.0),
        )
    )
    repository.put_embedding(
        EmbeddingRecord(
            sha256=beach.sha256,
            model_version="clip-v1",
            dimensions=3,
            vector=(0.9, 0.1, 0.0),
        )
    )
    return root, laptop, beach


def test_empty_query_returns_recent_browse(repository: SqliteSearchRepository) -> None:
    _, laptop, beach = seed(repository)
    page = HybridSearchService(repository).search("   ", GalleryFilters(), 10, 0)
    assert page.query == ""
    assert [hit.record.file_path for hit in page.hits] == [
        beach.file_path,
        laptop.file_path,
    ]
    assert {hit.matched_source for hit in page.hits} == {"recent_browse"}
    assert {hit.relevance_score for hit in page.hits} == {1.0}


def test_hybrid_search_marks_sources_and_normalizes(repository: SqliteSearchRepository) -> None:
    _, laptop, beach = seed(repository)
    embedder = FakeEmbedder({"laptop": (1.0, 0.0, 0.0)})
    page = HybridSearchService(repository, embedder).search(
        "laptop", GalleryFilters(), 10, 0
    )
    assert [hit.record.file_path for hit in page.hits] == [
        laptop.file_path,
        beach.file_path,
    ]
    assert page.hits[0].matched_source == "hybrid"
    assert page.hits[1].matched_source == "vector"
    assert page.hits[0].relevance_score == 1.0
    assert all(0.0 <= hit.relevance_score <= 1.0 for hit in page.hits)


def test_fts_only_search_without_embedder(repository: SqliteSearchRepository) -> None:
    _, laptop, _ = seed(repository)
    page = HybridSearchService(repository).search("laptop", GalleryFilters(), 10, 0)
    assert [hit.record.file_path for hit in page.hits] == [laptop.file_path]
    assert page.hits[0].matched_source == "fts5"


def test_embedding_failure_falls_back_to_fts(repository: SqliteSearchRepository) -> None:
    _, laptop, _ = seed(repository)
    embedder = FakeEmbedder({"laptop": (1.0, 0.0, 0.0)})
    embedder.fail = True
    page = HybridSearchService(repository, embedder).search(
        "laptop", GalleryFilters(), 10, 0
    )
    assert [hit.record.file_path for hit in page.hits] == [laptop.file_path]
    assert page.hits[0].matched_source == "fts5"


def test_duplicate_paths_appear_as_separate_hits(repository: SqliteSearchRepository) -> None:
    root, laptop, _ = seed(repository)
    duplicate = make_record(root.id, "/library/laptop-copy.jpg", laptop.sha256, 3)
    repository.upsert_record(duplicate)
    page = HybridSearchService(repository).search("laptop", GalleryFilters(), 10, 0)
    assert {hit.record.file_path for hit in page.hits} == {
        laptop.file_path,
        duplicate.file_path,
    }


def test_pagination_slices_fused_hits(repository: SqliteSearchRepository) -> None:
    seed(repository)
    service = HybridSearchService(repository)
    page = service.search("scene", GalleryFilters(), 1, 1)
    assert page.limit == 1
    assert page.offset == 1
    assert len(page.hits) == 1


def test_invalid_pagination_is_rejected(repository: SqliteSearchRepository) -> None:
    service = HybridSearchService(repository)
    with pytest.raises(ValueError):
        service.search("laptop", GalleryFilters(), 0, 0)
    with pytest.raises(ValueError):
        service.search("laptop", GalleryFilters(), 10, -1)
