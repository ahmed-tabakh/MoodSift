from collections.abc import Iterator
from dataclasses import replace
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
from src.contracts.models import (
    CancelledPick,
    GalleryFilters,
    PickedFolder,
    PickerOutcome,
)
from src.model_store.provisioning import ModelProvisioner
from src.sqlite_index.repository import SqliteSearchRepository
from src.thumbnails.cache import ThumbnailCache


class FakePicker:
    def __init__(self, outcome: PickerOutcome) -> None:
        self._outcome = outcome

    async def pick(self, initial_dir: Path | None = None) -> PickerOutcome:
        return self._outcome


@pytest.fixture
def library(tmp_path: Path) -> Path:
    path = tmp_path / "library"
    path.mkdir()
    Image.new("RGB", (32, 32), (120, 20, 60)).save(path / "sample.png")
    return path


@pytest.fixture
def client(
    tmp_path: Path, library: Path
) -> Iterator[tuple[TestClient, SqliteSearchRepository, AppServices]]:
    repository = SqliteSearchRepository(tmp_path / "api.sqlite3")
    provisioner = ModelProvisioner(
        cache_dir=tmp_path / "models", models=("model-a",), loader=lambda path: None
    )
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
        provisioner=provisioner,
        picker=FakePicker(PickedFolder(path=tmp_path / "picked")),
        open_parent=lambda path: True,
        open_image=lambda path: True,
        open_folder=lambda path: True,
        collections=CollectionStore(repository),
        smart_albums=SmartAlbumStore(repository),
        export_service=ExportService(repository),
    )
    app = create_app(services, frozenset({"testserver"}))
    with TestClient(app) as test_client:
        yield test_client, repository, services
    repository.close()


def scan(client: TestClient, library: Path) -> None:
    response = client.post("/api/roots/scan", json={"path": str(library)})
    assert response.status_code == 200


def test_health_and_security_headers(
    client: tuple[TestClient, SqliteSearchRepository, AppServices]
) -> None:
    test_client, _, _ = client
    response = test_client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    csp = response.headers["content-security-policy"]
    assert "default-src 'self'" in csp
    assert "frame-ancestors 'none'" in csp
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["referrer-policy"] == "no-referrer"
    cookie = response.headers["set-cookie"]
    assert "moodsift_session=" in cookie
    assert "HttpOnly" in cookie
    assert "SameSite=strict" in cookie


def test_rejects_foreign_host(
    client: tuple[TestClient, SqliteSearchRepository, AppServices]
) -> None:
    test_client, _, _ = client
    response = test_client.get("/api/health", headers={"host": "evil.example"})
    assert response.status_code == 400


def test_rejects_foreign_origin(
    client: tuple[TestClient, SqliteSearchRepository, AppServices]
) -> None:
    test_client, _, _ = client
    response = test_client.post(
        "/api/roots/scan",
        json={"path": "/tmp"},
        headers={"origin": "http://evil.example"},
    )
    assert response.status_code == 403


def test_rejects_cross_site_fetch(
    client: tuple[TestClient, SqliteSearchRepository, AppServices]
) -> None:
    test_client, _, _ = client
    response = test_client.post(
        "/api/roots/scan",
        json={"path": "/tmp"},
        headers={"sec-fetch-site": "cross-site"},
    )
    assert response.status_code == 403


def test_scan_and_search_flow(
    client: tuple[TestClient, SqliteSearchRepository, AppServices], library: Path
) -> None:
    test_client, _, services = client
    scan(test_client, library)
    status = services.scan_runner.wait(timeout=30.0)
    assert status.state == "completed"
    assert status.indexed == 1

    response = test_client.get("/api/search")
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["hits"]) == 1
    assert payload["hits"][0]["matched_source"] == "recent_browse"

    roots = test_client.get("/api/roots").json()
    assert len(roots) == 1
    assert roots[0]["root_path"] == str(library.resolve())


