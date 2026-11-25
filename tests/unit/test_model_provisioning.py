import os
from pathlib import Path

import pytest

from src.model_store.paths import app_data_dir, database_path, models_dir, thumbnails_dir
from src.model_store.provisioning import ModelProvisioner


@pytest.fixture(autouse=True)
def isolate_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("HF_HUB_OFFLINE", raising=False)
    monkeypatch.delenv("HF_HUB_DISABLE_TELEMETRY", raising=False)
    monkeypatch.delenv("MOODSIFT_DATA_DIR", raising=False)
    monkeypatch.delenv("MOODSIFT_MODEL_DIR", raising=False)


def test_data_paths_honor_override(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    data = tmp_path / "appdata"
    monkeypatch.setenv("MOODSIFT_DATA_DIR", str(data))
    assert app_data_dir() == data
    assert database_path() == data / "moodsift.sqlite3"
    assert thumbnails_dir() == data / "thumbnails"
    assert models_dir() == data / "models"


def test_models_path_honors_preprovisioned_override(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    models = tmp_path / "preprovisioned"
    monkeypatch.setenv("MOODSIFT_DATA_DIR", str(tmp_path / "appdata"))
    monkeypatch.setenv("MOODSIFT_MODEL_DIR", str(models))
    assert models_dir() == models


def test_ensure_provisions_once_and_enables_offline(tmp_path: Path) -> None:
    cache_dir = tmp_path / "models"
    calls: list[Path] = []

    def loader(path: Path) -> None:
        calls.append(path)

    provisioner = ModelProvisioner(
        cache_dir=cache_dir, models=("model-a",), loader=loader
    )
    assert provisioner.status().state == "missing"

    first = provisioner.ensure()
    assert first.state == "provisioned"
    assert calls == [cache_dir]
    assert provisioner.marker_path.is_file()
    assert os.environ["HF_HUB_OFFLINE"] == "1"

    second = provisioner.ensure()
    assert second.state == "provisioned"
    assert calls == [cache_dir]


def test_ensure_reports_failure_without_marker(tmp_path: Path) -> None:
    def loader(path: Path) -> None:
        raise OSError("network down")

    provisioner = ModelProvisioner(
        cache_dir=tmp_path / "models", models=("model-a",), loader=loader
    )
    status = provisioner.ensure()
    assert status.state == "failed"
    assert provisioner.marker_path.exists() is False
    assert "HF_HUB_OFFLINE" not in os.environ


def test_changed_model_set_reprovisions(tmp_path: Path) -> None:
    calls: list[Path] = []

    def loader(path: Path) -> None:
        calls.append(path)

    cache_dir = tmp_path / "models"
    ModelProvisioner(
        cache_dir=cache_dir, models=("model-a",), loader=loader
    ).ensure()
    status = ModelProvisioner(
        cache_dir=cache_dir, models=("model-a", "model-b"), loader=loader
    ).ensure()
    assert status.state == "provisioned"
    assert len(calls) == 2


def test_corrupt_marker_reprovisions(tmp_path: Path) -> None:
    cache_dir = tmp_path / "models"
    cache_dir.mkdir(parents=True)
    (cache_dir / "provisioned.json").write_text("{", encoding="utf-8")
    calls: list[Path] = []

    def loader(path: Path) -> None:
        calls.append(path)

    status = ModelProvisioner(
        cache_dir=cache_dir, models=("model-a",), loader=loader
    ).ensure()
    assert status.state == "provisioned"
    assert len(calls) == 1


def test_preprovisioned_cache_layout_is_accepted(tmp_path: Path) -> None:
    cache_dir = tmp_path / "preprovisioned"
    (cache_dir / "models--model-a").mkdir(parents=True)
    (cache_dir / "models--model-b").mkdir(parents=True)
    calls: list[Path] = []

    def loader(path: Path) -> None:
        calls.append(path)

    provisioner = ModelProvisioner(
        cache_dir=cache_dir, models=("model-a", "model-b"), loader=loader
    )
    assert provisioner.status().state == "provisioned"
    assert provisioner.ensure().state == "provisioned"
    assert calls == []
    assert os.environ["HF_HUB_OFFLINE"] == "1"
