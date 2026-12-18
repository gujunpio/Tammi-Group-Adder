"""Configuration defaults, presets, and JSON persistence."""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from tammi_adder.paths import get_settings_path

logger = logging.getLogger(__name__)

CURRENT_CONFIG_VERSION = 2
DEFAULT_UPDATE_URL = "https://api.github.com/repos/gujunpio/Tammi-Group-Adder/releases/latest"


@dataclass
class ProactiveQuotaConfig:
    """Optional proactive pacing quota before hitting Tammi's silent search limit."""

    enabled: bool = False
    max_lookups: int = 40
    per_minutes: int = 60


@dataclass
class AppConfig:
    """All tunable runtime configuration values."""

    browser_channel: str = "chrome"
    tammi_url: str = "https://tammi.vn/chat"

    lookup_delay_sec: tuple[float, float] = (2.0, 4.5)
    typing_delay_ms: tuple[int, int] = (40, 120)
    empty_confirm_ms: int = 1200
    lookup_timeout_sec: float = 8.0
    add_batch_size: int = 10
    batch_rest_sec: tuple[float, float] = (20.0, 60.0)

    window_size: int = 30
    min_hit_rate: float = 0.10
    miss_streak_trigger: int = 40
    cooldown_minutes: int = 15
    auto_resume: bool = True

    proactive_quota: ProactiveQuotaConfig = field(default_factory=ProactiveQuotaConfig)
    daily_cap_lookups: int = 0
    preset: str = "balanced"
    update_url: str = DEFAULT_UPDATE_URL
    skip_webview2_prompt: bool = False
    config_version: int = CURRENT_CONFIG_VERSION

    def to_dict(self) -> dict[str, Any]:
        """Serialize configuration to a JSON-compatible dictionary."""
        data = asdict(self)
        data["lookup_delay_sec"] = list(self.lookup_delay_sec)
        data["typing_delay_ms"] = list(self.typing_delay_ms)
        data["batch_rest_sec"] = list(self.batch_rest_sec)
        return data

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> AppConfig:
        """Deserialize configuration from a dictionary, ignoring unknown keys."""
        defaults = cls()
        quota_raw = raw.get("proactive_quota")
        if isinstance(quota_raw, dict):
            quota = ProactiveQuotaConfig(
                enabled=bool(quota_raw.get("enabled", defaults.proactive_quota.enabled)),
                max_lookups=int(quota_raw.get("max_lookups", defaults.proactive_quota.max_lookups)),
                per_minutes=int(quota_raw.get("per_minutes", defaults.proactive_quota.per_minutes)),
            )
        else:
            quota = ProactiveQuotaConfig()

        def _pair_float(key: str, default: tuple[float, float]) -> tuple[float, float]:
            val = raw.get(key)
            if isinstance(val, (list, tuple)) and len(val) == 2:
                return (float(val[0]), float(val[1]))
            return default

        def _pair_int(key: str, default: tuple[int, int]) -> tuple[int, int]:
            val = raw.get(key)
            if isinstance(val, (list, tuple)) and len(val) == 2:
                return (int(val[0]), int(val[1]))
            return default

        return cls(
            browser_channel=str(raw.get("browser_channel", defaults.browser_channel)),
            tammi_url=str(raw.get("tammi_url", defaults.tammi_url)),
            lookup_delay_sec=_pair_float("lookup_delay_sec", defaults.lookup_delay_sec),
            typing_delay_ms=_pair_int("typing_delay_ms", defaults.typing_delay_ms),
            empty_confirm_ms=int(raw.get("empty_confirm_ms", defaults.empty_confirm_ms)),
            lookup_timeout_sec=float(raw.get("lookup_timeout_sec", defaults.lookup_timeout_sec)),
            add_batch_size=int(raw.get("add_batch_size", defaults.add_batch_size)),
            batch_rest_sec=_pair_float("batch_rest_sec", defaults.batch_rest_sec),
            window_size=int(raw.get("window_size", defaults.window_size)),
            min_hit_rate=float(raw.get("min_hit_rate", defaults.min_hit_rate)),
            miss_streak_trigger=int(raw.get("miss_streak_trigger", defaults.miss_streak_trigger)),
            cooldown_minutes=int(raw.get("cooldown_minutes", defaults.cooldown_minutes)),
            auto_resume=bool(raw.get("auto_resume", defaults.auto_resume)),
            proactive_quota=quota,
            daily_cap_lookups=int(raw.get("daily_cap_lookups", defaults.daily_cap_lookups)),
            preset=str(raw.get("preset", defaults.preset)),
            update_url=str(raw.get("update_url") or defaults.update_url),
            skip_webview2_prompt=bool(
                raw.get("skip_webview2_prompt", defaults.skip_webview2_prompt)
            ),
            config_version=int(raw.get("config_version", 1)),
        )


