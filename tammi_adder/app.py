"""Application entry point: single-instance lock, logging, worker thread, and Tkinter GUI."""

from __future__ import annotations

import queue
import sys
import tkinter as tk
from pathlib import Path
from tkinter import messagebox
from typing import IO

if __package__ in (None, ""):
    _repo_root = str(Path(__file__).resolve().parent.parent)
    if _repo_root not in sys.path:
        sys.path.insert(0, _repo_root)

from tammi_adder import strings_vi
from tammi_adder.config import load_config
from tammi_adder.gui import TammiAdderApp
from tammi_adder.logging_setup import setup_logging
from tammi_adder.paths import get_lock_path
from tammi_adder.worker import WorkerThread


def _acquire_single_instance_lock() -> IO[str] | None:
    """Acquire an exclusive non-blocking file lock on Windows."""
    lock_path = get_lock_path()
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fp = open(lock_path, "a+", encoding="utf-8")
    try:
        if sys.platform == "win32":
            import msvcrt

            fp.seek(0)
            msvcrt.locking(fp.fileno(), msvcrt.LK_NBLCK, 1)
        return fp
    except OSError:
        fp.close()
        return None


def _configure_windows_shell() -> None:
    """Enable crisp HiDPI rendering and custom taskbar icon grouping on Windows."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:  # noqa: BLE001
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:  # noqa: BLE001
                pass
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                "ViettelTammi.GroupAdder.Desktop"
            )
        except Exception:  # noqa: BLE001
            pass
    except Exception:  # noqa: BLE001
        pass


def main() -> int:
    _configure_windows_shell()
    lock_fp = _acquire_single_instance_lock()
    if lock_fp is None:
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror(strings_vi.WINDOW_TITLE, strings_vi.ERR_ALREADY_RUNNING)
        root.destroy()
        return 1

    try:
        cmd_queue: queue.Queue = queue.Queue()
        evt_queue: queue.Queue = queue.Queue()

        logger, ring_handler = setup_logging(event_queue=evt_queue)
        config = load_config()
        logger.info("Khởi chạy %s", strings_vi.WINDOW_TITLE)

        worker = WorkerThread(cmd_queue=cmd_queue, evt_queue=evt_queue, config=config)
        worker.start()

        root = tk.Tk()
        TammiAdderApp(
            root=root,
            cmd_queue=cmd_queue,
            evt_queue=evt_queue,
            config=config,
            initial_logs=list(ring_handler.buffer),
        )
        root.mainloop()

        worker.join(timeout=5.0)
        return 0
    finally:
        try:
            if sys.platform == "win32":
                import msvcrt

                lock_fp.seek(0)
                msvcrt.locking(lock_fp.fileno(), msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        lock_fp.close()


if __name__ == "__main__":
    raise SystemExit(main())
