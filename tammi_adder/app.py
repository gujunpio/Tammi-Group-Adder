"""Application entry point: single-instance lock, logging, worker thread, and Tkinter GUI."""

from __future__ import annotations

import os
import queue
import sys
import tkinter as tk
from pathlib import Path
from tkinter import messagebox
from typing import IO, Any

if __package__ in (None, ""):
    _repo_root = str(Path(__file__).resolve().parent.parent)
    if _repo_root not in sys.path:
        sys.path.insert(0, _repo_root)

from tammi_adder import strings_vi
from tammi_adder.config import load_config, save_config
from tammi_adder.gui import TammiAdderApp
from tammi_adder.logging_setup import setup_logging
from tammi_adder.paths import get_lock_path
from tammi_adder.webview_check import is_webview2_available, prompt_and_install_webview2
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


def _resolve_ui_mode(argv: list[str]) -> str:
    """Return 'tk' if backup Tkinter UI is explicitly requested, else 'webui'."""
    for idx, arg in enumerate(argv):
        if arg == "--ui" and idx + 1 < len(argv):
            val = argv[idx + 1].strip().lower()
            if val in ("tk", "tkinter"):
                return "tk"
            if val in ("web", "webui"):
                return "webui"
        elif arg.startswith("--ui="):
            val = arg.split("=", 1)[1].strip().lower()
            if val in ("tk", "tkinter"):
                return "tk"
            if val in ("web", "webui"):
                return "webui"
    env_ui = os.environ.get("TAMMI_ADDER_UI", "").strip().lower()
    if env_ui in ("tk", "tkinter"):
        return "tk"
    return "webui"


def _run_tk_gui(
    cmd_queue: queue.Queue,
    evt_queue: queue.Queue,
    config: Any,
    initial_logs: list[str],
    existing_root: tk.Tk | None = None,
) -> None:
    root = existing_root if existing_root is not None else tk.Tk()
    if existing_root is not None:
        root.deiconify()
    TammiAdderApp(
        root=root,
        cmd_queue=cmd_queue,
        evt_queue=evt_queue,
        config=config,
        initial_logs=initial_logs,
    )
    root.mainloop()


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

        ui_mode = _resolve_ui_mode(sys.argv[1:])
        if ui_mode == "tk":
            logger.info("Đang mở giao diện tiêu chuẩn (Tkinter).")
            _run_tk_gui(cmd_queue, evt_queue, config, list(ring_handler.buffer))
        else:
            wv_ok, wv_info = is_webview2_available()
            reusable_tk_root: tk.Tk | None = None
            if not wv_ok:
                logger.warning("Chưa sẵn sàng Edge WebView2 (%s).", wv_info)
                if not config.skip_webview2_prompt:
                    reusable_tk_root = tk.Tk()
                    reusable_tk_root.withdraw()
                    installed, dont_ask = prompt_and_install_webview2(
                        parent_root=reusable_tk_root
                    )
                    if dont_ask:
                        config.skip_webview2_prompt = True
                        save_config(config)
                    wv_ok = installed
                    if wv_ok:
                        reusable_tk_root.destroy()
                        reusable_tk_root = None
            else:
                logger.info("Đã phát hiện Microsoft Edge WebView2 (%s).", wv_info)

            if wv_ok:
                try:
                    from tammi_adder.webui_app import launch_webui

                    launch_webui(
                        cmd_queue=cmd_queue,
                        evt_queue=evt_queue,
                        config=config,
                        initial_logs=list(ring_handler.buffer),
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.warning(
                        "Không thể khởi chạy giao diện WebUI (%s); tự động chuyển về giao diện tiêu chuẩn (Tkinter).",
                        exc,
                    )
                    _run_tk_gui(cmd_queue, evt_queue, config, list(ring_handler.buffer))
            else:
                logger.info("Đang mở giao diện tiêu chuẩn (Tkinter).")
                _run_tk_gui(
                    cmd_queue,
                    evt_queue,
                    config,
                    list(ring_handler.buffer),
                    existing_root=reusable_tk_root,
                )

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
