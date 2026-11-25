from pathlib import Path
from typing import Protocol
from uuid import UUID

from src.contracts.models import (
    ColorBucket,
    ColorResult,
    EmbeddingRecord,
    GalleryFilters,
    IndexedImageRecord,
    LibraryRoot,
    Orientation,
    PickerOutcome,
    ResolutionClass,
    ScanReport,
    SearchHit,
    SearchPage,
    StoredPath,
    VectorHit,
    VisionAnalysisResult,
    VisionAnalysisSuccess,
)


class VisionIndexer(Protocol):
    @property
    def is_available(self) -> bool: ...

    @property
    def model_version(self) -> str: ...

    def analyze_image(self, image_path: Path) -> VisionAnalysisResult: ...


class ColorExtractor(Protocol):
    def extract_profile(self, image_path: Path) -> ColorResult: ...


class SemanticEmbedder(Protocol):
    @property
    def is_available(self) -> bool: ...

    @property
    def model_version(self) -> str: ...

    @property
    def dimensions(self) -> int: ...

    def embed_image(self, image_path: Path) -> tuple[float, ...]: ...

    def embed_query(self, query_text: str) -> tuple[float, ...]: ...


class FolderPicker(Protocol):
    async def pick(self, initial_dir: Path | None = None) -> PickerOutcome: ...


class SearchService(Protocol):
    def search(
        self, query: str, filters: GalleryFilters, limit: int, offset: int
    ) -> SearchPage: ...


class IndexingService(Protocol):
    def scan_root(self, root_path: Path) -> ScanReport: ...


class SearchRepository(Protocol):
    def upsert_root(self, root: LibraryRoot) -> None: ...

    def list_roots(self) -> list[LibraryRoot]: ...

    def set_root_availability(self, root_id: UUID, is_available: bool) -> None: ...

    def get_by_path(self, file_path: str) -> IndexedImageRecord | None: ...

    def get_by_id(self, image_id: UUID) -> IndexedImageRecord | None: ...

    def get_cached_analysis(
        self, sha256: str, vision_model_version: str
    ) -> VisionAnalysisSuccess | None: ...

    def put_cached_analysis(
        self, sha256: str, analysis: VisionAnalysisSuccess
    ) -> None: ...

    def get_embedding(
        self, sha256: str, embedding_model_version: str
    ) -> EmbeddingRecord | None: ...

    def put_embedding(self, record: EmbeddingRecord) -> None: ...

    def upsert_record(self, record: IndexedImageRecord) -> None: ...

    def rebuild_fts(self) -> None: ...

    def update_user_annotations(
        self, image_id: UUID, manual_tags: tuple[str, ...], is_favorite: bool
    ) -> IndexedImageRecord | None: ...

    def search_fts(
        self, query: str, filters: GalleryFilters, limit: int, offset: int
    ) -> list[SearchHit]: ...

    def search_vector(
        self,
        query_embedding: tuple[float, ...],
        embedding_model_version: str,
        filters: GalleryFilters,
        limit: int,
        offset: int,
    ) -> list[VectorHit]: ...

    def get_records_by_sha256_list(
        self, sha256_list: list[str], filters: GalleryFilters
    ) -> list[IndexedImageRecord]: ...

    def list_recent(
        self, filters: GalleryFilters, limit: int, offset: int
    ) -> list[IndexedImageRecord]: ...

    def list_records_for_root(self, root_id: UUID) -> list[StoredPath]: ...

    def list_records_missing_metadata(self) -> list[IndexedImageRecord]: ...

    def update_metadata(
        self,
        image_id: UUID,
        width: int,
        height: int,
        orientation: Orientation,
        resolution_class: ResolutionClass,
        color_bucket: ColorBucket,
    ) -> None: ...

    def delete_by_ids(self, ids: list[UUID]) -> int: ...

    def clear_records(self) -> None: ...

    def wipe_all(self) -> None: ...
