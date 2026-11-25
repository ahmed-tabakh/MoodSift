# MoodSift v3 — Specification and Tickets

## Implementation Status

Tickets 1.1, 2.1, 1.2, 2.2, 2.3, 3.1, and 3.2 are implemented with pytest, mypy, Ruff, TypeScript, ESLint, and bundle checks passing. Ticket 0.1 provides the harness; running the gate still requires real images and 35 annotated queries. Ticket 4.1 audit coverage exists for the read-only invariant and security headers; complete it on target hardware after Phase 0 passes.

## Execution Order
The original plan listed Phase 0 before Phase 1. Phase 0 depends on the toolchain, contracts, SQLite FTS5 schema, and the Mirage and color adapters. The executable order is:

1. Ticket 1.1 — Toolchain, comment enforcers, strict contracts
2. Ticket 2.1 — Mirage adapter and ColorExtractor
3. Ticket 1.2 — SQLite FTS5, cache, embedding repository
4. Ticket 0.1 — Empirical benchmark and go/no-go gate
5. Ticket 2.2 — Folder scanner and native picker
6. Ticket 2.3 — Indexing pipeline, reconciler, hybrid search
7. Ticket 3.1 — Single-instance lock and hardened server
8. Ticket 3.2 — Offline TypeScript gallery
9. Ticket 4.1 — Read-only, security, and end-to-end audit

Phase 0 remains a gate. Do not start Phase 3 until the benchmark thresholds in `docs/BENCHMARK_PHASE0.md` are met.

## Phase 0 — Empirical Benchmark

### Ticket 0.1 — Benchmark Harness

- Load 150 to 300 real images and 35 annotated queries.
- Compare four pipelines:
  1. Filename and EXIF baseline
  2. Mirage tags plus SQLite FTS5
  3. CLIP image-text embeddings only
  4. Hybrid Mirage, FTS5, CLIP, and ColorProfile
- Record Success@10, MRR, tag precision, tag recall, tag coverage, fallback rate, p95 indexing, p95 search, peak RAM, database size, and malformed JSON rate.
- Measure a synthetic 10k-row corpus for search latency.
- Capture sanitized Mirage responses as fixtures.

Acceptance thresholds:

- Success@10 >= 0.70
- MRR >= 0.50
- p95 search <= 300ms
- p95 indexing <= 3.0s per image on target hardware
- Malformed JSON crash rate == 0%

If the gate fails, the fallback is English FTS5 plus deterministic color filters. Document the decision in `docs/BENCHMARK_PHASE0.md`.

## Phase 1 — Tooling, Contracts, Storage

### Ticket 1.1 — Toolchain and Contracts

- `pyproject.toml`, `package.json`, `tsconfig.json`, `eslint.config.js`.
- `scripts/check_no_comments.py` with Python `tokenize`.
- `src/contracts/models.py` and `src/contracts/ports.py`.
- Unit tests for impossible states: unordered bounding boxes, dominant color outside palette, vector dimension mismatch, extra fields, empty metadata tags.

### Ticket 1.2 — SQLite Repository

- WAL mode, `synchronous=NORMAL`, `busy_timeout=5000`, foreign keys.
- Tables: `library_roots`, `analysis_cache`, `content_embeddings`, `image_records`, `images_fts`.
- FTS5 columns: `manual_tags` weight 10, `scene_tags` weight 5, `object_labels` weight 4, `metadata_tags` weight 3, `reasoning` weight 1.
- Filters applied before top-k.
- `clear_records()` preserves roots. `wipe_all()` removes roots.
- FTS synchronization on record insert, annotation update, and delete.

## Phase 2 — Adapters and Use Cases

### Ticket 2.1 — Mirage and Color

- Singleton Cactus Mirage adapter with `CACTUS_TELEMETRY=0`.
- `-nan(ind)` sanitization before JSON parsing.
- Error taxonomy with model, decode, timeout, JSON, schema, IO, permission, and unsupported format states.
- Pillow color extractor with a 40MP ceiling, decompression bomb promotion, sRGB ICC conversion, alpha compositing, EXIF orientation, and a `ColorExtractionFailed` variant.

### Ticket 2.2 — Scanner

- Read-only directory walk.
- Symlink escape rejection.
- Hidden and partial file skip.
- mtime and size check before streaming SHA-256.
- Native folder picker off the event loop with manual path fallback.

### Ticket 2.3 — Pipeline, Reconciler, Search

- Cache analysis and embeddings independently by `sha256` and model version.
- Duplicate paths share inference but keep separate records.
- Metadata-only records upgrade when Mirage becomes available.
- Offline roots preserve records.
- Empty query uses `list_recent`.
- FTS and vector search run independently, then normalize RRF into `[0, 1]`.
- Pagination fetches `offset + limit * 5`.

## Phase 3 — Localhost UI

### Ticket 3.1 — Server

- Single-instance lock.
- Loopback binding only.
- Disabled docs, redoc, and openapi routes.
- HttpOnly, SameSite=Strict session cookie.
- Host and Origin validation.
- CSP, Referrer-Policy, and nosniff headers.
- Thumbnails keyed by `sha256` and max dimension.
- Parent-folder open with `explorer /select,`, `open -R`, or `xdg-open`.
- `clear_records()` endpoint that also removes thumbnail files.

### Ticket 3.2 — Gallery

- Offline TypeScript and CSS bundle.
- `textContent` only, no `innerHTML`.
- Debounced English search with `AbortController`.
- Favorites, brightness, temperature, and tag chips.
- Inline tag editor and favorite toggle.
- Lazy loaded grid.
- Folder manager with scan progress.
- Clear index confirmation.

## Phase 4 — Audit

### Ticket 4.1 — Read-Only, Security, E2E

- Snapshot mtime and SHA-256 of every image before and after indexing, thumbnails, search, and reconciliation.
- Assert no new files inside the library.
- Verify duplicate paths both appear.
- Verify metadata-only upgrade and cache invalidation by model version.
- Verify filters and normalized RRF.
- Verify cookie, Origin, path traversal, FTS injection, decompression bomb, and single-instance behavior.
- Verify no external network access after model provisioning.
- Run `check_no_comments.py`, `mypy --strict`, `tsc --noEmit`, ESLint, and pytest.
