import json
import sqlite3
import threading
from pathlib import Path
from typing import cast
from uuid import UUID

import numpy as np
from pydantic import TypeAdapter, ValidationError

from src.color_extractor.buckets import classify_color
from src.contracts.models import (
    Collection,
    ColorBucket,
    ColorProfile,
    ColorResult,
    EmbeddingRecord,
    GalleryFilters,
    IndexedImageRecord,
    LibraryRoot,
    Orientation,
    ResolutionClass,
    SceneTag,
    SearchHit,
    SmartAlbum,
    StoredAnalysis,
    StoredPath,
    VectorHit,
    VisionAnalysisSuccess,
)
from src.folder_scanner.geometry import classify_orientation, classify_resolution
from src.sqlite_index.migrations import apply_migrations

COLOR_ADAPTER: TypeAdapter[ColorResult] = TypeAdapter(ColorResult)
ANALYSIS_ADAPTER: TypeAdapter[StoredAnalysis] = TypeAdapter(StoredAnalysis)
TAG_TUPLE_ADAPTER: TypeAdapter[tuple[SceneTag, ...]] = TypeAdapter(tuple[SceneTag, ...])
VISION_ADAPTER: TypeAdapter[VisionAnalysisSuccess] = TypeAdapter(VisionAnalysisSuccess)


