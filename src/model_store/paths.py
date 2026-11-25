import os
import sys
from pathlib import Path

APP_NAME = "MoodSift"
LINUX_APP_NAME = "moodsift"


def app_data_dir() -> Path:
    override = os.environ.get("MOODSIFT_DATA_DIR")
    if override:
        return Path(override).expanduser()
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA")
        if base:
            return Path(base) / APP_NAME
        return Path.home() / "AppData" / "Local" / APP_NAME
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_NAME
    base = os.environ.get("XDG_DATA_HOME")
    if base:
        return Path(base) / LINUX_APP_NAME
    return Path.home() / ".local" / "share" / LINUX_APP_NAME


def models_dir() -> Path:
    override = os.environ.get("MOODSIFT_MODEL_DIR")
    if override:
        return Path(override).expanduser()
    return app_data_dir() / "models"


def database_path() -> Path:
    return app_data_dir() / "moodsift.sqlite3"


def thumbnails_dir() -> Path:
    return app_data_dir() / "thumbnails"


def lock_path() -> Path:
    return app_data_dir() / "moodsift.lock"
