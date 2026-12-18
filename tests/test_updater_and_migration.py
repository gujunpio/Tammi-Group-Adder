"""Tests for config schema migration (20->40) and online GitHub Releases updater."""

from __future__ import annotations

import json
import queue
import ssl
import sys
import time
import zipfile
from pathlib import Path

import pytest

from tammi_adder.config import (
    CURRENT_CONFIG_VERSION,
    DEFAULT_UPDATE_URL,
    load_config,
)
from tammi_adder.updater import (
    UpdateInfo,
    _build_ssl_context,
    download_and_stage_update,
    is_newer_version,
    launch_windows_updater,
    normalize_update_url,
    parse_release_payload,
    parse_version,
)
from tammi_adder.webui_app import WebUiBridge


def test_config_migration_upgrades_untouched_legacy_defaults(tmp_path):
    settings_path = tmp_path / "settings.json"
    # Simulate old v1.1 settings.json without config_version
    legacy_payload = {
        "preset": "balanced",
        "miss_streak_trigger": 20,
        "cooldown_minutes": 60,
        "daily_cap_lookups": 350,
        "update_url": "",
    }
    settings_path.write_text(json.dumps(legacy_payload), encoding="utf-8")

    cfg = load_config(path=settings_path)
    assert cfg.config_version == CURRENT_CONFIG_VERSION
    assert cfg.miss_streak_trigger == 40
    assert cfg.cooldown_minutes == 15
    assert cfg.daily_cap_lookups == 0
    assert cfg.update_url == DEFAULT_UPDATE_URL

    # Persisted cleanly on disk so subsequent loads do not re-migrate
    saved = json.loads(settings_path.read_text(encoding="utf-8"))
    assert saved["config_version"] == CURRENT_CONFIG_VERSION
    assert saved["miss_streak_trigger"] == 40


def test_config_migration_preserves_custom_user_values(tmp_path):
    settings_path = tmp_path / "settings.json"
    custom_payload = {
        "preset": "balanced",
        "miss_streak_trigger": 55,
        "cooldown_minutes": 25,
        "daily_cap_lookups": 250,
        "update_url": "https://example.com/custom.json",
    }
    settings_path.write_text(json.dumps(custom_payload), encoding="utf-8")

    cfg = load_config(path=settings_path)
    assert cfg.config_version == CURRENT_CONFIG_VERSION
    assert cfg.miss_streak_trigger == 55
    assert cfg.cooldown_minutes == 25
    assert cfg.daily_cap_lookups == 250
    assert cfg.update_url == "https://example.com/custom.json"


def test_version_comparison_and_url_normalization():
    assert parse_version("v1.4.2") == (1, 4, 2)
    assert is_newer_version("1.4.0", "1.4") is False
    assert is_newer_version("v1.4.1", "1.4") is True
    assert is_newer_version("v1.10", "1.4.2") is True
    assert is_newer_version("v1.3.2", "1.4") is False

    assert normalize_update_url("") == DEFAULT_UPDATE_URL
    assert (
        normalize_update_url("https://github.com/gujunpio/Tammi-Group-Adder")
        == "https://api.github.com/repos/gujunpio/Tammi-Group-Adder/releases/latest"
    )
    assert (
        normalize_update_url("https://github.com/gujunpio/Tammi-Group-Adder/releases")
        == "https://api.github.com/repos/gujunpio/Tammi-Group-Adder/releases/latest"
    )
    assert (
        normalize_update_url("https://myserver.local/tammi/latest.json")
        == "https://myserver.local/tammi/latest.json"
    )


def test_parse_release_payload_prefers_main_zip_over_backup():
    payload = {
        "tag_name": "v1.5.0",
        "name": "Tammi Adder v1.5.0",
        "body": "- Sửa lỗi A\n- Thêm tính năng B",
        "html_url": "https://github.com/gujunpio/Tammi-Group-Adder/releases/tag/v1.5.0",
        "assets": [
            {
                "name": "TammiAdder_v1.5_tkinter_backup.zip",
                "browser_download_url": "https://example.com/backup.zip",
                "size": 1000,
            },
            {
                "name": "TammiAdder_v1.5.0.zip",
                "browser_download_url": "https://example.com/main.zip",
                "size": 2000,
            },
        ],
    }
    info_frozen = parse_release_payload(payload, current_version="1.4", frozen=True)
    assert info_frozen.has_update is True
    assert info_frozen.latest_version == "1.5.0"
    assert info_frozen.asset_name == "TammiAdder_v1.5.0.zip"
    assert info_frozen.download_url == "https://example.com/main.zip"
    assert info_frozen.can_auto_install is True

    info_source = parse_release_payload(payload, current_version="1.4", frozen=False)
    assert info_source.has_update is True
    assert info_source.can_auto_install is False


