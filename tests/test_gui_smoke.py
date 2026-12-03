"""Smoke tests for GUI module isolation (no Playwright imports) and Tkinter startup."""

from __future__ import annotations

import ast
import queue
import tkinter as tk
from pathlib import Path

from tammi_adder.config import AppConfig
from tammi_adder.events import EvtStateChanged, EvtStatsUpdated
from tammi_adder.gui import TammiAdderApp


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


def test_gui_window_constructs_and_handles_events():
    root = tk.Tk()
    root.withdraw()
    cmd_q: queue.Queue = queue.Queue()
    evt_q: queue.Queue = queue.Queue()
    app = TammiAdderApp(root, cmd_q, evt_q, AppConfig())
    try:
        app._handle_event(EvtStateChanged(state="READY"))
        app._handle_event(
            EvtStatsUpdated(
                counts={"ADDED": 4, "PENDING": 10},
                rolling_hit_rate=0.25,
                lookups_since_throttle=12,
                blocks=[{"block": 1, "found": 4, "total": 14}],
            )
        )
        root.update_idletasks()
        assert app.worker_state == "READY"
    finally:
        root.destroy()
