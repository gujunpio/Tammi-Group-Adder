"""Unit tests for the pywebview WebUI bridge (no Playwright, no browser launch)."""

from __future__ import annotations

import ast
import queue
from pathlib import Path

from openpyxl import Workbook

from tammi_adder.app import _resolve_ui_mode
from tammi_adder.config import AppConfig
from tammi_adder.events import (
    CmdLoadJob,
    CmdStart,
    EvtBanner,
    EvtGroupConfirmed,
    EvtLoginStatus,
    EvtStateChanged,
    EvtStatsUpdated,
)
from tammi_adder.sessions import RecentSession, record_recent_session
from tammi_adder.webui_app import WebUiBridge


def test_webui_has_no_playwright_imports():
    path = Path(__file__).resolve().parent.parent / "tammi_adder" / "webui_app.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert "playwright" not in imported


def test_resolve_ui_mode(monkeypatch):
    monkeypatch.delenv("TAMMI_ADDER_UI", raising=False)
    assert _resolve_ui_mode([]) == "webui"
    assert _resolve_ui_mode(["--ui", "tk"]) == "tk"
    assert _resolve_ui_mode(["--ui=tkinter"]) == "tk"
    assert _resolve_ui_mode(["--ui=webui"]) == "webui"
    monkeypatch.setenv("TAMMI_ADDER_UI", "tk")
    assert _resolve_ui_mode([]) == "tk"
    assert _resolve_ui_mode(["--ui", "webui"]) == "webui"


def test_webui_bridge_excel_recent_session_and_events(tmp_path):
    xlsx = tmp_path / "leads.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    ws.append(["STT", "SĐT"])
    ws.append([1, "0375176768"])
    ws.append([2, "0977374629"])
    ws.append([3, "0336689440"])
    wb.save(str(xlsx))
    wb.close()

    sessions_file = tmp_path / "recent_sessions.json"
    record_recent_session(
        RecentSession(
            input_path=str(xlsx),
            sheet="Sheet1",
            start_row=3,
            group_name="Nhóm WebUI",
            phone_col_idx=1,
            last_row=3,
            max_row=4,
            processed=1,
            total_lookup=2,
            added=1,
            state="PAUSED_USER",
        ),
        path=sessions_file,
    )

    cmd_q: queue.Queue = queue.Queue()
    evt_q: queue.Queue = queue.Queue()
    bridge = WebUiBridge(cmd_q, evt_q, AppConfig(), sessions_path=sessions_file)

    init = bridge.get_initial_state()
    assert len(init["recent_sessions"]) == 1
    assert init["recent_sessions"][0]["group_name"] == "Nhóm WebUI"

    res = bridge.apply_recent_session(0)
    assert res["ok"] is True
    assert res["start_row"] == 3
    assert res["expected_group"] == "Nhóm WebUI"
    cmd = cmd_q.get_nowait()
    assert isinstance(cmd, CmdLoadJob)
    assert cmd.start_row == 3

    bridge.start_job()
    assert isinstance(cmd_q.get_nowait(), CmdStart)

    out_login = bridge.process_worker_event(EvtLoginStatus(logged_in=True, message="Đã đăng nhập"))
    assert out_login[0]["type"] == "login" and bridge.logged_in is True

    out_grp = bridge.process_worker_event(
        EvtGroupConfirmed(ok=True, group_name="Nhóm WebUI", member_count=123)
    )
    assert out_grp[0]["ok"] is True and bridge.confirmed_group_name == "Nhóm WebUI"

    out_stats = bridge.process_worker_event(
        EvtStatsUpdated(counts={"ADDED": 1, "RECHECK": 2}, rolling_hit_rate=0.5, lookups_since_throttle=4, is_recheck_phase=True)
    )
    assert out_stats[0]["is_recheck_phase"] is True

    out_state = bridge.process_worker_event(EvtStateChanged(state="PAUSED_USER"))
    assert out_state[0]["state"] == "PAUSED_USER"
    assert any(e["type"] == "recent_sessions" for e in out_state)

    out_banner = bridge.process_worker_event(EvtBanner(level="amber", message="Cảnh báo thử", manual_retry=True))
    assert out_banner[0]["manual_retry"] is True


def test_webview2_version_and_registry_checks(monkeypatch):
    import pytest

    from tammi_adder import webview_check
    from tammi_adder.webui_app import WebUiUnavailableError, launch_webui

    assert webview_check.is_version_at_least("124.0.2478.80") is True
    assert webview_check.is_version_at_least("86.0.622.0") is True
    assert webview_check.is_version_at_least("85.0.0.0") is False
    assert webview_check.is_version_at_least("0") is False

    # Missing .NET Framework >= 4.6.2
    monkeypatch.setattr(webview_check, "_read_registry_value", lambda r, s, v: 378389 if v == "Release" else "124.0.0.0")
    ok, reason = webview_check.is_webview2_available()
    assert ok is False
    assert ".NET" in reason

    # .NET OK, missing WebView2 -> launch_webui must raise WebUiUnavailableError without shutting down worker
    monkeypatch.setattr(webview_check, "_read_registry_value", lambda r, s, v: 528040 if v == "Release" else None)
    ok2, reason2 = webview_check.is_webview2_available()
    assert ok2 is False
    assert "WebView2" in reason2

    cmd_q: queue.Queue = queue.Queue()
    evt_q: queue.Queue = queue.Queue()
    with pytest.raises(WebUiUnavailableError):
        launch_webui(cmd_q, evt_q, AppConfig())
    assert cmd_q.empty() is True

    # .NET OK + WebView2 OK
    monkeypatch.setattr(webview_check, "_read_registry_value", lambda r, s, v: 528040 if v == "Release" else "126.0.2592.61")
    ok3, ver = webview_check.is_webview2_available()
    assert ok3 is True
    assert ver == "126.0.2592.61"

    # AppConfig skip_webview2_prompt round-trip
    cfg = AppConfig(skip_webview2_prompt=True)
    restored = AppConfig.from_dict(cfg.to_dict())
    assert restored.skip_webview2_prompt is True
