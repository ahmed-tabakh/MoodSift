# Work Log

## 2026-11-18 — Project bootstrap

Decisions:

- MoodSift lives in its own repository at `moodsift/`.
- Target platforms are Windows and Linux.
- Duplicate image paths appear as separate gallery cards and share analysis and embeddings by SHA-256.
- Models are downloaded on first run into the application data directory. Offline mode is supported after provisioning.
- English search scope in v1.

Execution order:

1. Ticket 1.1
2. Ticket 2.1
3. Ticket 1.2
4. Ticket 0.1
5. Ticket 2.2
6. Ticket 2.3
7. Ticket 3.1
8. Ticket 3.2
9. Ticket 4.1

## 2026-11-18 — Tickets 1.1, 2.1, 1.2, 0.1 harness, 2.2, 2.3

Completed:

- Strict contracts, ports, migrations, SQLite repository, color extractor, Mirage adapter.
- Real Cactus Mirage API verified: `cactus.Mirage().describe(path)` returns `scene`, `objects`, `reasoning`; the adapter transforms that shape into `VisionAnalysisSuccess`.
- Real fastembed API verified: `ImageEmbedding` and `TextEmbedding` with `Qdrant/clip-ViT-B-32-vision` and `Qdrant/clip-ViT-B-32-text`, 512 dimensions.
- Phase 0 harness with filename, FTS5, CLIP, and hybrid pipelines plus the synthetic 10k latency probe.
- Scanner symlink escape rejection, hidden/partial skipping, and fingerprint checks before hashing.
- Native folder picker with tkinter and Linux zenity/kdialog fallback, running off the event loop.
- Indexing pipeline with content-addressed cache reuse, metadata-only upgrade, duplicate-path preservation, offline-root preservation, annotation retention, and reconciliation.
- Hybrid search with RRF normalization and recent-browse fallback.

Open:

- Phase 0 gate requires real `benchmark/images/` and 35 annotated queries.
- Model provisioning into the app data directory and `HF_HUB_OFFLINE=1` verification with the real fastembed download.
- Final Phase 4 audit on target hardware.

## 2026-11-18 — Tickets 3.1, 3.2, and audit groundwork

Completed:

- Single-instance lock in the app data directory.
- Loopback-only server with disabled docs and OpenAPI routes.
- Host, Origin, and `Sec-Fetch-Site` validation plus HttpOnly SameSite=Strict session cookie.
- CSP, Referrer-Policy, nosniff, CORP, COOP, and Permissions-Policy headers.
- Thumbnails keyed by SHA-256 and clamped max dimension with a 40MP source ceiling.
- Parent-folder commands for Windows, macOS, and Linux without a shell.
- Search, scan, roots, annotations, folder pick, provisioning, open-folder, and clear endpoints.
- Background scan runner with pollable status.
- Offline TypeScript gallery with debounced AbortController search, filters, chips, inline tag editing, favorites, lazy images, folder manager, scan progress, and clear confirmation.
- Read-only audit test snapshots mtime and SHA-256 before and after indexing, thumbnails, search, and annotation.

Verification:

- 112 pytest tests pass.
- `ruff`, `mypy --strict`, `check_no_comments.py`, `tsc --noEmit`, ESLint, and the esbuild bundle pass.
- `pytest` emits a Starlette deprecation warning about `httpx`; tests still pass.


