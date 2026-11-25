import asyncio
import os
import shutil
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from src.contracts.models import (
    CancelledPick,
    PickedFolder,
    PickerOutcome,
    PickerUnavailableReason,
    UnavailablePick,
)

DIALOG_TIMEOUT_SECONDS = 300
DIALOG_CANCEL_CODE = 1


def resolve_manual_path(value: str) -> Path | None:
    cleaned = value.strip()
    if not cleaned:
        return None
    candidate = Path(cleaned).expanduser()
    try:
        resolved = candidate.resolve()
    except OSError:
        return None
    if not resolved.is_dir():
        return None
    return resolved


def _unavailable(reason: PickerUnavailableReason) -> UnavailablePick:
    return UnavailablePick(reason=reason)


def _tk_failure_reason() -> PickerUnavailableReason:
    if sys.platform.startswith("linux") and not (
        os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
    ):
        return PickerUnavailableReason.NO_DISPLAY
    return PickerUnavailableReason.NO_DIALOG_TOOL


class NativeFolderPicker:
    def __init__(self) -> None:
        self._executor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="moodsift-folder-picker"
        )
        self._lock = threading.Lock()

    async def pick(self, initial_dir: Path | None = None) -> PickerOutcome:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(self._executor, self.pick_folder, initial_dir)

    def pick_folder(self, initial_dir: Path | None = None) -> PickerOutcome:
        with self._lock:
            return self._pick(initial_dir)

    def close(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=True)

    def _pick(self, initial_dir: Path | None) -> PickerOutcome:
        tk_result = self._pick_with_tk(initial_dir)
        if not isinstance(tk_result, UnavailablePick):
            return tk_result
        dialog_result = self._pick_with_dialog_command(initial_dir)
        if not isinstance(dialog_result, UnavailablePick):
            return dialog_result
        if tk_result.reason == PickerUnavailableReason.NO_TK:
            return tk_result
        if dialog_result.reason == PickerUnavailableReason.NO_DISPLAY:
            return dialog_result
        return tk_result

    def _pick_with_tk(self, initial_dir: Path | None) -> PickerOutcome:
        try:
            import tkinter
            from tkinter import filedialog
        except ImportError:
            return _unavailable(PickerUnavailableReason.NO_TK)
        try:
            window = tkinter.Tk()
        except tkinter.TclError:
            return _unavailable(_tk_failure_reason())
        try:
            window.withdraw()
            window.attributes("-topmost", True)
            selected = filedialog.askdirectory(
                initialdir="" if initial_dir is None else str(initial_dir),
                mustexist=True,
            )
        except tkinter.TclError:
            return _unavailable(_tk_failure_reason())
        finally:
            window.destroy()
        if not selected:
            return CancelledPick()
        resolved = resolve_manual_path(selected)
        if resolved is None:
            return CancelledPick()
        return PickedFolder(path=resolved)

    def _pick_with_dialog_command(self, initial_dir: Path | None) -> PickerOutcome:
        if not sys.platform.startswith("linux"):
            return _unavailable(PickerUnavailableReason.NO_DIALOG_TOOL)
        candidates = (
            (["--file-selection", "--directory"], True),
            (["--getexistingdirectory"], False),
        )
        executables = ("zenity", "kdialog")
        found = False
        for executable_name, (arguments, needs_filename) in zip(
            executables, candidates, strict=True
        ):
            executable = shutil.which(executable_name)
            if executable is None:
                continue
            found = True
            command = [executable, *arguments]
            if initial_dir is not None:
                if needs_filename:
                    command.append(f"--filename={initial_dir}/")
                else:
                    command.append(str(initial_dir))
            result = self._run_dialog(command)
            if not isinstance(result, UnavailablePick):
                return result
        if found:
            return _unavailable(PickerUnavailableReason.NO_DISPLAY)
        return _unavailable(PickerUnavailableReason.NO_DIALOG_TOOL)

    def _run_dialog(self, command: list[str]) -> PickerOutcome:
        try:
            completed = subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=DIALOG_TIMEOUT_SECONDS,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return _unavailable(PickerUnavailableReason.NO_DIALOG_TOOL)
        if completed.returncode != 0:
            errors = (completed.stderr or "").lower()
            if "cannot open display" in errors:
                return _unavailable(PickerUnavailableReason.NO_DISPLAY)
            if completed.returncode == DIALOG_CANCEL_CODE:
                return CancelledPick()
            return _unavailable(PickerUnavailableReason.NO_DIALOG_TOOL)
        if not completed.stdout.strip():
            return CancelledPick()
        resolved = resolve_manual_path(completed.stdout)
        if resolved is None:
            return CancelledPick()
        return PickedFolder(path=resolved)
