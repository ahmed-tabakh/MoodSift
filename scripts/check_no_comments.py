import argparse
import io
import tokenize
from collections.abc import Iterable
from pathlib import Path
from typing import cast

ALLOWED_PREFIXES = (
    "#!",
    "# -*- coding",
    "# coding",
    "# noqa",
    "# pragma: no cover",
    "# fmt:",
    "# ruff:",
)
BANNED_PREFIXES = ("# type: ignore",)


def _is_allowed(comment: str) -> bool:
    stripped = comment.strip()
    if stripped.startswith(BANNED_PREFIXES):
        return False
    return stripped.startswith(ALLOWED_PREFIXES)


def _comments_in_file(path: Path) -> list[tuple[int, str]]:
    source = path.read_text(encoding="utf-8")
    violations: list[tuple[int, str]] = []
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type == tokenize.COMMENT and not _is_allowed(token.string):
            violations.append((token.start[0], token.string.strip()))
    return violations


def _iter_files(roots: Iterable[Path]) -> Iterable[Path]:
    for root in roots:
        if root.is_file() and root.suffix == ".py":
            yield root
        elif root.is_dir():
            yield from sorted(root.rglob("*.py"))


def check_paths(roots: Iterable[Path]) -> list[tuple[Path, int, str]]:
    violations: list[tuple[Path, int, str]] = []
    for path in _iter_files(roots):
        for line, comment in _comments_in_file(path):
            violations.append((path, line, comment))
    return violations


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("paths", nargs="*", default=["src", "tests", "scripts"])
    args = parser.parse_args(argv)
    paths = cast(list[str], args.paths)
    violations = check_paths(Path(item) for item in paths)
    for path, line, comment in violations:
        print(f"{path}:{line}: {comment}")
    return 1 if violations else 0


if __name__ == "__main__":
    raise SystemExit(main())
