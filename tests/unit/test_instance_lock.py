from pathlib import Path

from src.app.instance_lock import InstanceLock


def test_lock_is_exclusive(tmp_path: Path) -> None:
    lock_path = tmp_path / "moodsift.lock"
    first = InstanceLock(lock_path)
    second = InstanceLock(lock_path)
    assert first.acquire() is True
    assert first.acquire() is True
    assert second.acquire() is False
    first.release()
    assert second.acquire() is True
    second.release()


def test_context_manager_releases(tmp_path: Path) -> None:
    lock_path = tmp_path / "moodsift.lock"
    with InstanceLock(lock_path) as acquired:
        assert acquired is True
    with InstanceLock(lock_path) as acquired:
        assert acquired is True
