from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover - dependency is listed in requirements.
    load_dotenv = None


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


def _env_int(name: str, default: int) -> int:
    value = os.getenv(name)
    if value is None:
        return default
    try:
        return int(value)
    except ValueError:
        return default


@dataclass(frozen=True)
class AppSettings:
    app_name: str
    app_env: str
    base_dir: Path
    data_dir: Path
    exports_dir: Path
    logs_dir: Path
    assets_dir: Path
    db_filename: str
    log_filename: str
    default_source: str
    ui_refresh_ms: int
    default_global_toggle_hotkey: str
    default_global_stop_hotkey: str
    default_overlay_hotkey: str

    @property
    def database_path(self) -> Path:
        return self.data_dir / self.db_filename

    @property
    def log_path(self) -> Path:
        return self.logs_dir / self.log_filename

    def ensure_directories(self) -> None:
        for directory in (self.data_dir, self.exports_dir, self.logs_dir, self.assets_dir):
            directory.mkdir(parents=True, exist_ok=True)


def load_settings() -> AppSettings:
    base_dir = _base_dir()
    env_path = base_dir / ".env"
    if load_dotenv and env_path.exists():
        load_dotenv(env_path)

    data_dir = Path(os.getenv("DATA_DIR", base_dir / "data")).resolve()
    exports_dir = Path(os.getenv("EXPORTS_DIR", base_dir / "exports")).resolve()
    logs_dir = Path(os.getenv("LOGS_DIR", base_dir / "logs")).resolve()
    assets_dir = Path(os.getenv("ASSETS_DIR", base_dir / "assets")).resolve()

    return AppSettings(
        app_name=os.getenv("APP_NAME", "Auto Scroll & Copy Extractor"),
        app_env=os.getenv("APP_ENV", "production"),
        base_dir=base_dir,
        data_dir=data_dir,
        exports_dir=exports_dir,
        logs_dir=logs_dir,
        assets_dir=assets_dir,
        db_filename=os.getenv("DB_FILENAME", "auto_scroll_copy.db"),
        log_filename=os.getenv("LOG_FILENAME", "app.log"),
        default_source=os.getenv("DEFAULT_SOURCE", "desktop-source"),
        ui_refresh_ms=_env_int("UI_REFRESH_MS", 150),
        default_global_toggle_hotkey=os.getenv("DEFAULT_GLOBAL_TOGGLE_HOTKEY", "ctrl+alt+s"),
        default_global_stop_hotkey=os.getenv("DEFAULT_GLOBAL_STOP_HOTKEY", "ctrl+alt+x"),
        default_overlay_hotkey=os.getenv("DEFAULT_OVERLAY_HOTKEY", "ctrl+alt+o"),
    )