def test_download_and_stage_update_validates_exe_and_rejects_bad_zip(tmp_path):
    good_zip = tmp_path / "src_good.zip"
    with zipfile.ZipFile(good_zip, "w") as zf:
        zf.writestr("TammiAdder.exe", b"MZ-fake-exe")
        zf.writestr("_internal/marker.txt", "ok")

    progress_events: list[tuple[int, int, str]] = []
    info = UpdateInfo(
        current_version="1.4",
        latest_version="1.5",
        has_update=True,
        download_url=good_zip.resolve().as_uri(),
        asset_name="TammiAdder_v1.5.zip",
        asset_size=good_zip.stat().st_size,
        can_auto_install=True,
    )
    staging_root, saved_zip = download_and_stage_update(
        info,
        updates_dir=tmp_path / "updates",
        progress_cb=lambda d, t, p: progress_events.append((d, t, p)),
    )
    assert (staging_root / "TammiAdder.exe").is_file()
    assert (staging_root / "_internal" / "marker.txt").read_text(encoding="utf-8") == "ok"
    assert saved_zip.is_file()
    assert any(p == "extracting" for _, _, p in progress_events)

    # Zip missing TammiAdder.exe must be rejected safely
    missing_exe_zip = tmp_path / "no_exe.zip"
    with zipfile.ZipFile(missing_exe_zip, "w") as zf:
        zf.writestr("readme.txt", "no exe here")
    bad_info = UpdateInfo(
        current_version="1.4",
        latest_version="1.6",
        has_update=True,
        download_url=missing_exe_zip.resolve().as_uri(),
        can_auto_install=True,
    )
    with pytest.raises(RuntimeError, match="TammiAdder.exe"):
        download_and_stage_update(bad_info, updates_dir=tmp_path / "updates2")


def test_webui_bridge_blocks_auto_update_while_running(tmp_path):
    from tammi_adder.config import AppConfig

    bridge = WebUiBridge(
        queue.Queue(),
        queue.Queue(),
        AppConfig(),
        sessions_path=tmp_path / "recent.json",
    )
    bridge.worker_state = "RUNNING"
    res = bridge.start_auto_update()
    assert res["ok"] is False
    assert "Dừng" in res["error"]


def test_ssl_context_loads_certifi_and_enforces_verification():
    import certifi

    assert Path(certifi.where()).is_file()
    ctx = _build_ssl_context()
    assert ctx.verify_mode == ssl.CERT_REQUIRED
    assert ctx.check_hostname is True
    stats = ctx.cert_store_stats()
    assert stats["x509_ca"] >= 50


def test_webui_settings_has_single_check_update_button_and_btn_hidden_css():
    webui_dir = Path(__file__).resolve().parent.parent / "tammi_adder" / "webui"
    html = (webui_dir / "index.html").read_text(encoding="utf-8")
    css = (webui_dir / "styles.css").read_text(encoding="utf-8")
    js = (webui_dir / "app.js").read_text(encoding="utf-8")

    assert html.count("Kiểm tra cập nhật</button>") == 1
    assert 'id="btn-check-update-card"' in html
    assert 'id="btn-check-update"' not in html
    assert 'btn-check-update"' not in js
    assert ".btn.hidden" in css


@pytest.mark.skipif(sys.platform != "win32", reason="Windows-only updater script test")
def test_launch_windows_updater_actually_executes_and_swaps_files(tmp_path):
    install_dir = tmp_path / "install"
    staging_dir = tmp_path / "staging"
    updates_dir = tmp_path / "updates"
    logs_dir = tmp_path / "logs"
    fake_zip = updates_dir / "TammiAdder_v1.4.2.zip"

    (install_dir / "_internal").mkdir(parents=True)
    (install_dir / "_internal" / "old.txt").write_text("old", encoding="utf-8")
    (install_dir / "TammiAdder.exe").write_text("old-exe", encoding="utf-8")

    (staging_dir / "_internal").mkdir(parents=True)
    (staging_dir / "_internal" / "new.txt").write_text("new", encoding="utf-8")
    (staging_dir / "TammiAdder.exe").write_text("new-exe", encoding="utf-8")

    updates_dir.mkdir(parents=True)
    fake_zip.write_bytes(b"PK-dummy")

    # Use a non-existent PID so script proceeds immediately; relaunch=False since fake exe is text.
    launch_windows_updater(
        staging_dir,
        install_dir,
        zip_path=fake_zip,
        current_pid=999999,
        updates_dir=updates_dir,
        logs_dir=logs_dir,
        relaunch=False,
    )

    deadline = time.monotonic() + 15.0
    marker = install_dir / "_internal" / "new.txt"
    while time.monotonic() < deadline and not marker.exists():
        time.sleep(0.2)

    assert marker.exists(), "apply_update.ps1 did not execute or copy _internal"
    assert (install_dir / "TammiAdder.exe").read_text(encoding="utf-8") == "new-exe"
    assert not (install_dir / "_internal" / "old.txt").exists()
    assert not (install_dir / "_internal_old_bak").exists()
    assert not fake_zip.exists()
    ulog = logs_dir / "updater.log"
    assert ulog.is_file()
    assert "Sao chep ban moi thanh cong" in ulog.read_text(encoding="utf-8-sig")