PRESETS: dict[str, dict[str, Any]] = {
    "safe": {
        "lookup_delay_sec": (3.5, 7.0),
        "add_batch_size": 8,
        "batch_rest_sec": (40.0, 120.0),
        "daily_cap_lookups": 0,
    },
    "balanced": {
        "lookup_delay_sec": (2.0, 4.5),
        "add_batch_size": 10,
        "batch_rest_sec": (20.0, 60.0),
        "daily_cap_lookups": 0,
    },
    "fast": {
        "lookup_delay_sec": (1.2, 2.5),
        "add_batch_size": 15,
        "batch_rest_sec": (10.0, 30.0),
        "daily_cap_lookups": 0,
    },
}


def apply_preset(config: AppConfig, preset_name: str) -> AppConfig:
    """Apply a pacing preset to a config object without changing non-pacing settings."""
    if preset_name not in PRESETS:
        raise ValueError(f"Unknown preset: {preset_name}")
    values = PRESETS[preset_name]
    config.preset = preset_name
    config.lookup_delay_sec = values["lookup_delay_sec"]
    config.add_batch_size = values["add_batch_size"]
    config.batch_rest_sec = values["batch_rest_sec"]
    config.daily_cap_lookups = values["daily_cap_lookups"]
    return config


def _migrate_config(cfg: AppConfig) -> list[str]:
    """Upgrade untouched legacy defaults once when moving from older settings.json schemas."""
    changes: list[str] = []
    if cfg.config_version < 2:
        if cfg.miss_streak_trigger == 20:
            cfg.miss_streak_trigger = 40
            changes.append("trượt liên tiếp tạm nghỉ: 20 → 40")
        if cfg.cooldown_minutes == 60:
            cfg.cooldown_minutes = 15
            changes.append("thời gian nghỉ lần đầu: 60 → 15 phút")
        if cfg.daily_cap_lookups == 350:
            cfg.daily_cap_lookups = 0
            changes.append("giới hạn lượt quét ngày: 350 → Không giới hạn")
        if not cfg.update_url.strip():
            cfg.update_url = DEFAULT_UPDATE_URL
            changes.append("bật kiểm tra cập nhật tự động qua GitHub")
        cfg.config_version = CURRENT_CONFIG_VERSION
    return changes


def load_config(path: Path | None = None) -> AppConfig:
    """Load configuration from settings.json, applying one-time schema migration if needed."""
    target = path or get_settings_path()
    if not target.exists():
        return AppConfig()
    try:
        raw = json.loads(target.read_text(encoding="utf-8-sig"))
        if isinstance(raw, dict):
            prev_ver = int(raw.get("config_version", 1))
            cfg = AppConfig.from_dict(raw)
            if prev_ver < CURRENT_CONFIG_VERSION:
                changes = _migrate_config(cfg)
                try:
                    save_config(cfg, path=target)
                except OSError:
                    pass
                if changes:
                    logger.info(
                        "Đã tự động cập nhật cấu hình mặc định từ phiên bản cũ (%s).",
                        "; ".join(changes),
                    )
            return cfg
    except (OSError, json.JSONDecodeError, TypeError, ValueError):
        pass
    return AppConfig()


def save_config(config: AppConfig, path: Path | None = None) -> Path:
    """Persist configuration to settings.json."""
    target = path or get_settings_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(config.to_dict(), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return target
