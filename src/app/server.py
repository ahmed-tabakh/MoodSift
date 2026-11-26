import mimetypes
import secrets
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from src.app.backfill import MetadataBackfill
from src.app.collections import CollectionStore, ExportService, SmartAlbumStore
from src.app.scan_runner import ScanRunner, ScanStatus
from src.contracts.models import (
    BackfillReport,
    BrightnessLevel,
    Collection,
    ColorBucket,
    ExportReport,
    GalleryFilters,
    IndexedImageRecord,
    LibraryRoot,
    Orientation,
    PickerOutcome,
    PickerUnavailableReason,
    ResolutionClass,
    SearchPage,
    SmartAlbum,
    TemperatureLevel,
    UnavailablePick,
)
from src.contracts.ports import FolderPicker, SearchRepository, SearchService
from src.model_store.provisioning import ModelProvisioner, ProvisioningStatus
from src.thumbnails.cache import DEFAULT_DIMENSION, ThumbnailCache

STATIC_DIR = Path(__file__).resolve().parents[1] / "web_ui" / "static"
SESSION_COOKIE = "moodsift_session"
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
CSP = (
    "default-src 'self'; "
    "img-src 'self' data: blob:; "
    "style-src 'self'; "
    "script-src 'self'; "
    "connect-src 'self'; "
    "font-src 'self'; "
    "object-src 'none'; "
    "base-uri 'none'; "
    "frame-ancestors 'none'; "
    "form-action 'none'"
)
TagName = Annotated[str, Field(min_length=1, max_length=64)]


@dataclass(frozen=True)
class AppServices:
    repository: SearchRepository
    search: SearchService
    scan_runner: ScanRunner
    thumbnails: ThumbnailCache
    provisioner: ModelProvisioner
    picker: FolderPicker | None
    open_parent: Callable[[Path], bool]
    open_image: Callable[[Path], bool]
    open_folder: Callable[[Path], bool]
    collections: CollectionStore
    smart_albums: SmartAlbumStore
    export_service: ExportService


class ScanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str = Field(min_length=1, max_length=4096)


class AnnotationUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    manual_tags: tuple[TagName, ...] = ()
    is_favorite: bool = False


class ClearRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirm: Literal[True]


class ClearedResponse(BaseModel):
    records_cleared: bool
    thumbnails_removed: int


def _origin_allowed(request: Request, allowed_hosts: frozenset[str]) -> bool:
    origin = request.headers.get("origin")
    if origin is None:
        return True
    parts = urlsplit(origin)
    return parts.scheme == "http" and parts.netloc.lower() in allowed_hosts


def _apply_security_headers(response: Response) -> None:
    response.headers.setdefault("Content-Security-Policy", CSP)
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Cross-Origin-Resource-Policy", "same-origin")
    response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
    response.headers.setdefault(
        "Permissions-Policy", "geolocation=(), camera=(), microphone=()"
    )


def _filters(
    favorites: bool,
    brightness: BrightnessLevel | None,
    temperature: TemperatureLevel | None,
    orientation: Orientation | None,
    resolution_class: ResolutionClass | None,
    color_bucket: ColorBucket | None,
    root_id: UUID | None = None,
) -> GalleryFilters:
    return GalleryFilters(
        favorites_only=favorites,
        brightness=brightness,
        temperature=temperature,
        orientation=orientation,
        resolution_class=resolution_class,
        color_bucket=color_bucket,
        root_id=root_id,
    )


