import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "migrations"


@dataclass(frozen=True)
class Migration:
    version: int
    apply: Callable[[sqlite3.Connection], None]


def _apply_sql_file(conn: sqlite3.Connection, filename: str) -> None:
    script = (MIGRATIONS_DIR / filename).read_text(encoding="utf-8")
    conn.executescript(script)


def _add_column(
    conn: sqlite3.Connection, table: str, column: str, definition: str
) -> None:
    existing = {str(row[1]) for row in conn.execute(f"PRAGMA table_info({table})")}
    if column not in existing:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def _apply_metadata_filters(conn: sqlite3.Connection) -> None:
    _add_column(conn, "image_records", "orientation", "TEXT")
    _add_column(conn, "image_records", "resolution_class", "TEXT")
    _add_column(conn, "image_records", "color_bucket", "TEXT")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_image_records_orientation "
        "ON image_records (orientation)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_image_records_resolution "
        "ON image_records (resolution_class)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_image_records_color_bucket "
        "ON image_records (color_bucket)"
    )


def _apply_collections_tables(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS collections (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            sha256_list TEXT NOT NULL,
            created_at_ms INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS smart_albums (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            filter_json TEXT NOT NULL,
            filter_version INTEGER NOT NULL DEFAULT 1,
            created_at_ms INTEGER NOT NULL
        );
        """
    )


MIGRATIONS = (
    Migration(
        version=1,
        apply=lambda conn: _apply_sql_file(conn, "001_initial_schema.sql"),
    ),
    Migration(version=2, apply=_apply_metadata_filters),
    Migration(version=3, apply=_apply_collections_tables),
)


def apply_migrations(conn: sqlite3.Connection) -> None:
    row = conn.execute("PRAGMA user_version").fetchone()
    current = int(row[0]) if row is not None else 0
    for migration in MIGRATIONS:
        if migration.version <= current:
            continue
        migration.apply(conn)
        conn.execute(f"PRAGMA user_version = {migration.version}")
        conn.commit()
