# MoodSift

MoodSift is a 100% local, read-only visual search gallery for images and wallpapers.

It indexes visual scenes, object labels, deterministic color profiles, and manual tags into a local SQLite FTS5 plus vector database. It never moves, renames, modifies, or deletes user image files.

## Status

Tickets 1.1, 2.1, 1.2, 0.1 harness, 2.2, 2.3, and most of 3.1 and 3.2 are implemented. The Phase 0 go/no-go gate still requires real images and 35 annotated queries.

## Run

```bash
python -m venv .venv
.venv/bin/pip install -e ".[dev]"
npm ci
npm run build
.venv/bin/python -m src.main
```

The server binds to `127.0.0.1:8000` and stores index data under the platform application data directory. Override it with `MOODSIFT_DATA_DIR` and pre-provision models with `MOODSIFT_MODEL_DIR`. A cache that already contains `models--Qdrant--clip-ViT-B-32-vision` and `models--Qdrant--clip-ViT-B-32-text` counts as provisioned. On first run, models download in the background while the UI shows status; after that, `HF_HUB_OFFLINE=1` keeps the app offline.

## Stack

- Python 3.11+
- FastAPI and uvicorn
- SQLite FTS5 in WAL mode
- Pillow
- Pydantic
- Optional Cactus Mirage 22MB
- Optional CLIP embeddings through fastembed

## Commands

```bash
python scripts/check_no_comments.py
python -m pytest
python -m mypy --strict src
npm run typecheck
npm run lint
npm run build
```

## Search Scope

English search queries and English visual tags in v1.

## Read-Only Invariant

The library directory is never written to. Index data, thumbnails, and model caches live under the application data directory.
