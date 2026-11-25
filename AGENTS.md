# MoodSift Agent Rules

These rules are binding for every AI agent working in this repository at every stage: design, implementation, testing, and review.

## Rule 0 — Read-Only Filesystem, Offline Safety & Privacy

- Never move, rename, modify, or delete user image files.
- Set `os.environ["CACTUS_TELEMETRY"] = "0"` before importing `cactus`.
- Bundle all frontend CSS/JS locally with zero external CDNs.
- Enforce a single-instance file lock in the app data directory so two server processes never corrupt SQLite or thumbnail caches.
- If `Mirage` fails on a readable image, degrade gracefully to `MetadataOnlyAnalysis` (filename, folder, dimensions, EXIF) and upgrade the record automatically on a future scan once `Mirage` becomes available.
- Suppress uvicorn access and error path leakage in production logs.

## Rule 1 — No Prose Comments

- Never write inline explanatory comments (`#`, `//`, `/* */`) in Python or TypeScript source and test files.
- Tooling directives (`#!/usr/bin/env python`, `# noqa`, `# pragma: no cover`, `# fmt: off`, `# fmt: on`, `# fmt: skip`, `# ruff:`) are allowed.
- `# type: ignore` is banned. Use `mypy` module overrides for untyped third-party packages.
- Enforce with `scripts/check_no_comments.py` (`tokenize`) for Python and ESLint (`no-inline-comments` plus an AST comment rule) for TypeScript.

## Rule 2 — Reject Impossible States

- Enforce `mypy --strict` with the `pydantic.mypy` plugin in Python and `tsc --noEmit --strict` in TypeScript.
- Model all domain states with Pydantic `ConfigDict(extra="forbid", frozen=True)` and true `Annotated[Union[...], Field(discriminator="...")]`.
- Never use `Any` in domain types. Cast `json.loads` output to `object` and validate immediately through `TypeAdapter`.
- Never use free-text error strings. Use `StrEnum`.
- Never pair nullable fields with boolean flags.

## Rule 3 — Clean Feature Isolation & Ports

- Feature slices (`vision_mirage`, `color_extractor`, `sqlite_index`, `semantic_ranker`, `folder_scanner`, `web_ui`) must never import sibling features.
- Define all cross-feature interfaces as `typing.Protocol` definitions in `src/contracts/ports.py`.
- Orchestrate workflows exclusively in `src/app/`.
- Wire concrete implementations only in `src/main.py`.

## Rule 4 — De-slop & Cleanup Diff

- After passing tests for any ticket, inspect `git diff` to eliminate silent `try/except` blocks, flatten deep nesting via early returns, and remove dead code or unused imports.

## Rule 5 — Attack the Premise

- If any unit or integration test fails twice consecutively, stop modifying implementation code immediately.
- Log a root-cause hypothesis in `docs/WORK_LOG.md` before attempting a third fix.

## Project Context

- Product: a 100% local, read-only visual inspiration and wallpaper search gallery.
- English search scope in v1.
- Stack: Python 3.11+, FastAPI, uvicorn, SQLite FTS5 in WAL mode, Pillow, Pydantic, optional Cactus Mirage 22MB, optional CLIP embeddings.
- The library is read-only. Index data, thumbnails, and model caches live in the app data directory.
- External drives that are offline are marked unavailable. Their records are preserved.

## Required Commands

- `python scripts/check_no_comments.py`
- `python -m pytest`
- `python -m mypy --strict src`
- `npm run typecheck`
- `npm run lint`
- `npm run build`
