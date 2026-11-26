import os
import threading

import uvicorn

from src.app.collections import CollectionStore, ExportService, SmartAlbumStore
from src.app.deferred_embedder import DeferredEmbedder
from src.app.folder_open import open_folder, open_image, open_in_file_manager
from src.app.indexing import IndexingPipeline
from src.app.instance_lock import InstanceLock
from src.app.scan_runner import ScanRunner
from src.app.search import HybridSearchService
from src.app.server import AppServices, create_app
from src.color_extractor.extractor import PillowColorExtractor
from src.folder_scanner.picker import NativeFolderPicker
from src.model_store.paths import (
    app_data_dir,
    database_path,
    lock_path,
    models_dir,
    thumbnails_dir,
)
from src.model_store.provisioning import ModelProvisioner
from src.semantic_ranker.embedder import FastEmbedSemanticEmbedder
from src.sqlite_index.repository import SqliteSearchRepository
from src.thumbnails.cache import ThumbnailCache
from src.vision_mirage.adapter import MirageVisionIndexer

HOST = "127.0.0.1"
DEFAULT_PORT = 8000


def _port() -> int:
    raw = os.environ.get("MOODSIFT_PORT")
    if raw is None:
        return DEFAULT_PORT
    return int(raw)


def _allowed_hosts(port: int) -> frozenset[str]:
    return frozenset(
        {f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"}
    )


def build_services(repository: SqliteSearchRepository) -> tuple[AppServices, ModelProvisioner]:
    provisioner = ModelProvisioner(cache_dir=models_dir())
    embedder = DeferredEmbedder(
        ready=lambda: provisioner.status().state == "provisioned",
        factory=lambda: FastEmbedSemanticEmbedder(cache_dir=models_dir()),
    )
    pipeline = IndexingPipeline(
        repository=repository,
        color_extractor=PillowColorExtractor(),
        vision=MirageVisionIndexer(),
        embedder=embedder,
    )
    services = AppServices(
        repository=repository,
        search=HybridSearchService(repository, embedder),
        scan_runner=ScanRunner(pipeline),
        thumbnails=ThumbnailCache(thumbnails_dir()),
        provisioner=provisioner,
        picker=NativeFolderPicker(),
        open_parent=open_in_file_manager,
        open_image=open_image,
        open_folder=open_folder,
        collections=CollectionStore(repository),
        smart_albums=SmartAlbumStore(repository),
        export_service=ExportService(repository),
    )
    return services, provisioner


def main() -> int:
    app_data_dir().mkdir(parents=True, exist_ok=True)
    lock = InstanceLock(lock_path())
    if not lock.acquire():
        print("MoodSift is already running from this data directory.")
        return 1
    repository: SqliteSearchRepository | None = None
    try:
        repository = SqliteSearchRepository(database_path())
        services, provisioner = build_services(repository)
        port = _port()
        app = create_app(services, _allowed_hosts(port))
        threading.Thread(
            target=provisioner.ensure,
            name="moodsift-provisioning",
            daemon=True,
        ).start()
        print(f"MoodSift is running at http://{HOST}:{port}")
        uvicorn.run(
            app,
            host=HOST,
            port=port,
            access_log=False,
            log_level="warning",
        )
        return 0
    finally:
        if repository is not None:
            repository.close()
        lock.release()


if __name__ == "__main__":
    raise SystemExit(main())