def test_invalid_scan_path(
    client: tuple[TestClient, SqliteSearchRepository, AppServices], tmp_path: Path
) -> None:
    test_client, _, _ = client
    response = test_client.post(
        "/api/roots/scan", json={"path": str(tmp_path / "missing")}
    )
    assert response.status_code == 400


def test_thumbnail_is_cached_by_sha_and_size(
    client: tuple[TestClient, SqliteSearchRepository, AppServices], library: Path
) -> None:
    test_client, repository, services = client
    scan(test_client, library)
    services.scan_runner.wait(timeout=30.0)
    record = repository.list_recent(GalleryFilters(), 1, 0)[0]

    response = test_client.get(f"/api/images/{record.id}/thumbnail?size=128")
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/jpeg"
    cached = services.thumbnails.path_for(record.sha256, 128)
    assert cached.is_file()

    missing = test_client.get(
        "/api/images/00000000-0000-0000-0000-000000000000/thumbnail"
    )
    assert missing.status_code == 404


def test_annotations_update_and_unknown_image(
    client: tuple[TestClient, SqliteSearchRepository, AppServices], library: Path
) -> None:
    test_client, repository, services = client
    scan(test_client, library)
    services.scan_runner.wait(timeout=30.0)
    record = repository.list_recent(GalleryFilters(), 1, 0)[0]

    response = test_client.post(
        f"/api/images/{record.id}/annotations",
        json={"manual_tags": ["sunset"], "is_favorite": True},
    )
    assert response.status_code == 200
    assert response.json()["manual_tags"] == ["sunset"]
    assert response.json()["is_favorite"] is True

    unknown = test_client.post(
        "/api/images/00000000-0000-0000-0000-000000000000/annotations",
        json={"manual_tags": [], "is_favorite": False},
    )
    assert unknown.status_code == 404


def test_open_folder(
    client: tuple[TestClient, SqliteSearchRepository, AppServices], library: Path
) -> None:
    test_client, repository, services = client
    scan(test_client, library)
    services.scan_runner.wait(timeout=30.0)
    record = repository.list_recent(GalleryFilters(), 1, 0)[0]
    response = test_client.post(f"/api/images/{record.id}/open-folder")
    assert response.json() == {"opened": True}


def test_clear_requires_confirmation_and_removes_thumbnails(
    client: tuple[TestClient, SqliteSearchRepository, AppServices], library: Path
) -> None:
    test_client, repository, services = client
    scan(test_client, library)
    services.scan_runner.wait(timeout=30.0)
    record = repository.list_recent(GalleryFilters(), 1, 0)[0]
    assert test_client.get(f"/api/images/{record.id}/thumbnail").status_code == 200

    assert test_client.post("/api/clear", json={}).status_code == 422
    response = test_client.post("/api/clear", json={"confirm": True})
    assert response.status_code == 200
    assert response.json() == {"records_cleared": True, "thumbnails_removed": 1}
    assert repository.list_recent(GalleryFilters(), 10, 0) == []


def test_provisioning_and_picker_endpoints(
    client: tuple[TestClient, SqliteSearchRepository, AppServices], tmp_path: Path
) -> None:
    test_client, _, _ = client
    provisioning = test_client.get("/api/provisioning")
    assert provisioning.status_code == 200
    assert provisioning.json()["state"] == "missing"

    picked = test_client.post("/api/folders/pick")
    assert picked.json() == {"status": "picked", "path": str(tmp_path / "picked")}


def test_picker_cancelled_and_unavailable_outcomes(
    client: tuple[TestClient, SqliteSearchRepository, AppServices],
) -> None:
    test_client, _, services = client
    cancelled_app = create_app(
        replace(services, picker=FakePicker(CancelledPick())),
        frozenset({"testserver"}),
    )
    with TestClient(cancelled_app) as cancelled_client:
        assert cancelled_client.post("/api/folders/pick").json() == {
            "status": "cancelled"
        }
    unavailable_app = create_app(
        replace(services, picker=None), frozenset({"testserver"})
    )
    with TestClient(unavailable_app) as unavailable_client:
        assert unavailable_client.post("/api/folders/pick").json() == {
            "status": "unavailable",
            "reason": "NO_DIALOG_TOOL",
        }


