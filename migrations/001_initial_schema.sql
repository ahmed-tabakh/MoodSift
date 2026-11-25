PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS library_roots (
    id TEXT PRIMARY KEY,
    root_path TEXT NOT NULL COLLATE NOCASE UNIQUE,
    is_available INTEGER NOT NULL,
    last_scanned_ms INTEGER NOT NULL,
    device_id TEXT
);

CREATE TABLE IF NOT EXISTS analysis_cache (
    sha256 TEXT NOT NULL,
    vision_model_version TEXT NOT NULL,
    analysis_json TEXT NOT NULL,
    PRIMARY KEY (sha256, vision_model_version)
);

CREATE TABLE IF NOT EXISTS content_embeddings (
    sha256 TEXT NOT NULL,
    model_version TEXT NOT NULL,
    dimensions INTEGER NOT NULL,
    vector_blob BLOB NOT NULL,
    PRIMARY KEY (sha256, model_version)
);

CREATE TABLE IF NOT EXISTS image_records (
    id TEXT PRIMARY KEY,
    root_id TEXT NOT NULL REFERENCES library_roots(id) ON DELETE CASCADE,
    sha256 TEXT NOT NULL,
    file_path TEXT NOT NULL COLLATE NOCASE UNIQUE,
    width INTEGER NOT NULL,
    height INTEGER NOT NULL,
    file_size_bytes INTEGER NOT NULL,
    file_mtime_ms INTEGER NOT NULL,
    brightness TEXT,
    temperature TEXT,
    color_json TEXT NOT NULL,
    analysis_json TEXT NOT NULL,
    metadata_tags_json TEXT NOT NULL,
    manual_tags_json TEXT NOT NULL,
    is_favorite INTEGER NOT NULL,
    indexed_at_ms INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_image_records_sha256
    ON image_records (sha256);

CREATE INDEX IF NOT EXISTS idx_image_records_root_id
    ON image_records (root_id);

CREATE INDEX IF NOT EXISTS idx_image_records_color_filters
    ON image_records (brightness, temperature);

CREATE VIRTUAL TABLE IF NOT EXISTS images_fts USING fts5 (
    image_id UNINDEXED,
    manual_tags,
    scene_tags,
    object_labels,
    metadata_tags,
    reasoning,
    tokenize = 'unicode61 remove_diacritics 2'
);
