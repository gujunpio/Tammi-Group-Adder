"""Smoke tests for GUI module isolation (no Playwright imports) and Tkinter startup."""

from __future__ import annotations

import ast
import queue
import tkinter as tk
from pathlib import Path

import pytest

from tammi_adder.config import AppConfig
from tammi_adder.events import EvtBanner, EvtBatchCountdown, EvtStateChanged, EvtStatsUpdated
from tammi_adder.gui import TammiAdderApp


@pytest.fixture(scope="module")
def tk_root():
    import gc

    root = tk.Tk()
    root.withdraw()
    yield root
    gc.collect()
    root.destroy()


def test_gui_has_no_playwright_imports():
    gui_path = Path(__file__).resolve().parent.parent / "tammi_adder" / "gui.py"
    tree = ast.parse(gui_path.read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    assert "playwright" not in imported


def test_gui_window_constructs_and_handles_events(tk_root, tmp_path):
    win = tk.Toplevel(tk_root)
    win.withdraw()
    cmd_q: queue.Queue = queue.Queue()
    evt_q: queue.Queue = queue.Queue()
    app = TammiAdderApp(
        win, cmd_q, evt_q, AppConfig(), sessions_path=tmp_path / "empty_sessions.json"
    )
    try:
        app._handle_event(EvtStateChanged(state="READY"))
        app._handle_event(
            EvtStatsUpdated(
                counts={"ADDED": 4, "PENDING": 10},
                rolling_hit_rate=0.25,
                lookups_since_throttle=12,
                blocks=[{"block": 1, "found": 4, "total": 14}],
                current_row=5,
                current_stt="4",
                max_row=15,
            )
        )
        app._handle_event(EvtBatchCountdown(remaining_sec=12))
        win.update_idletasks()
        assert app.worker_state == "READY"
        assert "Dòng 5" in app.lbl_row_progress.cget("text")
        assert "12s" in app.lbl_batch_countdown.cget("text")
        app._handle_event(EvtBatchCountdown(remaining_sec=None))
        assert app.lbl_batch_countdown.cget("text") == ""

        # Default unlimited daily quota, 40-miss streak trigger, and toggle behavior
        defaults = AppConfig()
        assert defaults.daily_cap_lookups == 0
        assert defaults.miss_streak_trigger == 40
        assert defaults.cooldown_minutes == 15

        # Multi-line Playwright error trace in banner must be compacted so controls stay reachable
        huge_err = "Gặp lỗi giao diện Tammi:\n" + ("\n".join(f"  - waiting line {i}" for i in range(40)))
        app._handle_event(EvtBanner(level="red", message=huge_err))
        win.update_idletasks()
        banner_text = app.banner_label.cget("text")
        assert "\n" not in banner_text
        assert len(banner_text) <= 245
        assert app.btn_stop.winfo_manager() == "pack"
        assert app.var_unlimited_cap.get() is True
        assert app.var_daily_cap.get() == 0
        app.var_unlimited_cap.set(False)
        app._on_toggle_unlimited_cap()
        assert app.var_daily_cap.get() > 0
        app.var_unlimited_cap.set(True)
        app._on_toggle_unlimited_cap()
        assert app.var_daily_cap.get() == 0

        # Modify advanced settings and reset to defaults
        app.var_batch_size.set(99)
        app.var_cooldown_min.set(123)
        app.var_daily_cap.set(500)
        app._sync_daily_cap_ui()
        assert app.var_unlimited_cap.get() is False
        app._apply_advanced_defaults()
        assert app.var_batch_size.get() == defaults.add_batch_size
        assert app.var_cooldown_min.get() == defaults.cooldown_minutes
        assert app.var_daily_cap.get() == 0
        assert app.var_unlimited_cap.get() is True

        # Verify recheck phase badge and Tammi sidebar tab switching (pure Vietnamese wording)
        app._handle_event(
            EvtStatsUpdated(
                counts={"ADDED": 4, "RECHECK": 3},
                rolling_hit_rate=0.25,
                lookups_since_throttle=12,
                blocks=[{"block": 1, "found": 4, "total": 7}],
                current_row=7,
                current_stt="6",
                max_row=15,
                is_recheck_phase=True,
            )
        )
        assert "chưa có thông tin" in app.lbl_phase_badge.cget("text")
        assert "chưa có thông tin" in app.lbl_row_progress.cget("text")
        app._select_tab("settings")
        assert app._active_tab == "settings"
        app._select_tab("main")
        assert app._active_tab == "main"
    finally:
        win.destroy()


def test_gui_recent_session_card_loads_and_restores_excel(tk_root, tmp_path):
    from openpyxl import Workbook
    from tammi_adder.sessions import RecentSession, record_recent_session

    xlsx = tmp_path / "leads_recent.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.title = "DataChinh"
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
            sheet="DataChinh",
            start_row=3,
            group_name="Nhóm Test Gần Nhất",
            phone_col_idx=1,
            last_row=3,
            last_stt="2",
            max_row=4,
            processed=1,
            total_lookup=2,
            added=1,
            recheck=0,
            pending=1,
            state="PAUSED_USER",
        ),
        path=sessions_file,
    )

    win = tk.Toplevel(tk_root)
    win.withdraw()
    cmd_q: queue.Queue = queue.Queue()
    evt_q: queue.Queue = queue.Queue()
    app = TammiAdderApp(win, cmd_q, evt_q, AppConfig(), sessions_path=sessions_file)
    try:
        assert app.recent_card.winfo_manager() == "pack"
        assert "Nhóm Test Gần Nhất" in app.lbl_recent_detail.cget("text")
        assert "Dòng 3" in app.lbl_recent_detail.cget("text")

        app._on_apply_recent_session()
        assert app.excel_path == xlsx
        assert app.var_sheet.get() == "DataChinh"
        assert app.var_start_row.get() == 3
        assert app.current_summary is not None
        assert app.current_summary.valid_unique == 2
        assert "Nhóm Test Gần Nhất" in app.lbl_recent_hint.cget("text")
    finally:
        win.destroy()