def test_docs_are_disabled(
    client: tuple[TestClient, SqliteSearchRepository, AppServices]
) -> None:
    test_client, _, _ = client
    assert test_client.get("/docs").status_code == 404
    assert test_client.get("/openapi.json").status_code == 404


def test_static_gallery_bundle_is_served(
    client: tuple[TestClient, SqliteSearchRepository, AppServices]
) -> None:
    test_client, _, _ = client
    index = test_client.get("/")
    assert index.status_code == 200
    assert "/static/app.js" in index.text
    assert "/static/app.css" in index.text
    script = test_client.get("/static/app.js")
    assert script.status_code == 200
    assert "javascript" in script.headers["content-type"]


def test_served_css_contains_card_body_styles(
    client: tuple[TestClient, SqliteSearchRepository, AppServices]
) -> None:
    test_client, _, _ = client
    css = test_client.get("/static/app.css")
    assert css.status_code == 200
    css_text = css.text
    assert ".card-body" in css_text
    assert "display:flex" in css_text
    assert "flex-direction:column" in css_text
    assert ".card-title" in css_text
    assert "text-overflow:ellipsis" in css_text.replace(" ", "")
    assert ".favorite" in css_text
    assert ".card-facts" in css_text
    assert ".chip-row" in css_text
    assert ".tag-add-button" in css_text


def test_served_js_contains_gallery_view_card_body_logic(
    client: tuple[TestClient, SqliteSearchRepository, AppServices]
) -> None:
    test_client, _, _ = client
    js = test_client.get("/static/app.js")
    assert js.status_code == 200
    js_text = js.text
    assert "card-body" in js_text
    assert "card-heading" in js_text
    assert "card-title" in js_text
    assert "card-facts" in js_text
    assert "chip-row" in js_text
    assert "tag-add-button" in js_text
    assert "dblclick" in js_text
    assert "showTagInput" in js_text


def test_served_css_contains_collapsible_sidebar_styles(
    client: tuple[TestClient, SqliteSearchRepository, AppServices]
) -> None:
    test_client, _, _ = client
    css = test_client.get("/static/app.css")
    assert css.status_code == 200
    css_text = css.text
    assert ".sidebar-inner" in css_text
    assert ".sidebar-collapse-btn" in css_text
    assert ".sidebar-expand-btn" in css_text
    assert ".search-row" in css_text
    assert "sidebar-collapsed" in css_text


def test_served_js_contains_collapsible_sidebar_logic(
    client: tuple[TestClient, SqliteSearchRepository, AppServices]
) -> None:
    test_client, _, _ = client
    js = test_client.get("/static/app.js")
    assert js.status_code == 200
    js_text = js.text
    assert "moodsift.sidebarCollapsed" in js_text
    assert "sidebar-inner" in js_text
    assert "sidebar-collapsed" in js_text
    assert "sidebar-expand-btn" in js_text


def test_open_image_endpoint(
    client: tuple[TestClient, SqliteSearchRepository, AppServices], library: Path
) -> None:
    test_client, repository, services = client
    scan(test_client, library)
    services.scan_runner.wait(timeout=30.0)
    record = repository.list_recent(GalleryFilters(), 1, 0)[0]

    response = test_client.post(f"/api/images/{record.id}/open")
    assert response.status_code == 200
    assert response.json() == {"opened": True}

    missing = test_client.post("/api/images/00000000-0000-0000-0000-000000000000/open")
    assert missing.status_code == 404


def test_open_root_endpoint(
    client: tuple[TestClient, SqliteSearchRepository, AppServices], library: Path
) -> None:
    test_client, repository, services = client
    scan(test_client, library)
    services.scan_runner.wait(timeout=30.0)
    roots = test_client.get("/api/roots").json()
    assert len(roots) == 1
    root_id = roots[0]["id"]

    response = test_client.post(f"/api/roots/{root_id}/open")
    assert response.status_code == 200
    assert response.json() == {"opened": True}

    missing = test_client.post("/api/roots/00000000-0000-0000-0000-000000000000/open")
    assert missing.status_code == 404