def create_app(
    services: AppServices,
    allowed_hosts: frozenset[str] = frozenset(
        {"127.0.0.1:8000", "localhost:8000", "[::1]:8000"}
    ),
) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.state.session_token = secrets.token_urlsafe(32)
    app.state.services = services
    hosts = frozenset(host.lower() for host in allowed_hosts)
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.middleware("http")
    async def harden(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        host = request.headers.get("host", "").lower()
        if host not in hosts:
            return JSONResponse({"detail": "invalid host"}, status_code=400)
        if request.method not in SAFE_METHODS:
            if not _origin_allowed(request, hosts):
                return JSONResponse({"detail": "invalid origin"}, status_code=403)
            fetch_site = request.headers.get("sec-fetch-site")
            if fetch_site is not None and fetch_site not in ("same-origin", "none"):
                return JSONResponse(
                    {"detail": "invalid fetch site"}, status_code=403
                )
        response = await call_next(request)
        _apply_security_headers(response)
        if request.cookies.get(SESSION_COOKIE) != app.state.session_token:
            response.set_cookie(
                SESSION_COOKIE,
                app.state.session_token,
                httponly=True,
                samesite="strict",
                path="/",
            )
        return response

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/provisioning", response_model=ProvisioningStatus)
    def provisioning() -> ProvisioningStatus:
        return services.provisioner.status()

    @app.get("/api/roots", response_model=list[LibraryRoot])
    def roots() -> list[LibraryRoot]:
        return services.repository.list_roots()

    @app.post("/api/roots/scan", response_model=ScanStatus)
    def scan(request: ScanRequest) -> ScanStatus:
        target = Path(request.path).expanduser()
        if not target.is_dir():
            raise HTTPException(status_code=400, detail="path is not a directory")
        return services.scan_runner.start(target)

    @app.get("/api/roots/scan", response_model=ScanStatus)
    def scan_status() -> ScanStatus:
        return services.scan_runner.status()

    @app.post("/api/folders/pick", response_model=PickerOutcome)
    async def pick_folder() -> PickerOutcome:
        if services.picker is None:
            return UnavailablePick(reason=PickerUnavailableReason.NO_DIALOG_TOOL)
        return await services.picker.pick()

    @app.get("/api/search", response_model=SearchPage)
    def search(
        q: str = "",
        limit: int = Query(default=50, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
        favorites: bool = False,
        brightness: BrightnessLevel | None = None,
        temperature: TemperatureLevel | None = None,
        orientation: Orientation | None = None,
        resolution_class: ResolutionClass | None = None,
        color_bucket: ColorBucket | None = None,
        root_id: UUID | None = None,
    ) -> SearchPage:
        return services.search.search(
            q,
            _filters(
                favorites,
                brightness,
                temperature,
                orientation,
                resolution_class,
                color_bucket,
                root_id,
            ),
            limit,
            offset,
        )

    @app.get("/api/images/{image_id}", response_model=IndexedImageRecord)
    def image(image_id: UUID) -> IndexedImageRecord:
        record = services.repository.get_by_id(image_id)
        if record is None:
            raise HTTPException(status_code=404, detail="image not found")
        return record

    @app.get("/api/images/{image_id}/thumbnail")
    def thumbnail(
        image_id: UUID,
        size: int = Query(default=DEFAULT_DIMENSION, ge=64, le=1024),
    ) -> FileResponse:
        record = services.repository.get_by_id(image_id)
        if record is None:
            raise HTTPException(status_code=404, detail="image not found")
        path = services.thumbnails.get_or_create(
            Path(record.file_path), record.sha256, size
        )
        if path is None:
            raise HTTPException(status_code=415, detail="thumbnail unavailable")
        return FileResponse(
            path,
            media_type="image/jpeg",
            headers={"Cache-Control": "private, max-age=86400"},
        )

    @app.get("/api/images/{image_id}/file")
    def original_file(image_id: UUID) -> FileResponse:
        record = services.repository.get_by_id(image_id)
        if record is None:
            raise HTTPException(status_code=404, detail="image not found")
        root = next(
            (
                candidate
                for candidate in services.repository.list_roots()
                if candidate.id == record.root_id
            ),
            None,
        )
        if root is not None and not root.is_available:
            raise HTTPException(status_code=410, detail="library root is offline")
        try:
            resolved = Path(record.file_path).resolve(strict=True)
        except FileNotFoundError:
            raise HTTPException(status_code=404, detail="image file is missing") from None
        except OSError:
            raise HTTPException(status_code=410, detail="image is unavailable") from None
        if root is not None:
            try:
                root_resolved = Path(root.root_path).resolve(strict=True)
            except OSError:
                raise HTTPException(
                    status_code=410, detail="library root is offline"
                ) from None
            if not resolved.is_relative_to(root_resolved):
                raise HTTPException(
                    status_code=403, detail="image escapes its library root"
                )
        if not resolved.is_file():
            raise HTTPException(status_code=404, detail="image file is missing")
        media_type, _ = mimetypes.guess_type(resolved.name)
        return FileResponse(
            resolved,
            media_type=media_type or "application/octet-stream",
            headers={
                "Cache-Control": "private, max-age=3600",
                "ETag": f'"{record.sha256}"',
            },
        )

    @app.post("/api/maintenance/backfill", response_model=BackfillReport)
    def backfill() -> BackfillReport:
        return MetadataBackfill(services.repository).run()

    @app.post("/api/images/{image_id}/annotations", response_model=IndexedImageRecord)
    def annotate(image_id: UUID, update: AnnotationUpdate) -> IndexedImageRecord:
        record = services.repository.update_user_annotations(
            image_id, update.manual_tags, update.is_favorite
        )
        if record is None:
            raise HTTPException(status_code=404, detail="image not found")
        return record

    @app.post("/api/images/{image_id}/open-folder")
    def open_folder(image_id: UUID) -> dict[str, bool]:
        record = services.repository.get_by_id(image_id)
        if record is None:
            raise HTTPException(status_code=404, detail="image not found")
        return {"opened": services.open_parent(Path(record.file_path))}

    @app.post("/api/images/{image_id}/open")
    def open_image(image_id: UUID) -> dict[str, bool]:
        record = services.repository.get_by_id(image_id)
        if record is None:
            raise HTTPException(status_code=404, detail="image not found")
        root = next(
            (
                candidate
                for candidate in services.repository.list_roots()
                if candidate.id == record.root_id
            ),
            None,
        )
        if root is not None and not root.is_available:
            raise HTTPException(status_code=410, detail="library root is offline")
        try:
            resolved = Path(record.file_path).resolve(strict=True)
        except FileNotFoundError:
            raise HTTPException(status_code=404, detail="image file is missing") from None
        except OSError:
            raise HTTPException(status_code=410, detail="image is unavailable") from None
        if root is not None:
            try:
                root_resolved = Path(root.root_path).resolve(strict=True)
            except OSError:
                raise HTTPException(
                    status_code=410, detail="library root is offline"
                ) from None
            if not resolved.is_relative_to(root_resolved):
                raise HTTPException(
                    status_code=403, detail="image escapes its library root"
                )
        if not resolved.is_file():
            raise HTTPException(status_code=404, detail="image file is missing")
        return {"opened": services.open_image(resolved)}

    @app.post("/api/roots/{root_id}/open")
    def open_root(root_id: UUID) -> dict[str, bool]:
        root = next(
            (
                candidate
                for candidate in services.repository.list_roots()
                if candidate.id == root_id
            ),
            None,
        )
        if root is None:
            raise HTTPException(status_code=404, detail="root not found")
        if not root.is_available:
            raise HTTPException(status_code=410, detail="library root is offline")
        return {"opened": services.open_folder(Path(root.root_path))}

    @app.delete("/api/roots/{root_id}")
    def delete_root(root_id: UUID) -> dict[str, bool]:
        return {"deleted": services.repository.delete_root(root_id)}

    @app.post("/api/clear", response_model=ClearedResponse)
    def clear(request: ClearRequest) -> ClearedResponse:
        services.repository.clear_records()
        removed = services.thumbnails.clear()
        return ClearedResponse(records_cleared=True, thumbnails_removed=removed)

    @app.get("/api/collections", response_model=list[Collection])
    def list_collections() -> list[Collection]:
        return services.collections.list_collections()

    @app.post("/api/collections", response_model=Collection)
    def create_collection(name: str, sha256_list: list[str]) -> Collection:
        return services.collections.create_collection(name, sha256_list)

    @app.get("/api/collections/{collection_id}", response_model=Collection)
    def get_collection(collection_id: UUID) -> Collection:
        collection = services.collections.get_collection(collection_id)
        if collection is None:
            raise HTTPException(status_code=404, detail="collection not found")
        return collection

    @app.patch("/api/collections/{collection_id}", response_model=Collection)
    def rename_collection(collection_id: UUID, name: str) -> Collection:
        collection = services.collections.rename_collection(collection_id, name)
        if collection is None:
            raise HTTPException(status_code=404, detail="collection not found")
        return collection

    @app.delete("/api/collections/{collection_id}")
    def delete_collection(collection_id: UUID) -> dict[str, bool]:
        return {"deleted": services.collections.delete_collection(collection_id)}

    @app.post("/api/collections/{collection_id}/items")
    def add_to_collection(collection_id: UUID, sha256: str) -> dict[str, bool]:
        return {"added": services.collections.add_to_collection(collection_id, sha256)}

    @app.delete("/api/collections/{collection_id}/items/{sha256}")
    def remove_from_collection(collection_id: UUID, sha256: str) -> dict[str, bool]:
        return {"removed": services.collections.remove_from_collection(collection_id, sha256)}

    @app.get("/api/smart-albums", response_model=list[SmartAlbum])
    def list_smart_albums() -> list[SmartAlbum]:
        return services.smart_albums.list_smart_albums()

    @app.post("/api/smart-albums", response_model=SmartAlbum)
    def create_smart_album(name: str, filters_json: str) -> SmartAlbum:
        return services.smart_albums.create_smart_album(name, filters_json)

    @app.get("/api/smart-albums/{album_id}", response_model=SmartAlbum)
    def get_smart_album(album_id: UUID) -> SmartAlbum:
        album = services.smart_albums.get_smart_album(album_id)
        if album is None:
            raise HTTPException(status_code=404, detail="smart album not found")
        return album

    @app.patch("/api/smart-albums/{album_id}", response_model=SmartAlbum)
    def rename_smart_album(album_id: UUID, name: str) -> SmartAlbum:
        album = services.smart_albums.rename_smart_album(album_id, name)
        if album is None:
            raise HTTPException(status_code=404, detail="smart album not found")
        return album

    @app.delete("/api/smart-albums/{album_id}")
    def delete_smart_album(album_id: UUID) -> dict[str, bool]:
        return {"deleted": services.smart_albums.delete_smart_album(album_id)}

    @app.get("/api/smart-albums/{album_id}/items", response_model=list[str])
    def smart_album_items(album_id: UUID) -> list[str]:
        return services.smart_albums.items_for_smart_album(album_id)

    class ExportRequest(BaseModel):
        model_config = ConfigDict(extra="forbid")
        sha256_list: list[str]
        target_dir: str = Field(min_length=1)
        roots: list[str] = Field(default_factory=list)

    @app.post("/api/export", response_model=ExportReport)
    def export(request: ExportRequest) -> ExportReport:
        return services.export_service.export_sha256_list(
            request.sha256_list, Path(request.target_dir), request.roots
        )

    @app.get("/")
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    return app
