from collections.abc import Iterator
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from src.contracts.models import (
    BBox,
    BrightnessLevel,
    ColorBucket,
    ColorProfile,
    DetectedObject,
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


def make_record(
    root_id: UUID,
    file_path: str,
    sha256: str,
    brightness: BrightnessLevel = BrightnessLevel.DARK,
    indexed_at_ms: int = 1,
) -> IndexedImageRecord:
    palette = (
        ("#f0f0f0", "#ffffff")
        if brightness == BrightnessLevel.BRIGHT
        else ("#101010", "#202020")
    )
    color = ColorProfile(
        dominant_hex=palette[0],
        palette_hex=palette,
        brightness=brightness,
        temperature=TemperatureLevel.COOL,
        saturation=SaturationLevel.MUTED,
    )
    analysis = VisionAnalysisSuccess(
        reasoning="a laptop on a desk",
        objects=(
            DetectedObject(
                label="laptop",
                score=0.9,
                bbox=BBox(x1=0.0, y1=0.0, x2=100.0, y2=100.0),
            ),
        ),
        scene_tags=(SceneTag(tag="office", score=0.8),),
        model_version="test-v1",
    )
    return IndexedImageRecord(
        id=uuid4(),
        root_id=root_id,
        sha256=sha256,
        file_path=file_path,
        width=100,
        height=100,
        orientation=Orientation.SQUARE,
        resolution_class=ResolutionClass.BELOW_1080P,
        color_bucket=ColorBucket.UNKNOWN,
        file_size_bytes=1000,
        file_mtime_ms=1,
        color=color,
        analysis=analysis,
        metadata_tags=(SceneTag(tag="desk", score=1.0),),
        indexed_at_ms=indexed_at_ms,
    )


@pytest.fixture
def repository(tmp_path: Path) -> Iterator[SqliteSearchRepository]:
    repo = SqliteSearchRepository(tmp_path / "moodsift.sqlite3")
    yield repo
    repo.close()


def test_root_and_record_roundtrip(repository: SqliteSearchRepository) -> None:
    root = LibraryRoot(
        id=uuid4(),
        root_path="/library",
        is_available=True,
        last_scanned_ms=1,
    )
    repository.upsert_root(root)
    assert repository.list_roots() == [root]

    record = make_record(root.id, "/library/desk.jpg", "a" * 64)
    repository.upsert_record(record)
    assert repository.get_by_path("/library/desk.jpg") == record
    assert repository.get_by_id(record.id) == record


def test_fts_search_and_color_filters(repository: SqliteSearchRepository) -> None:
    root = LibraryRoot(id=uuid4(), root_path="/library", is_available=True, last_scanned_ms=1)
    repository.upsert_root(root)
    record = make_record(root.id, "/library/desk.jpg", "a" * 64)
    repository.upsert_record(record)

    hits = repository.search_fts("laptop", GalleryFilters(), 10, 0)
    assert len(hits) == 1
    assert hits[0].record == record
    assert hits[0].relevance_score == 1.0
    assert repository.search_fts("office", GalleryFilters(), 10, 0)[0].record == record
    assert repository.search_fts("desk", GalleryFilters(), 10, 0)[0].record == record
    bright = GalleryFilters(brightness=BrightnessLevel.BRIGHT)
    dark = GalleryFilters(brightness=BrightnessLevel.DARK)
    assert repository.search_fts("laptop", bright, 10, 0) == []
    assert len(repository.search_fts("laptop", dark, 10, 0)) == 1


def test_annotations_refresh_fts(repository: SqliteSearchRepository) -> None:
    root = LibraryRoot(id=uuid4(), root_path="/library", is_available=True, last_scanned_ms=1)
    repository.upsert_root(root)
    record = make_record(root.id, "/library/desk.jpg", "a" * 64)
    repository.upsert_record(record)

    updated = repository.update_user_annotations(record.id, ("vacation",), True)
    assert updated is not None
    assert updated.manual_tags == ("vacation",)
    assert updated.is_favorite is True
    assert len(repository.search_fts("vacation", GalleryFilters(), 10, 0)) == 1
    assert len(repository.search_fts("laptop", GalleryFilters(favorites_only=True), 10, 0)) == 1


def test_analysis_cache_is_versioned(repository: SqliteSearchRepository) -> None:
    root = LibraryRoot(id=uuid4(), root_path="/library", is_available=True, last_scanned_ms=1)
    repository.upsert_root(root)
    record = make_record(root.id, "/library/desk.jpg", "a" * 64)
    analysis = record.analysis
    assert isinstance(analysis, VisionAnalysisSuccess)

    repository.put_cached_analysis(record.sha256, analysis)
    assert repository.get_cached_analysis(record.sha256, "test-v1") == analysis
    assert repository.get_cached_analysis(record.sha256, "other-v1") is None


def test_embedding_roundtrip(repository: SqliteSearchRepository) -> None:
    embedding = EmbeddingRecord(
        sha256="a" * 64,
        model_version="clip-v1",
        dimensions=3,
        vector=(1.0, 0.0, 0.0),
    )
    repository.put_embedding(embedding)
    assert repository.get_embedding("a" * 64, "clip-v1") == embedding


def test_vector_search_filters_before_top_k(repository: SqliteSearchRepository) -> None:
    root = LibraryRoot(id=uuid4(), root_path="/library", is_available=True, last_scanned_ms=1)
    repository.upsert_root(root)
    dark = make_record(root.id, "/library/dark.jpg", "a" * 64, BrightnessLevel.DARK)
    bright = make_record(root.id, "/library/bright.jpg", "b" * 64, BrightnessLevel.BRIGHT)
    repository.upsert_record(dark)
    repository.upsert_record(bright)
    repository.put_embedding(
        EmbeddingRecord(
            sha256=dark.sha256,
            model_version="clip-v1",
            dimensions=3,
            vector=(1.0, 0.0, 0.0),
        )
    )
    repository.put_embedding(
        EmbeddingRecord(
            sha256=bright.sha256,
            model_version="clip-v1",
            dimensions=3,
            vector=(0.0, 1.0, 0.0),
        )
    )

    all_hits = repository.search_vector(
        (1.0, 0.0, 0.0), "clip-v1", GalleryFilters(), 10, 0
    )
    assert [hit.sha256 for hit in all_hits] == [dark.sha256, bright.sha256]

    filtered = repository.search_vector(
        (1.0, 0.0, 0.0),
        "clip-v1",
        GalleryFilters(brightness=BrightnessLevel.BRIGHT),
        10,
        0,
    )
    assert [hit.sha256 for hit in filtered] == [bright.sha256]


def test_duplicate_paths_share_sha_without_losing_records(
    repository: SqliteSearchRepository,
) -> None:
    root = LibraryRoot(id=uuid4(), root_path="/library", is_available=True, last_scanned_ms=1)
    repository.upsert_root(root)
    original = make_record(root.id, "/library/one.jpg", "a" * 64)
    duplicate = make_record(root.id, "/library/two.jpg", "a" * 64)
    repository.upsert_record(original)
    repository.upsert_record(duplicate)

    records = repository.get_records_by_sha256_list(["a" * 64], GalleryFilters())
    assert {record.file_path for record in records} == {"/library/one.jpg", "/library/two.jpg"}


def test_clear_records_preserves_roots(repository: SqliteSearchRepository) -> None:
    root = LibraryRoot(id=uuid4(), root_path="/library", is_available=True, last_scanned_ms=1)
    repository.upsert_root(root)
    record = make_record(root.id, "/library/desk.jpg", "a" * 64)
    repository.upsert_record(record)
    repository.put_embedding(
        EmbeddingRecord(
            sha256=record.sha256,
            model_version="clip-v1",
            dimensions=3,
            vector=(1.0, 0.0, 0.0),
        )
    )

    repository.clear_records()

    assert repository.list_roots() == [root]
    assert repository.get_by_path(record.file_path) is None
    assert repository.get_embedding(record.sha256, "clip-v1") is None


def test_wipe_all_removes_roots(repository: SqliteSearchRepository) -> None:
    root = LibraryRoot(id=uuid4(), root_path="/library", is_available=True, last_scanned_ms=1)
    repository.upsert_root(root)
    repository.wipe_all()
    assert repository.list_roots() == []


def test_fts_injection_is_treated_as_text(repository: SqliteSearchRepository) -> None:
    root = LibraryRoot(id=uuid4(), root_path="/library", is_available=True, last_scanned_ms=1)
    repository.upsert_root(root)
    repository.upsert_record(make_record(root.id, "/library/desk.jpg", "a" * 64))
    assert repository.search_fts('"OR 1=1*', GalleryFilters(), 10, 0) == []
    assert repository.search_fts('"""', GalleryFilters(), 10, 0) == []


def test_delete_by_ids_removes_fts(repository: SqliteSearchRepository) -> None:
    root = LibraryRoot(id=uuid4(), root_path="/library", is_available=True, last_scanned_ms=1)
    repository.upsert_root(root)
    record = make_record(root.id, "/library/desk.jpg", "a" * 64)
    repository.upsert_record(record)
    assert repository.delete_by_ids([record.id]) == 1
    assert repository.get_by_id(record.id) is None
    assert repository.search_fts("laptop", GalleryFilters(), 10, 0) == []


def test_list_recent_orders_by_index(repository: SqliteSearchRepository) -> None:
    root = LibraryRoot(id=uuid4(), root_path="/library", is_available=True, last_scanned_ms=1)
    repository.upsert_root(root)
    first = make_record(root.id, "/library/first.jpg", "a" * 64, indexed_at_ms=1)
    second = make_record(root.id, "/library/second.jpg", "b" * 64, indexed_at_ms=2)
    repository.upsert_record(first)
    repository.upsert_record(second)
    recent = repository.list_recent(GalleryFilters(), 10, 0)
    assert [record.indexed_at_ms for record in recent] == [2, 1]


def test_list_roots_includes_image_count(repository: SqliteSearchRepository) -> None:
    root1 = LibraryRoot(id=uuid4(), root_path="/library1", is_available=True, last_scanned_ms=1)
    root2 = LibraryRoot(id=uuid4(), root_path="/library2", is_available=True, last_scanned_ms=2)
    repository.upsert_root(root1)
    repository.upsert_root(root2)

    roots = repository.list_roots()
    assert len(roots) == 2
    assert all(r.image_count == 0 for r in roots)

    record1 = make_record(root1.id, "/library1/one.jpg", "a" * 64)
    record2 = make_record(root1.id, "/library1/two.jpg", "b" * 64)
    record3 = make_record(root2.id, "/library2/three.jpg", "c" * 64)
    repository.upsert_record(record1)
    repository.upsert_record(record2)
    repository.upsert_record(record3)

    roots = repository.list_roots()
    counts = {r.root_path: r.image_count for r in roots}
    assert counts["/library1"] == 2
    assert counts["/library2"] == 1


def test_search_fts_root_id_filter(repository: SqliteSearchRepository) -> None:
    root1 = LibraryRoot(id=uuid4(), root_path="/library1", is_available=True, last_scanned_ms=1)
    root2 = LibraryRoot(id=uuid4(), root_path="/library2", is_available=True, last_scanned_ms=2)
    repository.upsert_root(root1)
    repository.upsert_root(root2)

    record1 = make_record(root1.id, "/library1/one.jpg", "a" * 64)
    record2 = make_record(root1.id, "/library1/two.jpg", "b" * 64)
    record3 = make_record(root2.id, "/library2/three.jpg", "c" * 64)
    repository.upsert_record(record1)
    repository.upsert_record(record2)
    repository.upsert_record(record3)

    all_hits = repository.search_fts("laptop", GalleryFilters(), 10, 0)
    assert len(all_hits) == 3

    filtered = repository.search_fts("laptop", GalleryFilters(root_id=root1.id), 10, 0)
    assert len(filtered) == 2
    assert all(h.record.root_id == root1.id for h in filtered)

    fake_root = uuid4()
    empty = repository.search_fts("laptop", GalleryFilters(root_id=fake_root), 10, 0)
    assert empty == []


def test_list_recent_root_id_filter(repository: SqliteSearchRepository) -> None:
    root1 = LibraryRoot(id=uuid4(), root_path="/library1", is_available=True, last_scanned_ms=1)
    root2 = LibraryRoot(id=uuid4(), root_path="/library2", is_available=True, last_scanned_ms=2)
    repository.upsert_root(root1)
    repository.upsert_root(root2)

    record1 = make_record(root1.id, "/library1/one.jpg", "a" * 64, indexed_at_ms=1)
    record2 = make_record(root1.id, "/library1/two.jpg", "b" * 64, indexed_at_ms=2)
    record3 = make_record(root2.id, "/library2/three.jpg", "c" * 64, indexed_at_ms=3)
    repository.upsert_record(record1)
    repository.upsert_record(record2)
    repository.upsert_record(record3)

    all_recent = repository.list_recent(GalleryFilters(), 10, 0)
    assert len(all_recent) == 3

    filtered = repository.list_recent(GalleryFilters(root_id=root1.id), 10, 0)
    assert len(filtered) == 2
    assert all(r.root_id == root1.id for r in filtered)


def test_get_records_by_sha256_list_root_id_filter(repository: SqliteSearchRepository) -> None:
    root1 = LibraryRoot(id=uuid4(), root_path="/library1", is_available=True, last_scanned_ms=1)
    root2 = LibraryRoot(id=uuid4(), root_path="/library2", is_available=True, last_scanned_ms=2)
    repository.upsert_root(root1)
    repository.upsert_root(root2)

    record1 = make_record(root1.id, "/library1/one.jpg", "a" * 64)
    record2 = make_record(root2.id, "/library2/two.jpg", "b" * 64)
    repository.upsert_record(record1)
    repository.upsert_record(record2)

    all_records = repository.get_records_by_sha256_list(["a" * 64, "b" * 64], GalleryFilters())
    assert len(all_records) == 2

    filtered = repository.get_records_by_sha256_list(
        ["a" * 64, "b" * 64], GalleryFilters(root_id=root1.id)
    )
    assert len(filtered) == 1
    assert filtered[0].file_path == "/library1/one.jpg"


def test_delete_root_removes_root_and_records(repository: SqliteSearchRepository) -> None:
    root = LibraryRoot(id=uuid4(), root_path="/library", is_available=True, last_scanned_ms=1)
    repository.upsert_root(root)
    record = make_record(root.id, "/library/one.jpg", "a" * 64)
    repository.upsert_record(record)
    assert repository.get_by_id(record.id) is not None
    roots = repository.list_roots()
    assert len(roots) == 1
    assert roots[0].id == root.id
    assert roots[0].root_path == root.root_path

    deleted = repository.delete_root(root.id)
    assert deleted is True
    assert repository.list_roots() == []
    assert repository.get_by_id(record.id) is None


def test_delete_root_nonexistent_returns_false(repository: SqliteSearchRepository) -> None:
    fake_id = uuid4()
    deleted = repository.delete_root(fake_id)
    assert deleted is False


def test_delete_root_preserves_other_roots(repository: SqliteSearchRepository) -> None:
    root1 = LibraryRoot(id=uuid4(), root_path="/library1", is_available=True, last_scanned_ms=1)
    root2 = LibraryRoot(id=uuid4(), root_path="/library2", is_available=True, last_scanned_ms=2)
    repository.upsert_root(root1)
    repository.upsert_root(root2)
    record1 = make_record(root1.id, "/library1/one.jpg", "a" * 64)
    record2 = make_record(root2.id, "/library2/two.jpg", "b" * 64)
    repository.upsert_record(record1)
    repository.upsert_record(record2)

    deleted = repository.delete_root(root1.id)
    assert deleted is True
    roots = repository.list_roots()
    assert len(roots) == 1
    assert roots[0].id == root2.id
    assert repository.get_by_id(record1.id) is None
    assert repository.get_by_id(record2.id) is not None
