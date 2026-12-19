"""Desktop WebView2 (pywebview) UI bridge and launcher for Tammi Group Adder.

Runs strictly without Playwright imports, communicating with WorkerThread over
cmd_queue and evt_queue identically to the Tkinter backup UI (gui.py).
"""

from __future__ import annotations

import json
import logging
import os
import queue
import sys
import threading
import time
import webbrowser
from pathlib import Path
from typing import Any

from tammi_adder import APP_VERSION, strings_vi
from tammi_adder.config import AppConfig, PRESETS, save_config
from tammi_adder.events import (
    CmdCheckLogin,
    CmdConfirmGroup,
    CmdLaunchBrowser,
    CmdLoadJob,
    CmdPause,
    CmdResume,
    CmdRetryThrottle,
    CmdShutdown,
    CmdStart,
    CmdStop,
    CmdUpdateConfig,
    EvtBanner,
    EvtBatchCountdown,
    EvtError,
    EvtGroupConfirmed,
    EvtLogLine,
    EvtLoginStatus,
    EvtStateChanged,
    EvtStatsUpdated,
)
from tammi_adder.excel_io import (
    SheetInspection,
    default_results_path,
    inspect_sheet,
    list_sheets,
    read_sheet_rows,
)
from tammi_adder.paths import (
    get_asset_path,
    get_logs_dir,
    get_recent_sessions_path,
    get_webui_dir,
)
from tammi_adder.phones import PhoneBatchSummary, prepare_phone_entries
from tammi_adder.sessions import RecentSession, format_session_option, load_recent_sessions
from tammi_adder.updater import (
    UpdateInfo,
    check_for_update,
    check_install_dir_writable,
    download_and_stage_update,
    get_install_dir,
    launch_windows_updater,
)
from tammi_adder.webview_check import is_webview2_available

logger = logging.getLogger(__name__)


class WebUiUnavailableError(RuntimeError):
    """Raised when Edge WebView2 is missing, downgraded to MSHTML, or unresponsive."""


