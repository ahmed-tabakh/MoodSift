import shutil
import subprocess
import sys
import types
from collections.abc import Iterator
from pathlib import Path

import pytest
from pydantic import TypeAdapter, ValidationError

from src.contracts.models import (
    CancelledPick,
    PickedFolder,
    PickerOutcome,
    PickerUnavailableReason,
    UnavailablePick,
)
from src.folder_scanner.picker import NativeFolderPicker


class FakeTclError(Exception):
    pass


class FakeWindow:
    def withdraw(self) -> None:
        return None

    def attributes(self, *args: object) -> None:
        return None

    def destroy(self) -> None:
        return None


def fake_tkinter() -> types.ModuleType:
    module = types.ModuleType("tkinter")
    module.TclError = FakeTclError
    dialog = types.ModuleType("tkinter.filedialog")
    module.filedialog = dialog
    module.Tk = lambda: FakeWindow()
    return module


@pytest.fixture
def native_picker() -> Iterator[NativeFolderPicker]:
    instance = NativeFolderPicker()
    yield instance
    instance.close()


def install_tkinter(
    monkeypatch: pytest.MonkeyPatch, module: types.ModuleType
) -> None:
    monkeypatch.setitem(sys.modules, "tkinter", module)
    monkeypatch.setitem(sys.modules, "tkinter.filedialog", module.filedialog)


def test_tk_returns_picked_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    module = fake_tkinter()
    module.filedialog.askdirectory = lambda **kwargs: str(tmp_path)
    install_tkinter(monkeypatch, module)
    result = NativeFolderPicker()._pick_with_tk(None)
    assert isinstance(result, PickedFolder)
    assert result.path == tmp_path.resolve()


def test_tk_empty_selection_is_cancelled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    module = fake_tkinter()
    module.filedialog.askdirectory = lambda **kwargs: ""
    install_tkinter(monkeypatch, module)
    result = NativeFolderPicker()._pick_with_tk(None)
    assert isinstance(result, CancelledPick)


def test_missing_tkinter_reports_no_tk(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "tkinter", None)
    result = NativeFolderPicker()._pick_with_tk(None)
    assert isinstance(result, UnavailablePick)
    assert result.reason == PickerUnavailableReason.NO_TK


def test_tk_without_display_reports_no_display(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = fake_tkinter()

    def fail() -> FakeWindow:
        raise FakeTclError("no display")

    module.Tk = fail
    install_tkinter(monkeypatch, module)
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    result = NativeFolderPicker()._pick_with_tk(None)
    assert isinstance(result, UnavailablePick)
    assert result.reason == PickerUnavailableReason.NO_DISPLAY


def test_tk_failure_with_display_reports_dialog_tool(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = fake_tkinter()

    def fail() -> FakeWindow:
        raise FakeTclError("broken tk")

    module.Tk = fail
    install_tkinter(monkeypatch, module)
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setenv("DISPLAY", ":0")
    result = NativeFolderPicker()._pick_with_tk(None)
    assert isinstance(result, UnavailablePick)
    assert result.reason == PickerUnavailableReason.NO_DIALOG_TOOL


def test_dialog_tools_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(shutil, "which", lambda name: None)
    result = NativeFolderPicker()._pick_with_dialog_command(None)
    assert isinstance(result, UnavailablePick)
    assert result.reason == PickerUnavailableReason.NO_DIALOG_TOOL


def test_dialog_cancel_code(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda command, **kwargs: subprocess.CompletedProcess(command, 1, "", ""),
    )
    result = NativeFolderPicker()._run_dialog(["zenity"])
    assert isinstance(result, CancelledPick)


def test_dialog_success_returns_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda command, **kwargs: subprocess.CompletedProcess(
            command, 0, str(tmp_path), ""
        ),
    )
    result = NativeFolderPicker()._run_dialog(["zenity"])
    assert isinstance(result, PickedFolder)
    assert result.path == tmp_path.resolve()


def test_dialog_display_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda command, **kwargs: subprocess.CompletedProcess(
            command, 1, "", "cannot open display: :0"
        ),
    )
    result = NativeFolderPicker()._run_dialog(["zenity"])
    assert isinstance(result, UnavailablePick)
    assert result.reason == PickerUnavailableReason.NO_DISPLAY


def test_pick_falls_back_to_dialog(
    native_picker: NativeFolderPicker, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        native_picker,
        "_pick_with_tk",
        lambda initial: UnavailablePick(reason=PickerUnavailableReason.NO_TK),
    )
    monkeypatch.setattr(
        native_picker, "_pick_with_dialog_command", lambda initial: CancelledPick()
    )
    result = native_picker.pick_folder()
    assert isinstance(result, CancelledPick)


def test_pick_prefers_no_tk_hint(
    native_picker: NativeFolderPicker, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        native_picker,
        "_pick_with_tk",
        lambda initial: UnavailablePick(reason=PickerUnavailableReason.NO_TK),
    )
    monkeypatch.setattr(
        native_picker,
        "_pick_with_dialog_command",
        lambda initial: UnavailablePick(
            reason=PickerUnavailableReason.NO_DIALOG_TOOL
        ),
    )
    result = native_picker.pick_folder()
    assert isinstance(result, UnavailablePick)
    assert result.reason == PickerUnavailableReason.NO_TK


def test_pick_prefers_no_display_from_dialog(
    native_picker: NativeFolderPicker, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        native_picker,
        "_pick_with_tk",
        lambda initial: UnavailablePick(
            reason=PickerUnavailableReason.NO_DIALOG_TOOL
        ),
    )
    monkeypatch.setattr(
        native_picker,
        "_pick_with_dialog_command",
        lambda initial: UnavailablePick(
            reason=PickerUnavailableReason.NO_DISPLAY
        ),
    )
    result = native_picker.pick_folder()
    assert isinstance(result, UnavailablePick)
    assert result.reason == PickerUnavailableReason.NO_DISPLAY


def test_picker_outcome_discriminator(tmp_path: Path) -> None:
    adapter = TypeAdapter(PickerOutcome)
    picked = adapter.validate_python({"status": "picked", "path": str(tmp_path)})
    assert isinstance(picked, PickedFolder)
    with pytest.raises(ValidationError):
        adapter.validate_python({"status": "unknown"})