class SqliteSearchRepository:
    def __init__(self, db_path: Path | str) -> None:
        self._db_path = str(db_path)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self._db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.execute("PRAGMA busy_timeout = 5000")
        self._conn.execute("PRAGMA synchronous = NORMAL")
        self._conn.execute("PRAGMA secure_delete = ON")
        if self._db_path != ":memory:":
            self._conn.execute("PRAGMA journal_mode = WAL")
        self._initialize()

    def _initialize(self) -> None:
        apply_migrations(self._conn)
        self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def _filter_sql(self, filters: GalleryFilters, alias: str = "r") -> tuple[str, list[object]]:
        clauses: list[str] = []
        params: list[object] = []
        if filters.favorites_only:
            clauses.append(f"{alias}.is_favorite = 1")
        if filters.brightness is not None:
            clauses.append(f"{alias}.brightness = ?")
            params.append(filters.brightness.value)
        if filters.temperature is not None:
            clauses.append(f"{alias}.temperature = ?")
            params.append(filters.temperature.value)
        if filters.orientation is not None:
            clauses.append(f"{alias}.orientation = ?")
            params.append(filters.orientation.value)
        if filters.resolution_class is not None:
            clauses.append(f"{alias}.resolution_class = ?")
            params.append(filters.resolution_class.value)
        if filters.color_bucket is not None:
            clauses.append(f"{alias}.color_bucket = ?")
            params.append(filters.color_bucket.value)
        if filters.root_id is not None:
            clauses.append(f"{alias}.root_id = ?")
            params.append(str(filters.root_id))
        return " AND ".join(clauses), params

    def _fts_match(self, query: str) -> str | None:
        tokens = [token for token in query.replace('"', " ").split() if token]
        if not tokens:
            return None
        return " ".join(f'"{token}"' for token in tokens)

    def _record_from_row(self, row: sqlite3.Row) -> IndexedImageRecord:
        manual_tags_raw = cast(list[str], json.loads(cast(str, row["manual_tags_json"])))
        width = cast(int, row["width"])
        height = cast(int, row["height"])
        color = COLOR_ADAPTER.validate_json(cast(str, row["color_json"]))
        orientation_raw = cast(str | None, row["orientation"])
        resolution_raw = cast(str | None, row["resolution_class"])
        bucket_raw = cast(str | None, row["color_bucket"])
        return IndexedImageRecord(
            id=UUID(cast(str, row["id"])),
            root_id=UUID(cast(str, row["root_id"])),
            sha256=cast(str, row["sha256"]),
            file_path=cast(str, row["file_path"]),
            width=width,
            height=height,
            orientation=(
                Orientation(orientation_raw)
                if orientation_raw is not None
                else classify_orientation(width, height)
            ),
            resolution_class=(
                ResolutionClass(resolution_raw)
                if resolution_raw is not None
                else classify_resolution(width, height)
            ),
            color_bucket=(
                ColorBucket(bucket_raw)
                if bucket_raw is not None
                else classify_color(color)
            ),
            file_size_bytes=cast(int, row["file_size_bytes"]),
            file_mtime_ms=cast(int, row["file_mtime_ms"]),
            color=color,
            analysis=ANALYSIS_ADAPTER.validate_json(cast(str, row["analysis_json"])),
            metadata_tags=TAG_TUPLE_ADAPTER.validate_json(cast(str, row["metadata_tags_json"])),
            manual_tags=tuple(manual_tags_raw),
            is_favorite=bool(cast(int, row["is_favorite"])),
            indexed_at_ms=cast(int, row["indexed_at_ms"]),
        )

    def _record_values(self, record: IndexedImageRecord) -> tuple[object, ...]:
        color = record.color
        brightness = color.brightness.value if isinstance(color, ColorProfile) else None
        temperature = color.temperature.value if isinstance(color, ColorProfile) else None
        return (
            str(record.id),
            str(record.root_id),
            record.sha256,
            record.file_path,
            record.width,
            record.height,
            record.orientation.value,
            record.resolution_class.value,
            record.color_bucket.value,
            record.file_size_bytes,
            record.file_mtime_ms,
            brightness,
            temperature,
            COLOR_ADAPTER.dump_json(color).decode("utf-8"),
            ANALYSIS_ADAPTER.dump_json(record.analysis).decode("utf-8"),
            TAG_TUPLE_ADAPTER.dump_json(record.metadata_tags).decode("utf-8"),
            json.dumps(list(record.manual_tags)),
            int(record.is_favorite),
            record.indexed_at_ms,
        )

    def _fts_values(self, record: IndexedImageRecord) -> tuple[str, str, str, str, str]:
        analysis = record.analysis
        scene_tags = " ".join(tag.tag for tag in analysis.scene_tags)
        metadata_tags = " ".join(tag.tag for tag in record.metadata_tags)
        manual_tags = " ".join(record.manual_tags)
        if isinstance(analysis, VisionAnalysisSuccess):
            object_labels = " ".join(item.label for item in analysis.objects)
            reasoning = analysis.reasoning
        else:
            object_labels = ""
            reasoning = ""
        return manual_tags, scene_tags, object_labels, metadata_tags, reasoning

    def _insert_fts(self, record: IndexedImageRecord) -> None:
        values = self._fts_values(record)
        self._conn.execute(
            """
            INSERT INTO images_fts
                (image_id, manual_tags, scene_tags, object_labels, metadata_tags, reasoning)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (str(record.id), *values),
        )

    def _delete_fts(self, image_id: str) -> None:
        self._conn.execute("DELETE FROM images_fts WHERE image_id = ?", (image_id,))

    def upsert_root(self, root: LibraryRoot) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO library_roots (id, root_path, is_available, last_scanned_ms, device_id)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(root_path) DO UPDATE SET
                    is_available = excluded.is_available,
                    last_scanned_ms = excluded.last_scanned_ms,
                    device_id = excluded.device_id
                """,
                (
                    str(root.id),
                    root.root_path,
                    int(root.is_available),
                    root.last_scanned_ms,
                    root.device_id,
                ),
            )

    def list_roots(self) -> list[LibraryRoot]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT lr.*,
                       COALESCE(ir.image_count, 0) AS image_count
                FROM library_roots lr
                LEFT JOIN (
                    SELECT root_id, COUNT(*) AS image_count
                    FROM image_records
                    GROUP BY root_id
                ) ir ON ir.root_id = lr.id
                ORDER BY lr.root_path
                """
            ).fetchall()
        return [
            LibraryRoot(
                id=UUID(cast(str, row["id"])),
                root_path=cast(str, row["root_path"]),
                is_available=bool(cast(int, row["is_available"])),
                last_scanned_ms=cast(int, row["last_scanned_ms"]),
                device_id=cast(str | None, row["device_id"]),
                image_count=cast(int, row["image_count"]),
            )
            for row in rows
        ]

    def set_root_availability(self, root_id: UUID, is_available: bool) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "UPDATE library_roots SET is_available = ? WHERE id = ?",
                (int(is_available), str(root_id)),
            )

    def get_by_path(self, file_path: str) -> IndexedImageRecord | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM image_records WHERE file_path = ?", (file_path,)
            ).fetchone()
        if row is None:
            return None
        return self._record_from_row(row)

    def get_by_id(self, image_id: UUID) -> IndexedImageRecord | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM image_records WHERE id = ?", (str(image_id),)
            ).fetchone()
        if row is None:
            return None
        return self._record_from_row(row)

    def get_cached_analysis(
        self, sha256: str, vision_model_version: str
    ) -> VisionAnalysisSuccess | None:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT analysis_json FROM analysis_cache
                WHERE sha256 = ? AND vision_model_version = ?
                """,
                (sha256, vision_model_version),
            ).fetchone()
        if row is None:
            return None
        try:
            return VISION_ADAPTER.validate_json(cast(str, row["analysis_json"]))
        except ValidationError:
            return None

    def put_cached_analysis(self, sha256: str, analysis: VisionAnalysisSuccess) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO analysis_cache (sha256, vision_model_version, analysis_json)
                VALUES (?, ?, ?)
                ON CONFLICT(sha256, vision_model_version) DO UPDATE SET
                    analysis_json = excluded.analysis_json
                """,
                (sha256, analysis.model_version, analysis.model_dump_json()),
            )

    def get_embedding(
        self, sha256: str, embedding_model_version: str
    ) -> EmbeddingRecord | None:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT sha256, model_version, dimensions, vector_blob
                FROM content_embeddings
                WHERE sha256 = ? AND model_version = ?
                """,
                (sha256, embedding_model_version),
            ).fetchone()
        if row is None:
            return None
        dimensions = cast(int, row["dimensions"])
        vector = np.frombuffer(cast(bytes, row["vector_blob"]), dtype=np.float32)
        return EmbeddingRecord(
            sha256=cast(str, row["sha256"]),
            model_version=cast(str, row["model_version"]),
            dimensions=dimensions,
            vector=tuple(float(value) for value in vector),
        )

    def put_embedding(self, record: EmbeddingRecord) -> None:
        vector_blob = np.asarray(record.vector, dtype=np.float32).tobytes()
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO content_embeddings (sha256, model_version, dimensions, vector_blob)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(sha256, model_version) DO UPDATE SET
                    dimensions = excluded.dimensions,
                    vector_blob = excluded.vector_blob
                """,
                (record.sha256, record.model_version, record.dimensions, vector_blob),
            )

    def upsert_record(self, record: IndexedImageRecord) -> None:
        with self._lock, self._conn:
            existing = self._conn.execute(
                "SELECT id FROM image_records WHERE id = ? OR file_path = ?",
                (str(record.id), record.file_path),
            ).fetchall()
            for row in existing:
                self._delete_fts(cast(str, row["id"]))
            self._conn.execute(
                "DELETE FROM image_records WHERE id = ? OR file_path = ?",
                (str(record.id), record.file_path),
            )
            self._conn.execute(
                """
                INSERT INTO image_records (
                    id, root_id, sha256, file_path, width, height, orientation,
                    resolution_class, color_bucket, file_size_bytes, file_mtime_ms,
                    brightness, temperature, color_json, analysis_json,
                    metadata_tags_json, manual_tags_json, is_favorite, indexed_at_ms
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                self._record_values(record),
            )
            self._insert_fts(record)

    def rebuild_fts(self) -> None:
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM images_fts")
            rows = self._conn.execute("SELECT * FROM image_records").fetchall()
            for row in rows:
                self._insert_fts(self._record_from_row(row))

    def update_user_annotations(
        self, image_id: UUID, manual_tags: tuple[str, ...], is_favorite: bool
    ) -> IndexedImageRecord | None:
        with self._lock, self._conn:
            self._conn.execute(
                """
                UPDATE image_records
                SET manual_tags_json = ?, is_favorite = ?
                WHERE id = ?
                """,
                (json.dumps(list(manual_tags)), int(is_favorite), str(image_id)),
            )
            row = self._conn.execute(
                "SELECT * FROM image_records WHERE id = ?", (str(image_id),)
            ).fetchone()
            if row is None:
                return None
            record = self._record_from_row(row)
            self._delete_fts(str(image_id))
            self._insert_fts(record)
            return record

    def search_fts(
        self, query: str, filters: GalleryFilters, limit: int, offset: int
    ) -> list[SearchHit]:
        match = self._fts_match(query)
        if match is None or limit <= 0:
            return []
        filter_sql, filter_params = self._filter_sql(filters)
        where = "images_fts MATCH ?"
        if filter_sql:
            where = f"{where} AND {filter_sql}"
        params: list[object] = [match, *filter_params, limit, offset]
        with self._lock:
            rows = self._conn.execute(
                f"""
                SELECT r.*, bm25(images_fts, 0.0, 10.0, 5.0, 4.0, 3.0, 1.0) AS rank_score
                FROM images_fts
                JOIN image_records r ON r.id = images_fts.image_id
                WHERE {where}
                ORDER BY rank_score ASC
                LIMIT ? OFFSET ?
                """,
                params,
            ).fetchall()
        scores = [-float(cast(float, row["rank_score"])) for row in rows]
        max_score = max(scores, default=0.0)
        hits: list[SearchHit] = []
        for row, score in zip(rows, scores, strict=True):
            relevance = 0.0 if max_score <= 0.0 else min(1.0, score / max_score)
            hits.append(
                SearchHit(
                    record=self._record_from_row(row),
                    relevance_score=relevance,
                    matched_source="fts5",
                )
            )
        return hits

    def search_vector(
        self,
        query_embedding: tuple[float, ...],
        embedding_model_version: str,
        filters: GalleryFilters,
        limit: int,
        offset: int,
    ) -> list[VectorHit]:
        if limit <= 0 or not query_embedding:
            return []
        query = np.asarray(query_embedding, dtype=np.float32)
        query_norm = float(np.linalg.norm(query))
        if query_norm == 0.0:
            return []
        filter_sql, filter_params = self._filter_sql(filters)
        allowed_sql = "SELECT DISTINCT sha256 FROM image_records r"
        if filter_sql:
            allowed_sql = f"{allowed_sql} WHERE {filter_sql}"
        with self._lock:
            allowed_rows = self._conn.execute(allowed_sql, filter_params).fetchall()
            allowed = {cast(str, row["sha256"]) for row in allowed_rows}
            if not allowed:
                return []
            embedding_rows = self._conn.execute(
                """
                SELECT sha256, vector_blob FROM content_embeddings
                WHERE model_version = ?
                """,
                (embedding_model_version,),
            ).fetchall()
        hits: list[VectorHit] = []
        for row in embedding_rows:
            sha256 = cast(str, row["sha256"])
            if sha256 not in allowed:
                continue
            vector = np.frombuffer(cast(bytes, row["vector_blob"]), dtype=np.float32)
            if vector.size != query.size:
                continue
            vector_norm = float(np.linalg.norm(vector))
            if vector_norm == 0.0:
                continue
            cosine = float(np.dot(query, vector) / (query_norm * vector_norm))
            score = max(0.0, min(1.0, (cosine + 1.0) / 2.0))
            hits.append(VectorHit(sha256=sha256, score=score))
        hits.sort(key=lambda hit: hit.score, reverse=True)
        return hits[offset : offset + limit]

    def get_records_by_sha256_list(
        self, sha256_list: list[str], filters: GalleryFilters
    ) -> list[IndexedImageRecord]:
        if not sha256_list:
            return []
        placeholders = ",".join("?" for _ in sha256_list)
        where = f"r.sha256 IN ({placeholders})"
        filter_sql, filter_params = self._filter_sql(filters)
        if filter_sql:
            where = f"{where} AND {filter_sql}"
        params: list[object] = [*sha256_list, *filter_params]
        with self._lock:
            rows = self._conn.execute(
                f"""
                SELECT r.* FROM image_records r
                WHERE {where}
                ORDER BY r.indexed_at_ms DESC, r.file_path ASC
                """,
                params,
            ).fetchall()
        return [self._record_from_row(row) for row in rows]

    def list_recent(
        self, filters: GalleryFilters, limit: int, offset: int
    ) -> list[IndexedImageRecord]:
        if limit <= 0:
            return []
        filter_sql, filter_params = self._filter_sql(filters)
        where = f"WHERE {filter_sql}" if filter_sql else ""
        params: list[object] = [*filter_params, limit, offset]
        with self._lock:
            rows = self._conn.execute(
                f"""
                SELECT * FROM image_records r
                {where}
                ORDER BY r.indexed_at_ms DESC, r.file_path ASC
                LIMIT ? OFFSET ?
                """,
                params,
            ).fetchall()
        return [self._record_from_row(row) for row in rows]

    def list_records_for_root(self, root_id: UUID) -> list[StoredPath]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT id, file_path FROM image_records
                WHERE root_id = ?
                ORDER BY file_path
                """,
                (str(root_id),),
            ).fetchall()
        return [
            StoredPath(
                image_id=UUID(cast(str, row["id"])),
                file_path=cast(str, row["file_path"]),
            )
            for row in rows
        ]

    def list_records_missing_metadata(self) -> list[IndexedImageRecord]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT * FROM image_records
                WHERE orientation IS NULL
                   OR resolution_class IS NULL
                   OR color_bucket IS NULL
                ORDER BY file_path
                """
            ).fetchall()
        return [self._record_from_row(row) for row in rows]

    def update_metadata(
        self,
        image_id: UUID,
        width: int,
        height: int,
        orientation: Orientation,
        resolution_class: ResolutionClass,
        color_bucket: ColorBucket,
    ) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                """
                UPDATE image_records
                SET width = ?, height = ?, orientation = ?, resolution_class = ?,
                    color_bucket = ?
                WHERE id = ?
                """,
                (
                    width,
                    height,
                    orientation.value,
                    resolution_class.value,
                    color_bucket.value,
                    str(image_id),
                ),
            )

    def delete_by_ids(self, ids: list[UUID]) -> int:
        deleted = 0
        with self._lock, self._conn:
            for image_id in ids:
                self._delete_fts(str(image_id))
                cursor = self._conn.execute(
                    "DELETE FROM image_records WHERE id = ?", (str(image_id),)
                )
                deleted += cursor.rowcount
        return deleted

    def create_collection(self, name: str, sha256_list: list[str]) -> Collection:
        import time
        from uuid import uuid4

        collection = Collection(
            id=uuid4(),
            name=name,
            sha256_list=tuple(sha256_list),
            created_at_ms=int(time.time() * 1000),
        )
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO collections "
                "(id, name, sha256_list, created_at_ms) VALUES (?, ?, ?, ?)",
                (
                    str(collection.id),
                    collection.name,
                    json.dumps(list(collection.sha256_list)),
                    collection.created_at_ms,
                ),
            )
        return collection

    def list_collections(self) -> list[Collection]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM collections ORDER BY created_at_ms DESC"
            ).fetchall()
        return [
            Collection(
                id=UUID(cast(str, row["id"])),
                name=cast(str, row["name"]),
                sha256_list=tuple(json.loads(cast(str, row["sha256_list"]))),
                created_at_ms=cast(int, row["created_at_ms"]),
            )
            for row in rows
        ]

    def get_collection(self, collection_id: UUID) -> Collection | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM collections WHERE id = ?", (str(collection_id),)
            ).fetchone()
        if row is None:
            return None
        return Collection(
            id=UUID(cast(str, row["id"])),
            name=cast(str, row["name"]),
            sha256_list=tuple(json.loads(cast(str, row["sha256_list"]))),
            created_at_ms=cast(int, row["created_at_ms"]),
        )

    def rename_collection(self, collection_id: UUID, name: str) -> Collection | None:
        with self._lock, self._conn:
            cursor = self._conn.execute(
                "UPDATE collections SET name = ? WHERE id = ?", (name, str(collection_id))
            )
            if cursor.rowcount == 0:
                return None
            row = self._conn.execute(
                "SELECT * FROM collections WHERE id = ?", (str(collection_id),)
            ).fetchone()
        if row is None:
            return None
        return Collection(
            id=UUID(cast(str, row["id"])),
            name=cast(str, row["name"]),
            sha256_list=tuple(json.loads(cast(str, row["sha256_list"]))),
            created_at_ms=cast(int, row["created_at_ms"]),
        )

    def delete_collection(self, collection_id: UUID) -> bool:
        with self._lock, self._conn:
            cursor = self._conn.execute(
                "DELETE FROM collections WHERE id = ?", (str(collection_id),)
            )
            return cursor.rowcount > 0

    def add_to_collection(self, collection_id: UUID, sha256: str) -> bool:
        collection = self.get_collection(collection_id)
        if collection is None or sha256 in collection.sha256_list:
            return False
        new_list = list(collection.sha256_list) + [sha256]
        with self._lock, self._conn:
            self._conn.execute(
                "UPDATE collections SET sha256_list = ? WHERE id = ?",
                (json.dumps(new_list), str(collection_id)),
            )
        return True

    def remove_from_collection(self, collection_id: UUID, sha256: str) -> bool:
        collection = self.get_collection(collection_id)
        if collection is None or sha256 not in collection.sha256_list:
            return False
        new_list = [s for s in collection.sha256_list if s != sha256]
        with self._lock, self._conn:
            self._conn.execute(
                "UPDATE collections SET sha256_list = ? WHERE id = ?",
                (json.dumps(new_list), str(collection_id)),
            )
        return True

    def collection_items(self, collection_id: UUID) -> list[str]:
        collection = self.get_collection(collection_id)
        if collection is None:
            return []
        return list(collection.sha256_list)

    def create_smart_album(self, name: str, filters_json: str) -> SmartAlbum:
        import time
        from uuid import uuid4

        album = SmartAlbum(
            id=uuid4(),
            name=name,
            filter_json=filters_json,
            filter_version=1,
            created_at_ms=int(time.time() * 1000),
        )
        with self._lock, self._conn:
            self._conn.execute(
                "INSERT INTO smart_albums "
                "(id, name, filter_json, filter_version, created_at_ms) VALUES (?, ?, ?, ?, ?)",
                (
                    str(album.id),
                    album.name,
                    album.filter_json,
                    album.filter_version,
                    album.created_at_ms,
                ),
            )
        return album

    def list_smart_albums(self) -> list[SmartAlbum]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM smart_albums ORDER BY created_at_ms DESC"
            ).fetchall()
        return [
            SmartAlbum(
                id=UUID(cast(str, row["id"])),
                name=cast(str, row["name"]),
                filter_json=cast(str, row["filter_json"]),
                filter_version=cast(int, row["filter_version"]),
                created_at_ms=cast(int, row["created_at_ms"]),
            )
            for row in rows
        ]

    def get_smart_album(self, album_id: UUID) -> SmartAlbum | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM smart_albums WHERE id = ?", (str(album_id),)
            ).fetchone()
        if row is None:
            return None
        return SmartAlbum(
            id=UUID(cast(str, row["id"])),
            name=cast(str, row["name"]),
            filter_json=cast(str, row["filter_json"]),
            filter_version=cast(int, row["filter_version"]),
            created_at_ms=cast(int, row["created_at_ms"]),
        )

    def rename_smart_album(self, album_id: UUID, name: str) -> SmartAlbum | None:
        with self._lock, self._conn:
            cursor = self._conn.execute(
                "UPDATE smart_albums SET name = ? WHERE id = ?", (name, str(album_id))
            )
            if cursor.rowcount == 0:
                return None
            row = self._conn.execute(
                "SELECT * FROM smart_albums WHERE id = ?", (str(album_id),)
            ).fetchone()
        if row is None:
            return None
        return SmartAlbum(
            id=UUID(cast(str, row["id"])),
            name=cast(str, row["name"]),
            filter_json=cast(str, row["filter_json"]),
            filter_version=cast(int, row["filter_version"]),
            created_at_ms=cast(int, row["created_at_ms"]),
        )

    def delete_smart_album(self, album_id: UUID) -> bool:
        with self._lock, self._conn:
            cursor = self._conn.execute(
                "DELETE FROM smart_albums WHERE id = ?", (str(album_id),)
            )
            return cursor.rowcount > 0

    def items_for_smart_album(self, album_id: UUID) -> list[str]:
        album = self.get_smart_album(album_id)
        if album is None:
            return []
        from pydantic import TypeAdapter

        FILTER_ADAPTER = TypeAdapter(GalleryFilters)
        filters = FILTER_ADAPTER.validate_json(album.filter_json)
        records = self.list_recent(filters, 10000, 0)
        return [record.sha256 for record in records]

    def _checkpoint_and_vacuum(self) -> None:
        if self._db_path != ":memory:":
            self._conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        self._conn.execute("VACUUM")

    def clear_records(self) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM images_fts")
            self._conn.execute("DELETE FROM image_records")
            self._conn.execute("DELETE FROM analysis_cache")
            self._conn.execute("DELETE FROM content_embeddings")
            self._conn.commit()
            self._checkpoint_and_vacuum()

    def wipe_all(self) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM images_fts")
            self._conn.execute("DELETE FROM image_records")
            self._conn.execute("DELETE FROM analysis_cache")
            self._conn.execute("DELETE FROM content_embeddings")
            self._conn.execute("DELETE FROM library_roots")
            self._conn.commit()
            self._checkpoint_and_vacuum()

    def delete_root(self, root_id: UUID) -> bool:
        with self._lock:
            cursor = self._conn.execute(
                "SELECT id FROM image_records WHERE root_id = ?", (str(root_id),)
            )
            image_ids = [UUID(row["id"]) for row in cursor.fetchall()]
            if image_ids:
                placeholders = ",".join("?" for _ in image_ids)
                self._conn.execute(
                    f"DELETE FROM images_fts WHERE image_id IN ({placeholders})",
                    [str(id) for id in image_ids],
                )
                self._conn.execute(
                    "DELETE FROM image_records WHERE root_id = ?",
                    (str(root_id),),
                )
            cursor = self._conn.execute(
                "DELETE FROM library_roots WHERE id = ?", (str(root_id),)
            )
            self._conn.commit()
            self._checkpoint_and_vacuum()
            return cursor.rowcount > 0
