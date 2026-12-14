"""Runtime paths shared by the server and a future packaged desktop build."""

from __future__ import annotations

import os
from pathlib import Path
import sys


APP_DATA_FOLDER = "LvLvShun"
IS_FROZEN = bool(getattr(sys, "frozen", False))


def _resource_root() -> Path:
    configured = os.environ.get("LVLVSHUN_RESOURCE_DIR", "").strip()
    if configured:
        return Path(configured).expanduser().resolve()
    bundled = getattr(sys, "_MEIPASS", "")
    if IS_FROZEN and bundled:
        return Path(bundled).resolve()
    return Path(__file__).resolve().parents[1]


def _data_root(resource_root: Path) -> Path:
    configured = os.environ.get("LVLVSHUN_DATA_DIR", "").strip()
    if configured:
        return Path(configured).expanduser().resolve()
    if IS_FROZEN and sys.platform == "win32":
        local_app_data = os.environ.get("LOCALAPPDATA", "").strip()
        base = Path(local_app_data) if local_app_data else Path.home() / "AppData" / "Local"
        return (base / APP_DATA_FOLDER / "data").resolve()
    return (resource_root / "data").resolve()


RESOURCE_ROOT = _resource_root()
DATA_ROOT = _data_root(RESOURCE_ROOT)

BASE_DIR = str(RESOURCE_ROOT)
DATA_DIR = str(DATA_ROOT)
TEMPLATE_DIR = str(RESOURCE_ROOT / "app" / "templates")
STATIC_DIR = str(RESOURCE_ROOT / "app" / "static")
DB_PATH = os.environ.get("LVLVSHUN_DB_PATH", str(DATA_ROOT / "lvlvshun.sqlite3"))
DRAWING_IMAGE_DIR = str(DATA_ROOT / "drawing_orders" / "images")