class WebUiBridge:
    """Python API exposed to JS (window.pywebview.api) and event serializer."""

    def __init__(
        self,
        cmd_queue: queue.Queue[Any],
        evt_queue: queue.Queue[Any],
        config: AppConfig,
        *,
        initial_logs: list[str] | None = None,
        sessions_path: Path | None = None,
    ) -> None:
        self.cmd_queue = cmd_queue
        self.evt_queue = evt_queue
        self.config = config
        self._initial_logs = list(initial_logs or [])
        self._recent_sessions_path = sessions_path or get_recent_sessions_path()
        self._window: Any = None
        self._ready = threading.Event()
        self._lock = threading.Lock()

        self.worker_state = "IDLE"
        self.logged_in = False
        self.confirmed_group_name = ""
        self.confirmed_member_count: int | None = None

        self.excel_path: Path | None = None
        self.sheets: list[str] = []
        self.current_inspection: SheetInspection | None = None
        self.current_summary: PhoneBatchSummary | None = None
        self.results_path: Path | None = None
        self._recent_sessions: list[RecentSession] = load_recent_sessions(
            path=self._recent_sessions_path
        )
        self._ui_events: queue.Queue[dict[str, Any]] = queue.Queue()
        self._latest_update: UpdateInfo | None = None
        self._update_in_progress = False
        self._update_closing = False

    def attach_window(self, window: Any) -> None:
        self._window = window

    @property
    def is_ready(self) -> bool:
        return self._ready.is_set()

    def _serialize_recent_sessions(self) -> list[dict[str, Any]]:
        self._recent_sessions = load_recent_sessions(path=self._recent_sessions_path)
        items: list[dict[str, Any]] = []
        for s in self._recent_sessions:
            d = s.to_dict()
            d["label"] = format_session_option(s)
            d["has_results"] = bool(s.results_path) and Path(s.results_path).exists()
            items.append(d)
        return items

    # --- JS -> Python RPC methods ---

    def get_initial_state(self) -> dict[str, Any]:
        # Drain duplicate startup log lines already captured in initial_logs
        seen_init = set(self._initial_logs)
        return {
            "version": APP_VERSION,
            "worker_state": self.worker_state,
            "logged_in": self.logged_in,
            "login_message": (
                strings_vi.LOGIN_LOGGED_IN if self.logged_in else strings_vi.LOGIN_NOT_LOGGED_IN
            ),
            "state_labels": dict(strings_vi.STATE_LABELS),
            "presets": {
                k: {
                    "lookup_delay_sec": list(v["lookup_delay_sec"]),
                    "add_batch_size": v["add_batch_size"],
                    "batch_rest_sec": list(v["batch_rest_sec"]),
                    "daily_cap_lookups": v["daily_cap_lookups"],
                }
                for k, v in PRESETS.items()
            },
            "config": self.config.to_dict(),
            "recent_sessions": self._serialize_recent_sessions(),
            "initial_logs": list(self._initial_logs),
            "_dedupe_count": len(seen_init),
        }

    def mark_ready(self) -> dict[str, Any]:
        self._ready.set()
        return {"ok": True}

    def open_browser(self) -> dict[str, Any]:
        self.cmd_queue.put(CmdLaunchBrowser())
        return {"ok": True}

    def check_login(self) -> dict[str, Any]:
        self.cmd_queue.put(CmdCheckLogin())
        return {"ok": True}

    def confirm_group(self) -> dict[str, Any]:
        self.cmd_queue.put(CmdConfirmGroup())
        return {"ok": True}

    def start_job(self) -> dict[str, Any]:
        self.cmd_queue.put(CmdStart())
        return {"ok": True}

    def pause_job(self) -> dict[str, Any]:
        self.cmd_queue.put(CmdPause())
        return {"ok": True}

    def resume_job(self) -> dict[str, Any]:
        self.cmd_queue.put(CmdResume())
        return {"ok": True}

    def stop_job(self) -> dict[str, Any]:
        self.cmd_queue.put(CmdStop())
        return {"ok": True}

    def retry_throttle(self) -> dict[str, Any]:
        self.cmd_queue.put(CmdRetryThrottle())
        return {"ok": True}

    def browse_excel(self) -> dict[str, Any]:
        if self._window is None:
            return {"ok": False, "error": "Cửa sổ chưa sẵn sàng."}
        import webview

        result = self._window.create_file_dialog(
            webview.FileDialog.OPEN,
            allow_multiple=False,
            file_types=("Tệp Excel (*.xlsx)", "Tất cả tệp (*.*)"),
        )
        if not result:
            return {"ok": False, "cancelled": True}
        chosen = result[0] if isinstance(result, (list, tuple)) else str(result)
        return self.load_excel_file(Path(chosen))

    def load_excel_file(
        self,
        path: Path,
        *,
        preferred_sheet: str | None = None,
        preferred_col_idx: int | None = None,
        preferred_start_row: int | None = None,
    ) -> dict[str, Any]:
        if not path.exists():
            return {"ok": False, "error": f"Không tìm thấy file Excel:\n{path}"}
        try:
            sheets = list_sheets(path)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": f"Không thể mở file Excel: {exc}"}

        self.excel_path = path
        self.sheets = sheets
        if not sheets:
            return {
                "ok": True,
                "excel_path": str(path),
                "sheets": [],
                "col_options": [],
                "has_summary": False,
            }
        target_sheet = preferred_sheet if preferred_sheet in sheets else sheets[0]
        return self.select_sheet(
            target_sheet,
            preferred_col_idx=preferred_col_idx,
            preferred_start_row=preferred_start_row,
        )

    def select_sheet(
        self,
        sheet_name: str,
        *,
        preferred_col_idx: int | None = None,
        preferred_start_row: int | None = None,
    ) -> dict[str, Any]:
        if not self.excel_path or not sheet_name:
            return {"ok": False, "error": "Chưa chọn file Excel hoặc sheet."}
        try:
            ins = inspect_sheet(self.excel_path, sheet_name)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": f"Không thể phân tích sheet: {exc}"}

        self.current_inspection = ins
        col_options = [f"{idx + 1}: {name or '(trống)'}" for idx, name in enumerate(ins.headers)]
        chosen_col = preferred_col_idx if preferred_col_idx is not None else ins.phone_col_idx
        if chosen_col is None or not (0 <= chosen_col < len(col_options)):
            chosen_col = 0 if col_options else None

        start_row = (
            preferred_start_row
            if (preferred_start_row is not None and preferred_start_row >= ins.first_data_row)
            else ins.suggested_start_row
        )
        prep = self.prepare_job(chosen_col, start_row)
        prep["sheets"] = list(self.sheets)
        prep["selected_sheet"] = ins.sheet_name
        prep["col_options"] = col_options
        prep["selected_col_idx"] = chosen_col
        return prep

    def prepare_job(self, col_idx: int | None, start_row: int | None) -> dict[str, Any]:
        if not self.excel_path or not self.current_inspection:
            return {"ok": False, "error": "Chưa chọn file Excel."}
        ins = self.current_inspection
        eff_col = col_idx if col_idx is not None else ins.phone_col_idx
        if eff_col is None:
            return {"ok": False, "error": "Không xác định được cột SĐT."}
        try:
            eff_row = max(ins.first_data_row, int(start_row or ins.suggested_start_row))
        except (TypeError, ValueError):
            eff_row = ins.suggested_start_row

        try:
            rows = read_sheet_rows(self.excel_path, ins.sheet_name, ins, phone_col_idx=eff_col)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": f"Lỗi đọc dữ liệu Excel: {exc}"}

        summary = prepare_phone_entries(rows, start_row=eff_row)
        self.current_summary = summary
        self.results_path = default_results_path(self.excel_path, ins.sheet_name)
        summary_text = (
            f"Tổng dòng từ dòng {eff_row}: {summary.total_rows} | "
            f"Hợp lệ duy nhất: {summary.valid_unique} | "
            f"Không hợp lệ: {summary.invalid} | "
            f"Trùng: {summary.duplicates} | "
            f"Ô tách nhiều số: {summary.multi_cell_splits}"
        )
        self.cmd_queue.put(
            CmdLoadJob(
                input_path=self.excel_path,
                sheet=ins.sheet_name,
                start_row=eff_row,
                group_name=self.confirmed_group_name,
                entries=summary.entries,
                results_path=self.results_path,
                phone_col_idx=eff_col,
            )
        )
        col_options = [f"{idx + 1}: {name or '(trống)'}" for idx, name in enumerate(ins.headers)]
        return {
            "ok": True,
            "excel_path": str(self.excel_path),
            "sheets": list(self.sheets),
            "selected_sheet": ins.sheet_name,
            "col_options": col_options,
            "selected_col_idx": eff_col,
            "start_row": eff_row,
            "summary_text": summary_text,
            "has_summary": True,
        }

    def apply_recent_session(self, idx: int) -> dict[str, Any]:
        sessions = load_recent_sessions(path=self._recent_sessions_path)
        self._recent_sessions = sessions
        if not sessions or not (0 <= int(idx) < len(sessions)):
            return {"ok": False, "error": "Không tìm thấy phiên làm việc đã chọn."}
        sess = sessions[int(idx)]
        res = self.load_excel_file(
            Path(sess.input_path),
            preferred_sheet=sess.sheet,
            preferred_col_idx=sess.phone_col_idx,
            preferred_start_row=sess.start_row,
        )
        if res.get("ok"):
            res["expected_group"] = sess.group_name
        return res

    def open_recent_results(self, idx: int) -> dict[str, Any]:
        sessions = load_recent_sessions(path=self._recent_sessions_path)
        if not sessions or not (0 <= int(idx) < len(sessions)):
            return {"ok": False, "error": "Không tìm thấy phiên làm việc."}
        res_path = sessions[int(idx)].results_path
        if not res_path or not Path(res_path).exists():
            return {"ok": False, "error": "File kết quả của phiên này chưa tồn tại hoặc đã bị di chuyển."}
        os.startfile(res_path)  # type: ignore[attr-defined]
        return {"ok": True}

    def save_settings(self, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            self.config.preset = str(payload.get("preset", self.config.preset))
            ld = payload["lookup_delay_sec"]
            td = payload["typing_delay_ms"]
            br = payload["batch_rest_sec"]
            pq = payload["proactive_quota"]
            self.config.lookup_delay_sec = (float(ld[0]), float(ld[1]))
            self.config.typing_delay_ms = (int(td[0]), int(td[1]))
            self.config.empty_confirm_ms = int(payload["empty_confirm_ms"])
            self.config.lookup_timeout_sec = float(payload["lookup_timeout_sec"])
            self.config.add_batch_size = int(payload["add_batch_size"])
            self.config.batch_rest_sec = (float(br[0]), float(br[1]))
            self.config.window_size = int(payload["window_size"])
            self.config.min_hit_rate = float(payload["min_hit_rate"])
            self.config.miss_streak_trigger = int(payload["miss_streak_trigger"])
            self.config.cooldown_minutes = int(payload["cooldown_minutes"])
            self.config.auto_resume = bool(payload["auto_resume"])
            self.config.proactive_quota.enabled = bool(pq["enabled"])
            self.config.proactive_quota.max_lookups = int(pq["max_lookups"])
            self.config.proactive_quota.per_minutes = int(pq["per_minutes"])
            self.config.daily_cap_lookups = max(0, int(payload["daily_cap_lookups"]))
            self.config.update_url = str(payload.get("update_url", "")).strip()
        except (KeyError, TypeError, ValueError, IndexError) as exc:
            return {"ok": False, "error": f"Giá trị không hợp lệ: {exc}"}

        save_config(self.config)
        self.cmd_queue.put(CmdUpdateConfig(config=self.config))
        return {"ok": True, "config": self.config.to_dict()}

    def reset_defaults(self) -> dict[str, Any]:
        defaults = AppConfig()
        self.config = defaults
        save_config(self.config)
        self.cmd_queue.put(CmdUpdateConfig(config=self.config))
        return {"ok": True, "config": self.config.to_dict()}

    def check_update(self, url: str = "") -> dict[str, Any]:
        target = (url or "").strip() or self.config.update_url
        try:
            info = check_for_update(target, current_version=APP_VERSION)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc)}
        self._latest_update = info
        return {"ok": True, "update": info.to_dict()}

    def open_release_page(self) -> dict[str, Any]:
        info = self._latest_update
        target = ""
        if info is not None:
            target = info.html_url or info.download_url
        if not target:
            target = "https://github.com/gujunpio/Tammi-Group-Adder/releases"
        webbrowser.open(target)
        return {"ok": True}

    def start_auto_update(self) -> dict[str, Any]:
        if self.worker_state == "RUNNING":
            return {
                "ok": False,
                "error": "Vui lòng bấm Dừng quá trình quét trước khi cập nhật phần mềm.",
            }
        if self._update_in_progress:
            return {"ok": False, "error": "Đang tải bản cập nhật, vui lòng chờ..."}

        info = self._latest_update
        if info is None or not info.has_update:
            try:
                info = check_for_update(self.config.update_url, current_version=APP_VERSION)
                self._latest_update = info
            except Exception as exc:  # noqa: BLE001
                return {"ok": False, "error": str(exc)}
        if not info.has_update:
            return {"ok": False, "error": info.message}

        if not info.can_auto_install:
            target = info.html_url or info.download_url
            if target:
                webbrowser.open(target)
            return {
                "ok": True,
                "opened_browser": True,
                "message": "Đã mở trang tải phiên bản mới trên trình duyệt.",
            }

        install_dir = get_install_dir()
        writable, err_msg = check_install_dir_writable(install_dir)
        if not writable:
            return {"ok": False, "error": err_msg}

        self._update_in_progress = True
        self._ui_events.put(
            {
                "type": "update_progress",
                "phase": "downloading",
                "percent": 0,
                "message": f"Đang tải phiên bản v{info.latest_version}...",
            }
        )

        def _bg_download() -> None:
            last_pct = -1

            def _on_progress(downloaded: int, total: int, phase: str) -> None:
                nonlocal last_pct
                if phase == "extracting":
                    self._ui_events.put(
                        {
                            "type": "update_progress",
                            "phase": "extracting",
                            "percent": 100,
                            "message": "Đang kiểm tra và giải nén gói cập nhật...",
                        }
                    )
                    return
                pct = int(min(99, (downloaded * 100) / total)) if total > 0 else 0
                if pct != last_pct:
                    last_pct = pct
                    mb_done = downloaded / (1024 * 1024)
                    mb_total = total / (1024 * 1024) if total > 0 else 0.0
                    detail = (
                        f"Đang tải bản v{info.latest_version}: {pct}% ({mb_done:.1f}/{mb_total:.1f} MB)"
                        if mb_total > 0
                        else f"Đang tải bản v{info.latest_version}: {mb_done:.1f} MB"
                    )
                    self._ui_events.put(
                        {
                            "type": "update_progress",
                            "phase": "downloading",
                            "percent": pct,
                            "message": detail,
                        }
                    )

            try:
                staging_root, zip_path = download_and_stage_update(
                    info,
                    progress_cb=_on_progress,
                )
                self._ui_events.put(
                    {
                        "type": "update_progress",
                        "phase": "applying",
                        "percent": 100,
                        "message": "Đang khởi động lại ứng dụng để áp dụng bản mới...",
                    }
                )
                logger.info(
                    "Đã tải xong bản v%s; đang khởi động trình cập nhật và mở lại ứng dụng.",
                    info.latest_version,
                )
                launch_windows_updater(staging_root, install_dir, zip_path=zip_path)
                self._update_closing = True
                time.sleep(0.4)
                self.cmd_queue.put(CmdShutdown())
                if self._window is not None:
                    try:
                        self._window.destroy()
                    except Exception:  # noqa: BLE001
                        pass
            except Exception as exc:  # noqa: BLE001
                logger.warning("Cập nhật trực tuyến thất bại: %s", exc)
                self._update_in_progress = False
                self._ui_events.put(
                    {
                        "type": "update_progress",
                        "phase": "error",
                        "percent": 0,
                        "message": str(exc),
                    }
                )

        threading.Thread(target=_bg_download, name="TammiUpdater", daemon=True).start()
        return {"ok": True, "started": True}

    def drain_ui_events(self) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        while True:
            try:
                items.append(self._ui_events.get_nowait())
            except queue.Empty:
                break
        return items

    def trigger_startup_update_check(self) -> None:
        """Silently check GitHub Releases once in background after UI startup."""
        def _bg_check() -> None:
            time.sleep(1.5)
            try:
                info = check_for_update(self.config.update_url, current_version=APP_VERSION, timeout=8.0)
            except Exception as exc:  # noqa: BLE001
                logger.debug("Bỏ qua kiểm tra cập nhật tự động khi khởi động: %s", exc)
                return
            self._latest_update = info
            if info.has_update:
                logger.info("Phát hiện phiên bản mới v%s trên GitHub.", info.latest_version)
                self._ui_events.put({"type": "update_available", "update": info.to_dict()})

        threading.Thread(target=_bg_check, name="TammiUpdateCheck", daemon=True).start()

    def open_results(self) -> dict[str, Any]:
        if not self.results_path or not self.results_path.exists():
            return {"ok": False, "error": "File kết quả chưa được tạo."}
        os.startfile(str(self.results_path))  # type: ignore[attr-defined]
        return {"ok": True}

    def open_logs(self) -> dict[str, Any]:
        os.startfile(str(get_logs_dir()))  # type: ignore[attr-defined]
        return {"ok": True}

    # --- Worker -> JS event conversion ---

    def process_worker_event(self, evt: Any) -> list[dict[str, Any]]:
        """Update internal bridge mirror state and return serialized JS event dicts."""
        out: list[dict[str, Any]] = []
        if isinstance(evt, EvtStateChanged):
            self.worker_state = evt.state
            out.append({"type": "state", "state": evt.state, "detail": evt.detail})
            if evt.state != "RUNNING":
                out.append(
                    {"type": "recent_sessions", "sessions": self._serialize_recent_sessions()}
                )
        elif isinstance(evt, EvtLoginStatus):
            self.logged_in = evt.logged_in
            out.append({"type": "login", "logged_in": evt.logged_in, "message": evt.message})
        elif isinstance(evt, EvtGroupConfirmed):
            if evt.ok:
                prev_group = self.confirmed_group_name
                self.confirmed_group_name = evt.group_name
                self.confirmed_member_count = evt.member_count
                if (
                    prev_group
                    and prev_group != evt.group_name
                    and self.excel_path is not None
                    and self.current_inspection is not None
                ):
                    self.results_path = default_results_path(
                        self.excel_path, self.current_inspection.sheet_name
                    )
            out.append(
                {
                    "type": "group",
                    "ok": evt.ok,
                    "group_name": evt.group_name,
                    "member_count": evt.member_count,
                    "error": evt.error,
                    "prev_member_count": evt.prev_member_count,
                    "member_delta": evt.member_delta,
                    "prev_updated_at": evt.prev_updated_at,
                    "prev_invited_count": evt.prev_invited_count,
                }
            )
        elif isinstance(evt, EvtStatsUpdated):
            if evt.results_path:
                self.results_path = Path(evt.results_path)
            out.append(
                {
                    "type": "stats",
                    "counts": dict(evt.counts),
                    "rolling_hit_rate": evt.rolling_hit_rate,
                    "lookups_since_throttle": evt.lookups_since_throttle,
                    "blocks": list(evt.blocks),
                    "current_row": evt.current_row,
                    "current_stt": evt.current_stt,
                    "max_row": evt.max_row,
                    "is_recheck_phase": evt.is_recheck_phase,
                }
            )
        elif isinstance(evt, EvtBatchCountdown):
            out.append({"type": "countdown", "remaining_sec": evt.remaining_sec})
        elif isinstance(evt, EvtBanner):
            out.append(
                {
                    "type": "banner",
                    "level": evt.level,
                    "message": evt.message,
                    "manual_retry": evt.manual_retry,
                }
            )
        elif isinstance(evt, EvtLogLine):
            out.append({"type": "log", "line": evt.line})
        elif isinstance(evt, EvtError):
            out.append({"type": "error", "message": evt.message})
        return out


