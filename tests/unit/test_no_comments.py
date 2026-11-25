from pathlib import Path

from scripts.check_no_comments import check_paths


def test_flags_prose_comment(tmp_path: Path) -> None:
    path = tmp_path / "bad.py"
    path.write_text("value = 1\n# explain the value\n", encoding="utf-8")
    assert check_paths([path]) == [(path, 2, "# explain the value")]


def test_allows_tooling_directives(tmp_path: Path) -> None:
    path = tmp_path / "good.py"
    path.write_text(
        "#!/usr/bin/env python\n"
        "# -*- coding: utf-8 -*-\n"
        "# noqa: E501\n"
        "# pragma: no cover\n"
        "# fmt: off\n"
        "# ruff: noqa\n"
        "value = 1\n",
        encoding="utf-8",
    )
    assert check_paths([path]) == []


def test_bans_type_ignore(tmp_path: Path) -> None:
    path = tmp_path / "bad.py"
    path.write_text("value = 1  # type: ignore[assignment]\n", encoding="utf-8")
    assert check_paths([path]) == [(path, 1, "# type: ignore[assignment]")]


def test_scans_directories(tmp_path: Path) -> None:
    nested = tmp_path / "package"
    nested.mkdir()
    path = nested / "bad.py"
    path.write_text("value = 1\n# nested comment\n", encoding="utf-8")
    assert check_paths([tmp_path]) == [(path, 2, "# nested comment")]
