"""Filesystem paths under %LOCALAPPDATA%\\TammiAdder and single-instance lock."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from tammi_adder import APP_NAME


def get_app_data_dir(override: Path | str | None = None) -> Path:
    """Return the root application data directory under %LOCALAPPDATA%\\TammiAdder."""
    if override is not None:
        base = Path(override)
    elif env_dir := os.environ.get("TAMMI_ADDER_DATA_DIR"):
        base = Path(env_dir)
    else:
        local_app_data = os.environ.get("LOCALAPPDATA")
        if local_app_data:
            base = Path(local_app_data) / APP_NAME
        else:
            base = Path.home() / "AppData" / "Local" / APP_NAME
    base.mkdir(parents=True, exist_ok=True)
    return base


def get_profile_dir(base_dir: Path | str | None = None) -> Path:
    """Return the dedicated Playwright browser profile directory."""
    path = get_app_data_dir(base_dir) / "profile"
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_logs_dir(base_dir: Path | str | None = None) -> Path:
    """Return the directory for log files and UI failure artifacts."""
    path = get_app_data_dir(base_dir) / "logs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_db_dir(base_dir: Path | str | None = None) -> Path:
    """Return the directory for per-job SQLite databases."""
    path = get_app_data_dir(base_dir) / "db"
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_settings_path(base_dir: Path | str | None = None) -> Path:
    """Return the path to settings.json."""
    return get_app_data_dir(base_dir) / "settings.json"


def get_recent_sessions_path(base_dir: Path | str | None = None) -> Path:
    """Return the path to recent_sessions.json."""
    return get_app_data_dir(base_dir) / "recent_sessions.json"


def get_group_snapshots_path(base_dir: Path | str | None = None) -> Path:
    """Return the path to group_snapshots.json (per-group member count history)."""
    return get_app_data_dir(base_dir) / "group_snapshots.json"


def get_updates_dir(base_dir: Path | str | None = None) -> Path:
    """Return the directory for staged downloaded update packages."""
    path = get_app_data_dir(base_dir) / "updates"
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_lock_path(base_dir: Path | str | None = None) -> Path:
    """Return the path to the single-instance lock file."""
    return get_app_data_dir(base_dir) / "tammi_adder.lock"


def get_asset_path(filename: str) -> Path:
    """Resolve bundled UI asset path for both source runs and PyInstaller builds."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        bundled = Path(meipass) / "tammi_adder" / "assets" / filename
        if bundled.exists():
            return bundled
    return Path(__file__).resolve().parent / "assets" / filename


def get_webui_dir() -> Path:
    """Resolve bundled WebUI static directory for both source runs and PyInstaller builds."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        bundled = Path(meipass) / "tammi_adder" / "webui"
        if bundled.exists():
            return bundled
    return Path(__file__).resolve().parent / "webui"
