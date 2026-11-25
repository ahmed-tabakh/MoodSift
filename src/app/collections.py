from collections.abc import Callable
from pathlib import Path
from uuid import UUID

from src.contracts.models import (
    Collection,
    ExportReport,
    ExportStatus,
    GalleryFilters,
    SmartAlbum,
)
from src.contracts.ports import SearchRepository


class CollectionStore:
    def __init__(self, repository: SearchRepository) -> None:
        self._repository = repository

    def create_collection(self, name: str, sha256_list: list[str]) -> Collection:
        return self._repository.create_collection(name, sha256_list)

    def list_collections(self) -> list[Collection]:
        return self._repository.list_collections()

    def get_collection(self, collection_id: UUID) -> Collection | None:
        return self._repository.get_collection(collection_id)

    def rename_collection(self, collection_id: UUID, name: str) -> Collection | None:
        return self._repository.rename_collection(collection_id, name)

    def delete_collection(self, collection_id: UUID) -> bool:
        return self._repository.delete_collection(collection_id)

    def add_to_collection(self, collection_id: UUID, sha256: str) -> bool:
        return self._repository.add_to_collection(collection_id, sha256)

    def remove_from_collection(self, collection_id: UUID, sha256: str) -> bool:
        return self._repository.remove_from_collection(collection_id, sha256)

    def collection_items(self, collection_id: UUID) -> list[str]:
        return self._repository.collection_items(collection_id)


class SmartAlbumStore:
    def __init__(self, repository: SearchRepository) -> None:
        self._repository = repository

    def create_smart_album(self, name: str, filters_json: str) -> SmartAlbum:
        return self._repository.create_smart_album(name, filters_json)

    def list_smart_albums(self) -> list[SmartAlbum]:
        return self._repository.list_smart_albums()

    def get_smart_album(self, album_id: UUID) -> SmartAlbum | None:
        return self._repository.get_smart_album(album_id)

    def rename_smart_album(self, album_id: UUID, name: str) -> SmartAlbum | None:
        return self._repository.rename_smart_album(album_id, name)

    def delete_smart_album(self, album_id: UUID) -> bool:
        return self._repository.delete_smart_album(album_id)

    def items_for_smart_album(self, album_id: UUID) -> list[str]:
        return self._repository.items_for_smart_album(album_id)


class ExportService:
    def __init__(
        self,
        repository: SearchRepository,
        progress: Callable[[int, int], None] | None = None,
        should_cancel: Callable[[], bool] | None = None,
    ) -> None:
        self._repository = repository
        self._progress = progress
        self._should_cancel = should_cancel or (lambda: False)

    def _sanitize_filename(self, name: str) -> str:
        invalid = r'<>:"/\|?*'
        for ch in invalid:
            name = name.replace(ch, "_")
        return name

    def _unique_target(self, target_dir: Path, filename: str) -> Path:
        base = Path(filename).stem
        ext = Path(filename).suffix
        candidate = target_dir / filename
        counter = 1
        while candidate.exists():
            candidate = target_dir / f"{base} ({counter}){ext}"
            counter += 1
        return candidate

    def export_sha256_list(
        self, sha256_list: list[str], target_dir: Path, roots: list[str]
    ) -> ExportReport:
        target_dir.mkdir(parents=True, exist_ok=True)
        root_paths = [Path(r).resolve() for r in roots]

        total = len(sha256_list)
        copied = 0
        skipped = 0
        errors: dict[str, str] = {}

        for index, sha256 in enumerate(sha256_list):
            if self._should_cancel():
                break
            records = self._repository.get_records_by_sha256_list(
                [sha256], GalleryFilters()
            )
            if not records:
                skipped += 1
                continue
            first_online = None
            for record in records:
                try:
                    resolved = Path(record.file_path).resolve(strict=True)
                    if any(resolved.is_relative_to(r) for r in root_paths):
                        first_online = record
                        break
                except OSError:
                    continue
            if first_online is None:
                skipped += 1
                continue
            try:
                target = self._unique_target(
                    target_dir, self._sanitize_filename(first_online.file_path.split("/")[-1])
                )
                target.write_bytes(Path(first_online.file_path).read_bytes())
                copied += 1
            except OSError as error:
                errors[sha256] = str(error)
                skipped += 1
            if self._progress is not None:
                self._progress(index + 1, total)

        return ExportReport(
            status=ExportStatus.COMPLETED if not self._should_cancel() else ExportStatus.CANCELLED,
            total=total,
            copied=copied,
            skipped=skipped,
            errors=errors,
        )