def _confirm_exit_while_running() -> bool:
    """Native Windows Yes/No confirmation when user closes window during RUNNING."""
    if sys.platform != "win32":
        return True
    try:
        import ctypes

        MB_YESNO = 0x04
        MB_ICONQUESTION = 0x20
        IDYES = 6
        res = ctypes.windll.user32.MessageBoxW(
            0,
            "Tool đang chạy. Bạn có chắc muốn dừng và đóng ứng dụng không? Tiến độ đã được lưu.",
            "Xác nhận thoát",
            MB_YESNO | MB_ICONQUESTION,
        )
        return res == IDYES
    except Exception:  # noqa: BLE001
        return True


def launch_webui(
    cmd_queue: queue.Queue[Any],
    evt_queue: queue.Queue[Any],
    config: AppConfig,
    *,
    initial_logs: list[str] | None = None,
    sessions_path: Path | None = None,
    ready_timeout_sec: float = 6.0,
) -> None:
    """Start the standalone Edge WebView2 desktop window for Tammi Group Adder.

    Refuses to silently downgrade to legacy MSHTML (IE11) and raises
    ``WebUiUnavailableError`` if the JS bridge fails to become ready in time,
    keeping ``cmd_queue`` open so ``app.py`` can seamlessly fall back to Tkinter.
    """
    wv_ok, wv_info = is_webview2_available()
    if not wv_ok:
        raise WebUiUnavailableError(wv_info)

    import webview

    webui_index = get_webui_dir() / "index.html"
    if not webui_index.exists():
        raise WebUiUnavailableError(f"Không tìm thấy giao diện WebUI tại {webui_index}")

    # Deduplicate initial_logs already queued in evt_queue at startup
    dedup_init = list(initial_logs or [])
    bridge = WebUiBridge(
        cmd_queue=cmd_queue,
        evt_queue=evt_queue,
        config=config,
        initial_logs=dedup_init,
        sessions_path=sessions_path,
    )

    screen_w, screen_h = 1366, 768
    if sys.platform == "win32":
        try:
            import ctypes

            screen_w = max(800, int(ctypes.windll.user32.GetSystemMetrics(0)))
            screen_h = max(600, int(ctypes.windll.user32.GetSystemMetrics(1)))
        except Exception:  # noqa: BLE001
            pass

    init_w = min(1140, max(860, screen_w - 60))
    init_h = min(780, max(600, screen_h - 80))
    min_w = min(820, max(680, screen_w - 80))
    min_h = min(540, max(460, screen_h - 120))

    stop_pump = threading.Event()
    fallback_reason: list[str] = []
    initial_log_set = set(dedup_init)

    window = webview.create_window(
        title=f"{strings_vi.WINDOW_TITLE} v{APP_VERSION}",
        url=str(webui_index),
        js_api=bridge,
        width=init_w,
        height=init_h,
        min_size=(min_w, min_h),
        background_color="#F5F6F8",
        text_select=True,
        resizable=True,
    )
    bridge.attach_window(window)

    def _on_closing() -> bool:
        if fallback_reason or bridge._update_closing:
            stop_pump.set()
            return True
        if bridge.worker_state == "RUNNING":
            if not _confirm_exit_while_running():
                return False
        stop_pump.set()
        cmd_queue.put(CmdShutdown())
        return True

    window.events.closing += _on_closing

    def _trigger_fallback(reason: str) -> None:
        if not fallback_reason:
            fallback_reason.append(reason)
        stop_pump.set()
        try:
            window.destroy()
        except Exception:  # noqa: BLE001
            pass

    def _event_pump() -> None:
        # Reject silent MSHTML (IE11) downgrade even if pywebview did not raise.
        renderer = getattr(getattr(webview, "guilib", None), "renderer", None)
        if renderer and renderer != "edgechromium":
            _trigger_fallback(
                f"Trình hiển thị WebView bị hạ cấp sang '{renderer}' thay vì EdgeChromium"
            )
            return

        deadline = time.monotonic() + max(2.0, ready_timeout_sec)
        while not stop_pump.is_set() and not bridge.is_ready:
            if time.monotonic() >= deadline:
                _trigger_fallback(
                    f"Cầu nối giao diện WebUI không phản hồi sau {ready_timeout_sec:.0f} giây"
                )
                return
            time.sleep(0.05)

        bridge.trigger_startup_update_check()

        while not stop_pump.is_set():
            batch: list[dict[str, Any]] = bridge.drain_ui_events()
            while True:
                try:
                    evt = evt_queue.get_nowait()
                except queue.Empty:
                    break
                if isinstance(evt, EvtLogLine) and evt.line in initial_log_set:
                    initial_log_set.discard(evt.line)
                    continue
                batch.extend(bridge.process_worker_event(evt))
            if batch and not stop_pump.is_set():
                payload = json.dumps(batch, ensure_ascii=False)
                try:
                    window.evaluate_js(f"window.__tammiDispatch({payload})")
                except Exception:  # noqa: BLE001
                    if stop_pump.is_set():
                        break
            time.sleep(0.08)

    ico_path = get_asset_path("tammi_adder.ico")
    icon_arg = str(ico_path) if ico_path.exists() else None
    try:
        webview.start(
            func=_event_pump,
            gui="edgechromium",
            http_server=True,
            icon=icon_arg,
            debug=False,
        )
    except Exception as exc:
        if not fallback_reason:
            fallback_reason.append(str(exc))
        raise WebUiUnavailableError(fallback_reason[0]) from exc
    finally:
        stop_pump.set()
        if not fallback_reason:
            cmd_queue.put(CmdShutdown())

    if fallback_reason:
        raise WebUiUnavailableError(fallback_reason[0])
