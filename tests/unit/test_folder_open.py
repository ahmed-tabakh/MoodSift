import subprocess
from pathlib import Path

import pytest

from src.app import folder_open


def make_image(tmp_path: Path) -> Path:
    path = tmp_path / "image.jpg"
    path.write_bytes(b"data")
    return path


def test_windows_selects_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = make_image(tmp_path)
    monkeypatch.setattr(folder_open.sys, "platform", "win32")
    calls: list[list[str]] = []

    def fake_popen(command: list[str], **kwargs: object) -> object:
        calls.append(list(command))
        return object()

    monkeypatch.setattr(folder_open.subprocess, "Popen", fake_popen)
    assert folder_open.open_in_file_manager(path) is True
    assert calls == [["explorer", f"/select,{path}"]]


def test_macos_reveals_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = make_image(tmp_path)
    monkeypatch.setattr(folder_open.sys, "platform", "darwin")
    calls: list[list[str]] = []

    def fake_popen(command: list[str], **kwargs: object) -> object:
        calls.append(list(command))
        return object()

    monkeypatch.setattr(folder_open.subprocess, "Popen", fake_popen)
    assert folder_open.open_in_file_manager(path) is True
    assert calls == [["open", "-R", str(path)]]


def test_linux_opens_parent_on_success(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = make_image(tmp_path)
    monkeypatch.setattr(folder_open.sys, "platform", "linux")
    monkeypatch.setattr(folder_open, "_is_wsl", lambda: False)
    calls: list[list[str]] = []

    def fake_run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        calls.append(list(command))
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(folder_open.subprocess, "run", fake_run)
    assert folder_open.open_in_file_manager(path) is True
    assert calls == [["xdg-open", str(tmp_path)]]


def test_linux_reports_failure_exit_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = make_image(tmp_path)
    monkeypatch.setattr(folder_open.sys, "platform", "linux")
    monkeypatch.setattr(folder_open, "_is_wsl", lambda: False)

    def fake_run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(command, 3, "", "no method available")

    monkeypatch.setattr(folder_open.subprocess, "run", fake_run)
    assert folder_open.open_in_file_manager(path) is False


def test_linux_reports_launch_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = make_image(tmp_path)
    monkeypatch.setattr(folder_open.sys, "platform", "linux")
    monkeypatch.setattr(folder_open, "_is_wsl", lambda: False)

    def fake_run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        raise OSError("missing binary")

    monkeypatch.setattr(folder_open.subprocess, "run", fake_run)
    assert folder_open.open_in_file_manager(path) is False


def test_wsl_selects_file_on_windows_mount(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = make_image(tmp_path)
    monkeypatch.setattr(folder_open.sys, "platform", "linux")
    monkeypatch.setattr(folder_open, "_is_wsl", lambda: True)
    monkeypatch.setattr(folder_open, "_is_windows_mount", lambda candidate: True)
    monkeypatch.setattr(
        folder_open, "_windows_path", lambda candidate: r"C:\Images\image.jpg"
    )
    calls: list[list[str]] = []

    def fake_popen(command: list[str], **kwargs: object) -> object:
        calls.append(list(command))
        return object()

    monkeypatch.setattr(folder_open.subprocess, "Popen", fake_popen)
    assert folder_open.open_in_file_manager(path) is True
    assert calls == [["explorer.exe", r"/select,C:\Images\image.jpg"]]


def test_wsl_falls_back_to_parent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = make_image(tmp_path)
    monkeypatch.setattr(folder_open.sys, "platform", "linux")
    monkeypatch.setattr(folder_open, "_is_wsl", lambda: True)
    monkeypatch.setattr(folder_open, "_is_windows_mount", lambda candidate: False)

    def fake_windows_path(candidate: Path) -> str | None:
        if candidate == path:
            return None
        return r"C:\Images"

    monkeypatch.setattr(folder_open, "_windows_path", fake_windows_path)
    calls: list[list[str]] = []

    def fake_popen(command: list[str], **kwargs: object) -> object:
        calls.append(list(command))
        return object()

    monkeypatch.setattr(folder_open.subprocess, "Popen", fake_popen)
    assert folder_open.open_in_file_manager(path) is True
    assert calls == [["explorer.exe", r"C:\Images"]]


def test_wsl_falls_back_to_xdg(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = make_image(tmp_path)
    monkeypatch.setattr(folder_open.sys, "platform", "linux")
    monkeypatch.setattr(folder_open, "_is_wsl", lambda: True)
    monkeypatch.setattr(folder_open, "_is_windows_mount", lambda candidate: True)
    monkeypatch.setattr(folder_open, "_windows_path", lambda candidate: None)
    calls: list[list[str]] = []

    def fake_run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        calls.append(list(command))
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(folder_open.subprocess, "run", fake_run)
    assert folder_open.open_in_file_manager(path) is True
    assert calls == [["xdg-open", str(tmp_path)]]


def test_missing_path_is_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(folder_open.sys, "platform", "win32")
    assert folder_open.open_in_file_manager(tmp_path / "missing.jpg") is False


def test_windows_mount_detection() -> None:
    assert folder_open._is_windows_mount(Path("/mnt/c/Users/me/Pictures")) is True
    assert folder_open._is_windows_mount(Path("/home/me/Pictures")) is False
    assert folder_open._is_windows_mount(Path("/mnt/wslg")) is False


def test_windows_path_uses_wslpath(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(folder_open.shutil, "which", lambda name: "/usr/bin/wslpath")
    monkeypatch.setattr(
        folder_open.subprocess,
        "run",
        lambda command, **kwargs: subprocess.CompletedProcess(
            command, 0, "C:\\Images\\image.jpg\n", ""
        ),
    )
    assert folder_open._windows_path(Path("/mnt/c/Images/image.jpg")) == (
        "C:\\Images\\image.jpg"
    )


def test_windows_path_returns_none_without_wslpath(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(folder_open.shutil, "which", lambda name: None)
    assert folder_open._windows_path(Path("/mnt/c/Images/image.jpg")) is None


def test_open_image_windows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = make_image(tmp_path)
    monkeypatch.setattr(folder_open.sys, "platform", "win32")
    calls: list[list[str]] = []

    def fake_popen(command: list[str], **kwargs: object) -> object:
        calls.append(list(command))
        return object()

    monkeypatch.setattr(folder_open.subprocess, "Popen", fake_popen)
    assert folder_open.open_image(path) is True
    assert calls == [["cmd.exe", "/c", "start", "", f'"{path}"']]


def test_open_image_macos(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = make_image(tmp_path)
    monkeypatch.setattr(folder_open.sys, "platform", "darwin")
    calls: list[list[str]] = []

    def fake_popen(command: list[str], **kwargs: object) -> object:
        calls.append(list(command))
        return object()

    monkeypatch.setattr(folder_open.subprocess, "Popen", fake_popen)
    assert folder_open.open_image(path) is True
    assert calls == [["open", str(path)]]


def test_open_image_linux(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = make_image(tmp_path)
    monkeypatch.setattr(folder_open.sys, "platform", "linux")
    monkeypatch.setattr(folder_open, "_is_wsl", lambda: False)
    calls: list[list[str]] = []

    def fake_popen(command: list[str], **kwargs: object) -> object:
        calls.append(list(command))
        return object()

    monkeypatch.setattr(folder_open.subprocess, "Popen", fake_popen)
    assert folder_open.open_image(path) is True
    assert calls == [["xdg-open", str(path)]]


def test_open_image_wsl_windows_mount(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = make_image(tmp_path)
    monkeypatch.setattr(folder_open.sys, "platform", "linux")
    monkeypatch.setattr(folder_open, "_is_wsl", lambda: True)
    monkeypatch.setattr(folder_open, "_is_windows_mount", lambda candidate: True)
    monkeypatch.setattr(
        folder_open, "_windows_path", lambda candidate: r"C:\Images\image.jpg"
    )
    calls: list[list[str]] = []

    def fake_popen(command: list[str], **kwargs: object) -> object:
        calls.append(list(command))
        return object()

    monkeypatch.setattr(folder_open.subprocess, "Popen", fake_popen)
    assert folder_open.open_image(path) is True
    assert calls == [["cmd.exe", "/c", "start", "", r'"C:\Images\image.jpg"']]


def test_open_image_wsl_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = make_image(tmp_path)
    monkeypatch.setattr(folder_open.sys, "platform", "linux")
    monkeypatch.setattr(folder_open, "_is_wsl", lambda: True)
    monkeypatch.setattr(folder_open, "_is_windows_mount", lambda candidate: False)
    calls: list[list[str]] = []

    def fake_popen(command: list[str], **kwargs: object) -> object:
        calls.append(list(command))
        return object()

    monkeypatch.setattr(folder_open.subprocess, "Popen", fake_popen)
    assert folder_open.open_image(path) is True
    assert calls == [["xdg-open", str(path)]]


def test_open_image_missing_file(tmp_path: Path) -> None:
    missing = tmp_path / "missing.jpg"
    assert folder_open.open_image(missing) is False


def test_open_folder_windows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "folder"
    folder.mkdir()
    monkeypatch.setattr(folder_open.sys, "platform", "win32")
    calls: list[list[str]] = []

    def fake_popen(command: list[str], **kwargs: object) -> object:
        calls.append(list(command))
        return object()

    monkeypatch.setattr(folder_open.subprocess, "Popen", fake_popen)
    assert folder_open.open_folder(folder) is True
    assert calls == [["explorer", str(folder)]]


def test_open_folder_macos(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "folder"
    folder.mkdir()
    monkeypatch.setattr(folder_open.sys, "platform", "darwin")
    calls: list[list[str]] = []

    def fake_popen(command: list[str], **kwargs: object) -> object:
        calls.append(list(command))
        return object()

    monkeypatch.setattr(folder_open.subprocess, "Popen", fake_popen)
    assert folder_open.open_folder(folder) is True
    assert calls == [["open", str(folder)]]


def test_open_folder_linux(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "folder"
    folder.mkdir()
    monkeypatch.setattr(folder_open.sys, "platform", "linux")
    monkeypatch.setattr(folder_open, "_is_wsl", lambda: False)
    calls: list[list[str]] = []

    def fake_popen(command: list[str], **kwargs: object) -> object:
        calls.append(list(command))
        return object()

    monkeypatch.setattr(folder_open.subprocess, "Popen", fake_popen)
    assert folder_open.open_folder(folder) is True
    assert calls == [["xdg-open", str(folder)]]


def test_open_folder_wsl_windows_mount(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "folder"
    folder.mkdir()
    monkeypatch.setattr(folder_open.sys, "platform", "linux")
    monkeypatch.setattr(folder_open, "_is_wsl", lambda: True)
    monkeypatch.setattr(folder_open, "_is_windows_mount", lambda candidate: True)
    monkeypatch.setattr(
        folder_open, "_windows_path", lambda candidate: r"C:\Images"
    )
    calls: list[list[str]] = []

    def fake_popen(command: list[str], **kwargs: object) -> object:
        calls.append(list(command))
        return object()

    monkeypatch.setattr(folder_open.subprocess, "Popen", fake_popen)
    assert folder_open.open_folder(folder) is True
    assert calls == [["explorer.exe", r"C:\Images"]]


def test_open_folder_missing(tmp_path: Path) -> None:
    missing = tmp_path / "missing"
    assert folder_open.open_folder(missing) is False
