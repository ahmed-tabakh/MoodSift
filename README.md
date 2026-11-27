# MoodSift

![Python](https://img.shields.io/badge/Python-3.11%2B-blue)
![TypeScript](https://img.shields.io/badge/TypeScript-5.7-blue)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115-green)
![Offline-First](https://img.shields.io/badge/Offline--First-100%25-brightgreen)
![Read-Only](https://img.shields.io/badge/Read--Only-Guaranteed-blueviolet)
![License](https://img.shields.io/badge/License-MIT-yellow)

**Offline-first, read-only local photo library for searching images by scene, mood, brightness, and color temperature.**

---

## Screenshots

| Gallery with Sidebar | Gallery Expanded (Sidebar Collapsed) |
|:---:|:---:|
| ![Gallery with Sidebar](docs/screenshots/gallery-sidebar.svg) | ![Gallery Expanded](docs/screenshots/gallery-expanded.svg) |

---

## Why MoodSift?

- **Mood-Driven Filtering** — Instant combination of semantic search with segmented **Luma** filters (`Dark / Medium / Bright`) and **Color Temperature** filters (`Cool / Neutral / Warm`).
- **Strictly Read-Only** — Never moves, renames, modifies, or deletes your original images. It reads your folders exactly as they are.
- **100% Offline & Lightweight** — No cloud, no subscriptions, no Docker required. Runs entirely on your machine with minimal resource usage.

---

## Key Features

- **Semantic search** by scene, object, color, or mood.
- **Instant segmented filter pills** for Favorites, Luma, and Temperature.
- **Multi-folder indexing** with per-folder open/remove controls.
- **Automatic scene tagging** + inline custom manual tags (`+` button).
- **Smooth collapsible sidebar** (`Ctrl+B` / `Cmd+B`) with persisted state and infinite scroll.
- **Double-click to open** images in your system viewer.
- **Right-click folder** to open in file manager or remove from index.

---

## Quick Start

### Requirements
- **Python 3.11+**
- **Node.js 18+** (for frontend build)

### Installation & Run

```bash
# Clone
git clone https://github.com/yourusername/moodsift.git
cd moodsift

# Python deps
python -m venv .venv
.venv/bin/pip install -e ".[dev]"

# Frontend build
npm ci
npm run build

# Run server
.venv/bin/python -m src.main
```

The server starts at **http://127.0.0.1:8000**.

> **WSL / Linux note:** The folder picker uses a native dialog. On headless systems, ensure `python3-tk` is installed, or simply type/paste the folder path manually in the sidebar input.

### Environment Variables (Optional)
| Variable | Purpose |
|----------|---------|
| `MOODSIFT_DATA_DIR` | Override default app data directory (index DB, thumbnails, model cache). |
| `MOODSIFT_PORT` | Change HTTP port (default 8000). |
| `HF_HUB_OFFLINE=1` | Force offline mode after models are cached. |

---

## Tech Stack & Architecture

| Layer | Technology |
|-------|------------|
| **Backend API** | FastAPI + uvicorn |
| **Search & Index** | SQLite FTS5 (WAL mode) + vector embeddings |
| **Visual Analysis** | Cactus Mirage (22 MB) + optional CLIP via fastembed |
| **Color Extraction** | Pillow (deterministic Luma / Temperature buckets) |
| **Frontend** | TypeScript (strict) + vanilla CSS, bundled via esbuild |
| **Build Output** | `src/web_ui/static/app.js` + `app.css` (served by FastAPI) |

**Frontend constraints:** No `innerHTML`, no inline styles, zero external CDNs. All icons are inline SVG. System fonts only (`system-ui`, `ui-monospace`).

---

## Privacy & Read-Only Guarantee

- **Your photos never leave your machine.** No telemetry, no network calls for search/indexing.
- **Database & thumbnails** live in the platform app data directory (configurable via `MOODSIFT_DATA_DIR`):
  - `index.sqlite3` — SQLite FTS5 + vector tables
  - `thumbnails/` — generated preview images
  - `models/` — cached vision/embedding models (~150 MB on first run)
- **Source folders are never written to.** The scanner is read-only by design.

---

## Development & Quality Gates

All commands must pass before committing:

```bash
# Python
python scripts/check_no_comments.py   # No prose comments in .py files
python -m pytest                      # Integration + unit tests
python -m ruff check src tests scripts
python -m mypy --strict src           # Strict type checking

# Frontend
npm run typecheck                     # tsc --noEmit
npm run lint                          # eslint (no innerHTML, no inline styles)
npm run build                         # esbuild -> src/web_ui/static/
```

The CI pipeline (`.github/workflows/ci.yml`) runs the full gate on every push.

---

## Roadmap (Future Ideas)

- **RAW preview** — Native thumbnails for `CR2`, `NEF`, `ARW`, `DNG` formats.
- **EXIF metadata panel** — Focal length, aperture, ISO, capture date overlay.
- **Find similar mood** — One-click "more like this" using embedding nearest-neighbors.

---

## License

MIT License — see `LICENSE` for details.