from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from src.app.collections import CollectionStore, ExportService, SmartAlbumStore
from src.app.indexing import IndexingPipeline
from src.app.scan_runner import ScanRunner
from src.app.search import HybridSearchService
from src.app.server import AppServices, create_app
from src.color_extractor.extractor import PillowColorExtractor
from src.contracts.models import GalleryFilters
from src.folder_scanner.scanner import sha256_file
from src.model_store.provisioning import ModelProvisioner
from src.sqlite_index.repository import SqliteSearchRepository
from src.thumbnails.cache import ThumbnailCache


def snapshot(root: Path) -> dict[str, tuple[int, str]]:
    return {
        str(path.relative_to(root)): (path.stat().st_mtime_ns, sha256_file(path))
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


@pytest.fixture
def client(
    tmp_path: Path,
) -> Iterator[tuple[TestClient, SqliteSearchRepository, Path, AppServices]]:
    library = tmp_path / "library"
    library.mkdir()
    Image.new("RGB", (48, 48), (200, 120, 40)).save(library / "warm.png")
    Image.new("RGB", (48, 48), (40, 80, 200)).save(library / "cool.png")
    (library / "notes.txt").write_text("keep me", encoding="utf-8")
    (library / "incoming.png.part").write_bytes(b"partial")

    repository = SqliteSearchRepository(tmp_path / "readonly.sqlite3")
    pipeline = IndexingPipeline(
        repository=repository,
        color_extractor=PillowColorExtractor(),
        vision=None,
        embedder=None,
    )
    services = AppServices(
        repository=repository,
        search=HybridSearchService(repository),
        scan_runner=ScanRunner(pipeline),
        thumbnails=ThumbnailCache(tmp_path / "thumbnails"),
        provisioner=ModelProvisioner(
            cache_dir=tmp_path / "models", models=("model-a",), loader=lambda path: None
        ),
        picker=None,
        open_parent=lambda path: True,
        open_image=lambda path: True,
        open_folder=lambda path: True,
        collections=CollectionStore(repository),
        smart_albums=SmartAlbumStore(repository),
        export_service=ExportService(repository),
    )
    app = create_app(services, frozenset({"testserver"}))
    with TestClient(app) as test_client:
        yield test_client, repository, library, services
    repository.close()


def test_indexing_search_and_thumbnails_never_modify_library(
    client: tuple[TestClient, SqliteSearchRepository, Path, AppServices],
) -> None:
    test_client, repository, library, services = client
    before = snapshot(library)

    response = test_client.post("/api/roots/scan", json={"path": str(library)})
    assert response.status_code == 200
    assert services.scan_runner.wait(timeout=30.0).state == "completed"
    records = repository.list_recent(GalleryFilters(), 10, 0)
    assert len(records) == 2

    assert test_client.get("/api/search?q=warm").status_code == 200
    for record in records:
        assert test_client.get(f"/api/images/{record.id}/thumbnail").status_code == 200
        assert (
            test_client.post(
                f"/api/images/{record.id}/annotations",
                json={"manual_tags": ["audit"], "is_favorite": True},
            ).status_code
            == 200
        )

    assert snapshot(library) == before


def test_partial_and_text_files_are_not_indexed(
    client: tuple[TestClient, SqliteSearchRepository, Path, AppServices],
) -> None:
    test_client, repository, library, services = client
    test_client.post("/api/roots/scan", json={"path": str(library)})
    assert services.scan_runner.wait(timeout=30.0).state == "completed"
    paths = {record.file_path for record in repository.list_recent(GalleryFilters(), 10, 0)}
    assert paths == {str(library / "warm.png"), str(library / "cool.png")}
