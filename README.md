

# MoodSift

![Python](https://img.shields.io/badge/Python-3.11%2B-blue)
![TypeScript](https://img.shields.io/badge/TypeScript-5.7-blue)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115-green)
![Offline-First](https://img.shields.io/badge/Offline--First-100%25-brightgreen)
![Read-Only](https://img.shields.io/badge/Read--Only-Guaranteed-blueviolet)
![License](https://img.shields.io/badge/License-MIT-yellow)

**Offline-first, read-only local photo library for searching images by scene, mood, brightness, and color temperature.**

---

## Demo
<img width="1271" height="789" alt="image" src="https://github.com/user-attachments/assets/e34bd50f-5d34-4767-9184-2dd5a81fcb6e" />
<img width="1273" height="792" alt="image" src="https://github.com/user-attachments/assets/e08c6a53-96e7-4827-84a9-8fb10907cbac" />

<!-- Drag and drop demo.mp4 here in the GitHub web editor to replace this line -->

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
- **Per-folder quick actions** to open in your file manager or remove from index.

---

## Quick Start

### Requirements
- **Python 3.11+**
- **Node.js 18+** (for frontend build)

### Installation & Run

```bash
# Clone
git clone [https://github.com/yourusername/moodsift.git](https://github.com/yourusername/moodsift.git)
cd moodsift

# Python deps
python -m venv .venv
.venv/bin/pip install -e ".[dev]"

# Frontend build
npm ci
npm run build

# Run server
.venv/bin/python -m src.main![2026-11-27 16-43-57](https://github.com/user-attachments/assets/33213e1a-28df-41c6-ab6b-1471dfd1096b)