def test_search_root_id_filter(
    client: tuple[TestClient, SqliteSearchRepository, AppServices], library: Path
) -> None:
    test_client, repository, services = client
    scan(test_client, library)
    services.scan_runner.wait(timeout=30.0)
    roots = test_client.get("/api/roots").json()
    root_id = roots[0]["id"]

    all_resp = test_client.get("/api/search")
    assert all_resp.status_code == 200
    all_hits = all_resp.json()["hits"]
    assert len(all_hits) == 1

    filtered = test_client.get(f"/api/search?root_id={root_id}")
    assert filtered.status_code == 200
    filtered_hits = filtered.json()["hits"]
    assert len(filtered_hits) == 1

    fake_root = "00000000-0000-0000-0000-000000000000"
    empty = test_client.get(f"/api/search?root_id={fake_root}")
    assert empty.status_code == 200
    assert empty.json()["hits"] == []


def test_library_root_includes_image_count(
    client: tuple[TestClient, SqliteSearchRepository, AppServices], library: Path
) -> None:
    test_client, repository, services = client
    roots_before = test_client.get("/api/roots").json()
    assert all(r["image_count"] == 0 for r in roots_before)

    scan(test_client, library)
    services.scan_runner.wait(timeout=30.0)

    roots_after = test_client.get("/api/roots").json()
    assert len(roots_after) == 1
    assert roots_after[0]["image_count"] == 1


def test_delete_root_endpoint(
    client: tuple[TestClient, SqliteSearchRepository, AppServices], library: Path
) -> None:
    test_client, repository, services = client
    scan(test_client, library)
    services.scan_runner.wait(timeout=30.0)
    roots = test_client.get("/api/roots").json()
    assert len(roots) == 1
    root_id = roots[0]["id"]

    response = test_client.delete(f"/api/roots/{root_id}")
    assert response.status_code == 200
    assert response.json() == {"deleted": True}

    roots_after = test_client.get("/api/roots").json()
    assert len(roots_after) == 0

    records = repository.list_recent(GalleryFilters(), 10, 0)
    assert records == []


def test_delete_root_nonexistent(
    client: tuple[TestClient, SqliteSearchRepository, AppServices]
) -> None:
    test_client, _, _ = client
    fake_id = "00000000-0000-0000-0000-000000000000"
    response = test_client.delete(f"/api/roots/{fake_id}")
    assert response.status_code == 200
    assert response.json() == {"deleted": False}


def test_delete_root_preserves_other_roots(
    client: tuple[TestClient, SqliteSearchRepository, AppServices], tmp_path: Path
) -> None:
    test_client, repository, services = client
    lib1 = tmp_path / "lib1"
    lib2 = tmp_path / "lib2"
    lib1.mkdir()
    lib2.mkdir()
    from PIL import Image
    Image.new("RGB", (32, 32), (120, 20, 60)).save(lib1 / "a.png")
    Image.new("RGB", (32, 32), (20, 120, 60)).save(lib2 / "b.png")

    scan(test_client, lib1)
    services.scan_runner.wait(timeout=30.0)
    scan(test_client, lib2)
    services.scan_runner.wait(timeout=30.0)

    roots = test_client.get("/api/roots").json()
    assert len(roots) == 2
    root1_id = roots[0]["id"]
    root2_id = roots[1]["id"]

    response = test_client.delete(f"/api/roots/{root1_id}")
    assert response.status_code == 200
    assert response.json() == {"deleted": True}

    roots_after = test_client.get("/api/roots").json()
    assert len(roots_after) == 1
    assert roots_after[0]["id"] == root2_id

    records = repository.list_recent(GalleryFilters(), 10, 0)
    assert len(records) == 1
    assert str(records[0].root_id) == root2_id
