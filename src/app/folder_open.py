import os
import shutil
import subprocess
import sys
from pathlib import Path

REVEAL_TIMEOUT_SECONDS = 3
WSL_DISTRO_ENV = "WSL_DISTRO_NAME"


def _open_with_cmd(path: Path) -> bool:
    converted = _windows_path(path)
    if converted is None:
        return False
    return _spawn(["cmd.exe", "/c", "start", "", f'"{converted}"'])


def _is_wsl() -> bool:
    if not sys.platform.startswith("linux"):
        return False
    if os.environ.get(WSL_DISTRO_ENV):
        return True
    try:
        release = Path("/proc/version").read_text(encoding="utf-8").lower()
    except OSError:
        return False
    return "microsoft" in release


def _is_windows_mount(path: Path) -> bool:
    parts = path.parts
    return (
        len(parts) >= 3
        and parts[0] in ("/", "\\")
        and parts[1] == "mnt"
        and len(parts[2]) == 1
        and parts[2].isalpha()
    )


def _windows_path(path: Path) -> str | None:
    if shutil.which("wslpath") is None:
        return None
    try:
        completed = subprocess.run(
            ["wslpath", "-w", str(path)],
            capture_output=True,
            text=True,
            timeout=REVEAL_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if completed.returncode != 0:
        return None
    converted = completed.stdout.strip()
    return converted or None


def _spawn(command: list[str]) -> bool:
    try:
        subprocess.Popen(
            command,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            shell=False,
        )
    except OSError:
        return False
    return True


def _open_with_explorer(target: Path, select: bool) -> bool:
    converted = _windows_path(target)
    if converted is None:
        return False
    argument = f"/select,{converted}" if select else converted
    return _spawn(["explorer.exe", argument])


def _open_with_xdg(path: Path) -> bool:
    try:
        completed = subprocess.run(
            ["xdg-open", str(path.parent)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=REVEAL_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return completed.returncode == 0


def open_in_file_manager(path: Path) -> bool:
    if not path.exists():
        return False
    if sys.platform == "win32":
        return _spawn(["explorer", f"/select,{path}"])
    if sys.platform == "darwin":
        return _spawn(["open", "-R", str(path)])
    if _is_wsl():
        if _is_windows_mount(path) and _open_with_explorer(path, select=True):
            return True
        if _open_with_explorer(path.parent, select=False):
            return True
        return _open_with_xdg(path)
    return _open_with_xdg(path)


def open_image(path: Path) -> bool:
    if not path.exists() or not path.is_file():
        return False
    if sys.platform == "win32":
        return _spawn(["cmd.exe", "/c", "start", "", f'"{path}"'])
    if sys.platform == "darwin":
        return _spawn(["open", str(path)])
    if _is_wsl():
        if _is_windows_mount(path):
            return _open_with_cmd(path)
        return _spawn(["xdg-open", str(path)])
    return _spawn(["xdg-open", str(path)])


def open_folder(path: Path) -> bool:
    if not path.exists() or not path.is_dir():
        return False
    if sys.platform == "win32":
        return _spawn(["explorer", str(path)])
    if sys.platform == "darwin":
        return _spawn(["open", str(path)])
    if _is_wsl():
        if _is_windows_mount(path):
            return _open_with_explorer(path, select=False)
        return _spawn(["xdg-open", str(path)])
    return _spawn(["xdg-open", str(path)])
