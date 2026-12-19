"""Background worker thread owning Playwright, the job store, and the state machine."""

from __future__ import annotations

import logging
import queue
import random
import threading
import time
from collections import deque
from datetime import date
from pathlib import Path
from typing import Any, Callable

from playwright.sync_api import BrowserContext, Page, sync_playwright

from tammi_adder import strings_vi
from tammi_adder.config import AppConfig
from tammi_adder.detector import DetectorDecision, RateLimitDetector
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
    EvtLoginStatus,
    EvtStateChanged,
    EvtStatsUpdated,
)
from tammi_adder.excel_io import write_results_workbook
from tammi_adder.paths import (
    get_db_dir,
    get_group_snapshots_path,
    get_logs_dir,
    get_profile_dir,
    get_recent_sessions_path,
)
from tammi_adder.power import SleepGuard
from tammi_adder.sessions import (
    GroupMemberSnapshot,
    RecentSession,
    get_group_snapshot,
    record_group_snapshot,
    record_recent_session,
)
from tammi_adder.store import JobRecord, JobStore
from tammi_adder.tammi_page import (
    SessionExpiredError,
    TammiPageDriver,
    TammiPageError,
    capture_failure_artifacts,
)

logger = logging.getLogger(__name__)


def next_recovery_delay_minutes(base_minutes: int, attempt: int) -> int:
    """Compute adaptive throttle-recovery wait minutes (1x, 1x, 2x, 2x, 4x capped at 60)."""
    if base_minutes <= 0:
        return 0
    max_delay = max(base_minutes, 60)
    if attempt <= 2:
        return base_minutes
    if attempt <= 4:
        return min(max_delay, base_minutes * 2)
    return min(max_delay, base_minutes * 4)


class WorkerThread(threading.Thread):
    """Single worker thread that owns Playwright sync objects and drives Tammi."""

    def __init__(
        self,
        cmd_queue: queue.Queue[Any],
        evt_queue: queue.Queue[Any],
        config: AppConfig,
        *,
        data_dir: Path | str | None = None,
        headless: bool = False,
        export_every_n: int = 50,
    ) -> None:
        super().__init__(name="TammiWorker", daemon=True)
        self.cmd_queue = cmd_queue
        self.evt_queue = evt_queue
        self.config = config
        self.data_dir = Path(data_dir) if data_dir is not None else None
        self.headless = headless
        self.export_every_n = export_every_n

        self.logs_dir = get_logs_dir(self.data_dir)
        self.profile_dir = get_profile_dir(self.data_dir)
        self.db_dir = get_db_dir(self.data_dir)

        self.state = "IDLE"
        self._pause_requested = False
        self._stop_requested = False
        self._shutdown_requested = False

        self._pw: Any = None
        self._context: BrowserContext | None = None
        self._page: Page | None = None
        self._driver: TammiPageDriver | None = None

        self._store: JobStore | None = None
        self._job: JobRecord | None = None
        self._pending_load_cmd: CmdLoadJob | None = None
        self._confirmed_group_name: str = ""
        self._session_group_baselines: dict[str, GroupMemberSnapshot | None] = {}
        self._phone_col_idx: int | None = None
        self._results_path: Path | None = None
        self._detector: RateLimitDetector | None = None
        self._last_session_saved_at: float = 0.0

        self._selected_phones: list[str] = []
        self._current_source_row: int | None = None
        self._current_stt: str = ""
        self._lookups_since_export = 0
        self._lookups_today = 0
        self._lookups_day = date.today()
        self._quota_timestamps: deque[float] = deque()
        self._consecutive_cooldowns = 0
        self._probing_after_cooldown = False
        self._recheck_phase_logged = False
        self._sleep_guard = SleepGuard()

    # --- Public lifecycle ---

    def run(self) -> None:
        logger.info("Luồng xử lý nền đã khởi động.")
        try:
            while not self._shutdown_requested:
                try:
                    cmd = self.cmd_queue.get(timeout=0.25)
                except queue.Empty:
                    continue
                self._handle_command(cmd)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Lỗi nghiêm trọng ở luồng xử lý: %s", exc)
            self._emit(EvtError(message=f"{strings_vi.BANNER_UI_ERROR} ({exc})"))
        finally:
            self._sleep_guard.release()
            self._cleanup()
            logger.info("Luồng xử lý nền đã dừng.")

    # --- Event & state helpers ---

    def _emit(self, evt: Any) -> None:
        self.evt_queue.put(evt)

    def _sync_sleep_guard(self) -> None:
        """Keep Windows awake only during active execution or auto-recovery waiting."""
        keep_awake = self.state == "RUNNING" or (
            self.state == "PAUSED_THROTTLED" and self.config.auto_resume
        )
        if keep_awake:
            self._sleep_guard.acquire()
        else:
            self._sleep_guard.release()

    def _set_state(self, new_state: str, detail: str = "") -> None:
        if self.state != new_state:
            src_vi = strings_vi.STATE_LABELS.get(self.state, self.state)
            dst_vi = strings_vi.STATE_LABELS.get(new_state, new_state)
            suffix = f" ({detail})" if detail else ""
            logger.info("Trạng thái: %s -> %s%s", src_vi, dst_vi, suffix)
            if self._store is not None and self._job is not None:
                self._store.log_event(self._job.id, "INFO", "STATE", f"{src_vi} -> {dst_vi}{suffix}")
        self.state = new_state
        self._sync_sleep_guard()
        self._emit(EvtStateChanged(state=new_state, detail=detail))
        if new_state != "RUNNING":
            self._save_recent_session(force=True)

    def _save_recent_session(
        self,
        *,
        counts: dict[str, int] | None = None,
        last_row: int | None = None,
        last_stt: str = "",
        max_row: int | None = None,
        force: bool = False,
    ) -> None:
        if self._store is None or self._job is None:
            return
        now_mono = time.monotonic()
        if not force and (now_mono - self._last_session_saved_at) < 5.0:
            return
        if counts is None:
            counts = self._store.get_status_counts(self._job.id)
        if max_row is None and last_row is None:
            db_row, db_stt, db_max = self._store.get_row_bounds(self._job.id)
            last_row = self._current_source_row if self._current_source_row is not None else db_row
            last_stt = self._current_stt if self._current_source_row is not None else db_stt
            max_row = db_max

        added = counts.get("ADDED", 0)
        already = counts.get("ALREADY_MEMBER", 0)
        no_acc = counts.get("NO_ACCOUNT", 0) + counts.get("NO_ACCOUNT_UNCONFIRMED", 0)
        unknown = counts.get("UNKNOWN", 0)
        recheck = counts.get("RECHECK", 0) + counts.get("UNVERIFIED", 0)
        err = counts.get("ERROR", 0)
        selected = counts.get("SELECTED", 0)
        pending = counts.get("PENDING", 0)
        processed = added + already + no_acc + unknown + err + selected
        total_lookup = processed + recheck + pending

        sess = RecentSession(
            input_path=self._job.input_path,
            sheet=self._job.sheet,
            start_row=self._job.start_row,
            group_name=self._job.group_name,
            phone_col_idx=self._phone_col_idx,
            results_path=str(self._results_path or ""),
            last_row=last_row,
            last_stt=last_stt,
            max_row=max_row,
            processed=processed,
            total_lookup=total_lookup,
            added=added,
            recheck=recheck,
            pending=pending,
            state=self.state,
        )
        try:
            record_recent_session(sess, path=get_recent_sessions_path(self.data_dir))
            self._last_session_saved_at = now_mono
        except OSError:
            pass

    def _emit_stats(self) -> None:
        if self._store is None or self._job is None:
            return
        counts = self._store.get_status_counts(self._job.id)
        blocks = self._store.get_block_stats(self._job.id, block_size=50)
        rolling = self._detector.rolling_hit_rate if self._detector else None
        since_throttle = self._detector.lookups_since_last_throttle if self._detector else 0
        last_row, last_stt, max_row = self._store.get_row_bounds(self._job.id)
        cur_row = self._current_source_row if self._current_source_row is not None else last_row
        cur_stt = self._current_stt if self._current_source_row is not None else last_stt
        is_recheck_phase = (
            not self._store.has_non_recheck_work(self._job.id)
            and self._store.has_pending_work(self._job.id)
        )
        self._save_recent_session(
            counts=counts,
            last_row=cur_row,
            last_stt=cur_stt,
            max_row=max_row,
            force=(self.state != "RUNNING"),
        )
        self._emit(
            EvtStatsUpdated(
                counts=counts,
                rolling_hit_rate=rolling,
                lookups_since_throttle=since_throttle,
                blocks=blocks,
                results_path=str(self._results_path or ""),
                current_row=cur_row,
                current_stt=cur_stt,
                max_row=max_row,
                is_recheck_phase=is_recheck_phase,
            )
        )

    def _export_results(self) -> None:
        if self._store is None or self._job is None or self._results_path is None:
            return
        rows = self._store.list_all_for_export(self._job.id)
        written, used_fallback = write_results_workbook(rows, self._results_path)
        self._results_path = written
        if used_fallback:
            logger.warning("File kết quả đang bị khóa; đã ghi sang file dự phòng: %s", written)
        else:
            logger.info("Đã xuất file kết quả (%d dòng) tới %s", len(rows), written)

    # --- Command dispatch ---

    def _handle_command(self, cmd: Any) -> None:
        if isinstance(cmd, CmdShutdown):
            self._shutdown_requested = True
            return

        if isinstance(cmd, CmdUpdateConfig):
            self.config = cmd.config
            self._sync_sleep_guard()
            if self._detector is not None:
                self._detector = RateLimitDetector(
                    window_size=self.config.window_size,
                    min_hit_rate=self.config.min_hit_rate,
                    miss_streak_trigger=self.config.miss_streak_trigger,
                    lookups_since_last_throttle=self._detector.lookups_since_last_throttle,
                )
            preset_vi = strings_vi.PRESET_LABELS.get(self.config.preset, self.config.preset)
            logger.info("Đã cập nhật cấu hình chạy (chế độ: %s).", preset_vi)
            return

        if isinstance(cmd, CmdLaunchBrowser):
            self._cmd_launch_browser()
        elif isinstance(cmd, CmdCheckLogin):
            self._cmd_check_login()
        elif isinstance(cmd, CmdConfirmGroup):
            self._cmd_confirm_group()
        elif isinstance(cmd, CmdLoadJob):
            self._cmd_load_job(cmd)
        elif isinstance(cmd, CmdStart):
            self._cmd_start()
        elif isinstance(cmd, CmdResume):
            self._cmd_resume()
        elif isinstance(cmd, CmdStop):
            self._cmd_stop_idle()
        elif isinstance(cmd, (CmdPause, CmdRetryThrottle)):
            # Only meaningful inside RUNNING / PAUSED_THROTTLED loops.
            pass

    # --- Browser & setup commands ---

    def _ensure_playwright_launched(self) -> None:
        if self._context is not None and self._page is not None and not self._page.is_closed():
            return

        if self._pw is None:
            self._pw = sync_playwright().start()

        channels: list[str | None] = [self.config.browser_channel]
        if "msedge" not in channels:
            channels.append("msedge")
        # In headless mock tests, allow bundled/default chromium if configured explicitly.
        if self.config.browser_channel == "chromium":
            channels = [None]

        last_exc: Exception | None = None
        for ch in channels:
            try:
                kwargs: dict[str, Any] = {
                    "user_data_dir": str(self.profile_dir),
                    "headless": self.headless,
                }
                if self.headless:
                    kwargs["viewport"] = {"width": 1280, "height": 800}
                else:
                    kwargs["no_viewport"] = True
                    kwargs["args"] = [
                        "--start-maximized",
                        "--disable-background-timer-throttling",
                        "--disable-backgrounding-occluded-windows",
                        "--disable-renderer-backgrounding",
                    ]
                if ch:
                    kwargs["channel"] = ch
                self._context = self._pw.chromium.launch_persistent_context(**kwargs)
                self._page = self._context.pages[0] if self._context.pages else self._context.new_page()
                self._driver = TammiPageDriver(self._page, self.logs_dir)
                logger.info("Đã mở trình duyệt (trình=%s, ẩn=%s)", ch or "chromium", "Có" if self.headless else "Không")
                return
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                logger.warning("Không mở được trình duyệt (%s): %s", ch, exc)

        raise RuntimeError(f"{strings_vi.ERR_NO_BROWSER} ({last_exc})")

    def _cmd_launch_browser(self) -> None:
        try:
            self._ensure_playwright_launched()
            assert self._page is not None
            assert self._driver is not None
            self._page.goto(self.config.tammi_url, wait_until="domcontentloaded")
            logged_in = self._driver.is_logged_in(timeout_ms=4000)
            self._emit(
                EvtLoginStatus(
                    logged_in=logged_in,
                    message=strings_vi.LOGIN_LOGGED_IN if logged_in else strings_vi.LOGIN_NOT_LOGGED_IN,
                )
            )
            if logged_in and self.state == "IDLE":
                self._set_state("LOGGED_IN")
        except Exception as exc:  # noqa: BLE001
            logger.exception("Lỗi khi mở trình duyệt: %s", exc)
            self._emit(EvtError(message=str(exc)))

    def _cmd_check_login(self) -> None:
        if self._driver is None:
            self._emit(EvtLoginStatus(logged_in=False, message=strings_vi.LOGIN_NOT_LOGGED_IN))
            return
        logged_in = self._driver.is_logged_in(timeout_ms=2500)
        self._emit(
            EvtLoginStatus(
                logged_in=logged_in,
                message=strings_vi.LOGIN_LOGGED_IN if logged_in else strings_vi.LOGIN_NOT_LOGGED_IN,
            )
        )
        if logged_in and self.state == "IDLE":
            self._set_state("LOGGED_IN")

    def _cmd_confirm_group(self) -> None:
        if self._driver is None:
            self._emit(EvtGroupConfirmed(ok=False, error="Trình duyệt chưa được mở."))
            return
        try:
            if not self._driver.is_logged_in(timeout_ms=2000):
                self._emit(EvtGroupConfirmed(ok=False, error=strings_vi.LOGIN_NOT_LOGGED_IN))
                return
            info = self._driver.read_group_info()
            self._confirmed_group_name = info.name.strip()
            self._driver.target_group_name = self._confirmed_group_name

            snap_path = get_group_snapshots_path(self.data_dir)
            if self._confirmed_group_name not in self._session_group_baselines:
                baseline = get_group_snapshot(self._confirmed_group_name, path=snap_path)
                self._session_group_baselines[self._confirmed_group_name] = baseline
                try:
                    record_group_snapshot(
                        self._confirmed_group_name,
                        info.member_count,
                        invited_delta=0,
                        reset_invited=True,
                        path=snap_path,
                    )
                except OSError:
                    pass
            else:
                baseline = self._session_group_baselines[self._confirmed_group_name]
                try:
                    record_group_snapshot(
                        self._confirmed_group_name,
                        info.member_count,
                        invited_delta=0,
                        reset_invited=False,
                        path=snap_path,
                    )
                except OSError:
                    pass

            prev_count: int | None = None
            member_delta: int | None = None
            prev_updated_at = ""
            prev_invited = 0
            if baseline is not None:
                prev_count = baseline.last_member_count
                member_delta = info.member_count - prev_count
                prev_updated_at = baseline.updated_at
                prev_invited = baseline.invited_since_last_check
                invited_note = (
                    f", phiên trước đã gửi mời {prev_invited} số" if prev_invited > 0 else ""
                )
                time_note = f" lúc {prev_updated_at}" if prev_updated_at else ""
                if member_delta > 0:
                    logger.info(
                        "Đã xác nhận nhóm: '%s' (%d thành viên | +%d thành viên đã chấp nhận vào nhóm so với phiên trước %d%s%s)",
                        self._confirmed_group_name,
                        info.member_count,
                        member_delta,
                        prev_count,
                        time_note,
                        invited_note,
                    )
                elif member_delta == 0:
                    logger.info(
                        "Đã xác nhận nhóm: '%s' (%d thành viên | Chưa tăng thêm so với phiên trước%s%s)",
                        self._confirmed_group_name,
                        info.member_count,
                        time_note,
                        invited_note,
                    )
                else:
                    logger.info(
                        "Đã xác nhận nhóm: '%s' (%d thành viên | Thay đổi %d so với phiên trước %d%s%s)",
                        self._confirmed_group_name,
                        info.member_count,
                        member_delta,
                        prev_count,
                        time_note,
                        invited_note,
                    )
            else:
                logger.info(
                    "Đã xác nhận nhóm: '%s' (%d thành viên)",
                    self._confirmed_group_name,
                    info.member_count,
                )

            self._emit(
                EvtGroupConfirmed(
                    ok=True,
                    group_name=self._confirmed_group_name,
                    member_count=info.member_count,
                    prev_member_count=prev_count,
                    member_delta=member_delta,
                    prev_updated_at=prev_updated_at,
                    prev_invited_count=prev_invited,
                )
            )
            if self._pending_load_cmd is not None:
                self._load_job_internal(self._pending_load_cmd, group_name=self._confirmed_group_name)
            elif self._job is not None:
                self._set_state("READY")
            else:
                self._set_state("LOGGED_IN")
        except Exception as exc:  # noqa: BLE001
            logger.warning("Chưa xác nhận được nhóm: %s", exc)
            self._emit(
                EvtGroupConfirmed(
                    ok=False,
                    error="Chưa đọc được tên nhóm hoặc số thành viên. Hãy mở đúng nhóm chat trên Chrome.",
                )
            )

    def _emit_preview_stats(self, cmd: CmdLoadJob) -> None:
        """Emit read-only count/row preview before a target group is confirmed."""
        counts: dict[str, int] = {}
        max_row: int | None = None
        for entry in cmd.entries:
            counts[entry.status] = counts.get(entry.status, 0) + 1
            if max_row is None or entry.source_row > max_row:
                max_row = entry.source_row
        self._emit(
            EvtStatsUpdated(
                counts=counts,
                rolling_hit_rate=None,
                lookups_since_throttle=0,
                blocks=[],
                results_path=str(cmd.results_path),
                current_row=None,
                current_stt="",
                max_row=max_row,
            )
        )

    def _load_job_internal(self, cmd: CmdLoadJob, *, group_name: str) -> None:
        if self._store is not None:
            self._store.close()
        safe_stem = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in cmd.input_path.stem)
        safe_sheet = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in cmd.sheet)
        db_path = self.db_dir / f"{safe_stem}__{safe_sheet}__row{cmd.start_row}.db"

        self._store = JobStore(db_path)
        self._job, created = self._store.create_or_get_job(
            input_path=str(cmd.input_path),
            sheet=cmd.sheet,
            start_row=cmd.start_row,
            group_name=group_name,
            config_dict=self.config.to_dict(),
        )
        if created:
            self._store.seed_entries(self._job.id, cmd.entries)
        reverted = self._store.reset_selected_to_pending(self._job.id)
        if reverted:
            logger.info("Đã hoàn trả %d số Đang chọn chưa bấm Thêm về Chờ quét.", reverted)
        requeued = self._store.requeue_unconfirmed_misses(self._job.id)
        if requeued:
            logger.info("Đã dời %d số chưa có thông tin từ lần trước xuống cuối đợt để quét lại.", requeued)

        self._phone_col_idx = cmd.phone_col_idx
        self._results_path = cmd.results_path
        if self._driver is not None and group_name:
            self._driver.target_group_name = group_name
        self._detector = RateLimitDetector(
            window_size=self.config.window_size,
            min_hit_rate=self.config.min_hit_rate,
            miss_streak_trigger=self.config.miss_streak_trigger,
        )
        self._selected_phones.clear()
        self._consecutive_cooldowns = 0
        self._probing_after_cooldown = False
        self._recheck_phase_logged = False
        self._current_source_row = None
        self._current_stt = ""
        logger.info(
            "Đã nạp dữ liệu công việc (mã=%d, nhóm='%s', tạo mới=%s, CSDL=%s)",
            self._job.id,
            group_name,
            "Có" if created else "Không",
            db_path.name,
        )
        self._emit_stats()
        if self._driver is not None and self._driver.is_logged_in(timeout_ms=1000):
            self._set_state("READY")

    def _cmd_load_job(self, cmd: CmdLoadJob) -> None:
        self._pending_load_cmd = cmd
        effective_group = (cmd.group_name or self._confirmed_group_name).strip()
        if not effective_group:
            if self._store is not None:
                self._store.close()
                self._store = None
            self._job = None
            self._results_path = cmd.results_path
            self._emit_preview_stats(cmd)
            logger.info("Đã nạp danh sách Excel (%s, từ dòng %d); đang chờ xác nhận nhóm.", cmd.sheet, cmd.start_row)
            return
        self._load_job_internal(cmd, group_name=effective_group)

    # --- Main execution flow ---

    def _cmd_start(self) -> None:
        if self._driver is None or self._store is None or self._job is None:
            self._emit(EvtError(message="Vui lòng mở Tammi, chọn file Excel và xác nhận nhóm trước."))
            return

        self._emit(EvtBanner(level="none"))
        self._run_loop()

    def _cmd_resume(self) -> None:
        if self.state in ("PAUSED_USER", "PAUSED_ERROR", "READY"):
            self._emit(EvtBanner(level="none"))
            self._run_loop()

    def _cmd_stop_idle(self) -> None:
        if self._driver is not None:
            try:
                self._driver.close_modal()
            except Exception:  # noqa: BLE001
                pass
        if self._store is not None and self._job is not None:
            self._store.reset_selected_to_pending(self._job.id)
            self._export_results()
            self._emit_stats()
        self._selected_phones.clear()
        self._set_state("READY")

    def _drain_control_commands(self) -> str | None:
        """Poll cmd_queue without blocking. Returns 'PAUSE' | 'STOP' | 'SHUTDOWN' | None."""
        while True:
            try:
                cmd = self.cmd_queue.get_nowait()
            except queue.Empty:
                return None

            if isinstance(cmd, CmdShutdown):
                self._shutdown_requested = True
                return "SHUTDOWN"
            if isinstance(cmd, CmdStop):
                return "STOP"
            if isinstance(cmd, CmdPause):
                return "PAUSE"
            if isinstance(cmd, CmdUpdateConfig):
                self._handle_command(cmd)

    def _interruptible_sleep(self, seconds: float) -> bool:
        """Sleep up to ``seconds`` while reacting to Pause/Stop/Shutdown immediately.

        Returns True if completed without interruption, False if interrupted.
        """
        if seconds <= 0:
            return self._drain_control_commands() is None
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            sig = self._drain_control_commands()
            if sig == "SHUTDOWN":
                return False
            if sig == "STOP":
                self._stop_requested = True
                return False
            if sig == "PAUSE":
                self._pause_requested = True
                return False
            time.sleep(min(0.2, max(0.01, deadline - time.monotonic())))
        return True

    def _sleep_batch_rest(self, seconds: float) -> bool:
        """Rest between batches while emitting a 1-second countdown to the GUI."""
        if seconds <= 0:
            return self._drain_control_commands() is None
        deadline = time.monotonic() + seconds
        try:
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return True
                rem_sec = max(1, int(remaining + 0.999))
                self._emit(EvtBatchCountdown(remaining_sec=rem_sec))
                step = min(1.0, remaining)
                if not self._interruptible_sleep(step):
                    return False
        finally:
            self._emit(EvtBatchCountdown(remaining_sec=None))

    def _commit_current_batch(self) -> bool:
        """Commit currently selected phones via dialog 'Thêm' and verify member count."""
        assert self._driver is not None
        assert self._store is not None
        assert self._job is not None
        if not self._selected_phones:
            return True

        batch = list(self._selected_phones)
        try:
            verified, before, after = self._driver.commit_batch(len(batch))
        except Exception as exc:  # noqa: BLE001
            logger.exception("Lỗi giao diện khi bấm nút Thêm: %s", exc)
            capture_failure_artifacts(self._page, self.logs_dir, "commit_exception")  # type: ignore[arg-type]
            self._store.bulk_update_status(
                self._job.id, batch, "UNVERIFIED", note=f"Lỗi khi bấm Thêm: {exc}"
            )
            self._selected_phones.clear()
            self._export_results()
            self._emit_stats()
            self._emit(EvtBanner(level="red", message=strings_vi.BANNER_VERIFY_FAILED))
            self._set_state("PAUSED_ERROR", "Lỗi khi bấm Thêm")
            return False

        if verified:
            if after is not None:
                delta = after - before
                if delta == len(batch):
                    note = f"Đã thêm thành công ({before} -> {after})"
                    logger.info(
                        "Đã thêm nhóm thành công: +%d thành viên (%d -> %d)",
                        len(batch),
                        before,
                        after,
                    )
                elif delta > 0:
                    note = (
                        f"Đã gửi thêm/mời {len(batch)} người "
                        f"(vào ngay +{delta}: {before} -> {after}, còn lại chờ xác nhận lời mời)"
                    )
                    logger.info(
                        "Đã bấm Thêm %d người (vào ngay +%d: %d -> %d; các số còn lại chờ người nhận đồng ý lời mời)",
                        len(batch),
                        delta,
                        before,
                        after,
                    )
                else:
                    note = f"Đã gửi thêm/mời {len(batch)} người (chờ xác nhận lời mời; TV lúc gửi: {after})"
                    logger.info(
                        "Đã bấm Thêm %d người (TV hiện tại: %d -> %d; thành viên sẽ tăng sau khi đồng ý lời mời)",
                        len(batch),
                        before,
                        after,
                    )
            else:
                note = f"Đã gửi thêm/mời {len(batch)} người"
                logger.info("Đã bấm Thêm %d người và đóng hộp thoại thành công.", len(batch))

            self._store.bulk_update_status(self._job.id, batch, "ADDED", note=note)
            if self._confirmed_group_name:
                try:
                    record_group_snapshot(
                        self._confirmed_group_name,
                        after if after is not None else before,
                        invited_delta=len(batch),
                        reset_invited=False,
                        path=get_group_snapshots_path(self.data_dir),
                    )
                except OSError:
                    pass
            self._selected_phones.clear()
            self._emit_stats()
            return True

        # Verification failed: mark UNVERIFIED, screenshot already saved, pause error, NEVER auto-retry!
        self._store.bulk_update_status(
            self._job.id,
            batch,
            "UNVERIFIED",
            note=f"Dự kiến {before}+{len(batch)} thành viên, thực tế {after}",
        )
        self._selected_phones.clear()
        logger.error(
            "Không khớp số lượng thành viên sau khi thêm: trước=%d, đã chọn=%d, sau=%s",
            before,
            len(batch),
            after,
        )
        self._export_results()
        self._emit_stats()
        self._emit(EvtBanner(level="red", message=strings_vi.BANNER_VERIFY_FAILED))
        self._set_state("PAUSED_ERROR", "Lệch số thành viên sau khi thêm")
        return False

    def _enforce_caps_and_quota(self) -> bool:
        """Check daily cap and proactive quota. Returns False if paused/stopped."""
        today = date.today()
        if today != self._lookups_day:
            self._lookups_day = today
            self._lookups_today = 0

        if self.config.daily_cap_lookups > 0 and self._lookups_today >= self.config.daily_cap_lookups:
            msg = strings_vi.BANNER_DAILY_CAP.format(cap=self.config.daily_cap_lookups)
            logger.warning("Đã chạm giới hạn lượt quét trong ngày (%d lượt).", self.config.daily_cap_lookups)
            self._emit(EvtBanner(level="amber", message=msg))
            self._set_state("PAUSED_USER", "Đạt giới hạn lượt quét ngày")
            return False

        pq = self.config.proactive_quota
        if not pq.enabled:
            return True

        window_sec = pq.per_minutes * 60.0
        now = time.monotonic()
        while self._quota_timestamps and (now - self._quota_timestamps[0]) >= window_sec:
            self._quota_timestamps.popleft()

        if len(self._quota_timestamps) < pq.max_lookups:
            return True

        # Wait until oldest lookup drops out of the quota window.
        while len(self._quota_timestamps) >= pq.max_lookups:
            now = time.monotonic()
            remaining = int(max(1, window_sec - (now - self._quota_timestamps[0])))
            mins, secs = divmod(remaining, 60)
            self._emit(
                EvtBanner(
                    level="amber",
                    message=strings_vi.BANNER_QUOTA_PAUSE.format(
                        max_lookups=pq.max_lookups,
                        per_minutes=pq.per_minutes,
                        countdown=f"{mins:02d}:{secs:02d}",
                    ),
                    countdown_sec=remaining,
                )
            )
            if not self._interruptible_sleep(1.0):
                return False
            now = time.monotonic()
            while self._quota_timestamps and (now - self._quota_timestamps[0]) >= window_sec:
                self._quota_timestamps.popleft()

        self._emit(EvtBanner(level="none"))
        return True

    def _run_loop(self) -> None:
        assert self._driver is not None
        assert self._store is not None
        assert self._job is not None
        assert self._detector is not None

        self._pause_requested = False
        self._stop_requested = False
        self._store.reset_selected_to_pending(self._job.id)
        self._store.requeue_unconfirmed_misses(self._job.id)
        self._selected_phones.clear()
        self._recheck_phase_logged = False
        self._set_state("RUNNING")

        while self.state == "RUNNING" and not self._shutdown_requested:
            sig = self._drain_control_commands()
            if sig == "SHUTDOWN":
                break
            if sig == "STOP":
                self._stop_requested = True
                break
            if sig == "PAUSE":
                self._pause_requested = True
                break

            if not self._enforce_caps_and_quota():
                break

            phone_rec = self._store.next_phone(self._job.id)
            if phone_rec is None:
                if self._selected_phones and not self._commit_current_batch():
                    break
                remaining_unconfirmed = self._detector.flush_confirmed_misses()
                if remaining_unconfirmed:
                    self._store.bulk_update_status(self._job.id, remaining_unconfirmed, "NO_ACCOUNT")
                self._export_results()
                self._emit_stats()
                self._set_state("DONE")
                break

            if phone_rec.status == "RECHECK" and not self._recheck_phase_logged:
                self._recheck_phase_logged = True
                recheck_total = self._store.get_status_counts(self._job.id).get("RECHECK", 0)
                logger.info(
                    "Đã quét xong danh sách chính — tự động chuyển sang quét lại %d số chưa có thông tin / chưa xác định ở cuối đợt.",
                    recheck_total,
                )

            self._current_source_row = phone_rec.source_row
            self._current_stt = phone_rec.stt
            self._emit_stats()

            try:
                self._driver.open_modal()
                outcome = self._driver.lookup(
                    phone_rec.phone,
                    typing_delay_ms=self.config.typing_delay_ms,
                    empty_confirm_ms=self.config.empty_confirm_ms,
                    timeout_sec=self.config.lookup_timeout_sec,
                )
                if outcome.status == "TIMEOUT":
                    logger.warning("Quá thời gian tìm kiếm %s; thử lại 1 lần.", phone_rec.phone)
                    outcome = self._driver.lookup(
                        phone_rec.phone,
                        typing_delay_ms=self.config.typing_delay_ms,
                        empty_confirm_ms=self.config.empty_confirm_ms,
                        timeout_sec=self.config.lookup_timeout_sec,
                    )
            except SessionExpiredError:
                self._store.reset_selected_to_pending(self._job.id)
                self._selected_phones.clear()
                self._emit(EvtBanner(level="red", message=strings_vi.BANNER_SESSION_EXPIRED))
                self._set_state("PAUSED_ERROR", "Hết phiên đăng nhập")
                break
            except Exception as exc:  # noqa: BLE001
                logger.warning("Lỗi giao diện khi tìm %s: %s", phone_rec.phone, exc)
                try:
                    recovered = self._driver.recover_ui()
                except SessionExpiredError:
                    self._store.reset_selected_to_pending(self._job.id)
                    self._selected_phones.clear()
                    self._emit(EvtBanner(level="red", message=strings_vi.BANNER_SESSION_EXPIRED))
                    self._set_state("PAUSED_ERROR", "Hết phiên đăng nhập")
                    break
                if recovered:
                    # Modal selections were lost on recovery, reset uncommitted SELECTED.
                    self._store.reset_selected_to_pending(self._job.id)
                    self._selected_phones.clear()
                    continue
                self._store.update_phone_status(
                    self._job.id, phone_rec.phone, "ERROR", note=str(exc), increment_attempts=True
                )
                self._store.reset_selected_to_pending(self._job.id)
                self._selected_phones.clear()
                self._emit(EvtBanner(level="red", message=strings_vi.BANNER_UI_ERROR))
                self._set_state("PAUSED_ERROR", str(exc))
                break

            if outcome.status == "TIMEOUT":
                self._store.update_phone_status(
                    self._job.id,
                    phone_rec.phone,
                    "ERROR",
                    note="Quá thời gian tìm kiếm 2 lần liên tiếp",
                    increment_attempts=True,
                )
                try:
                    if not self._driver.recover_ui():
                        self._store.reset_selected_to_pending(self._job.id)
                        self._selected_phones.clear()
                        self._emit(EvtBanner(level="red", message=strings_vi.BANNER_UI_ERROR))
                        self._set_state("PAUSED_ERROR", "Không khôi phục được sau quá thời gian tìm kiếm")
                        break
                    self._store.reset_selected_to_pending(self._job.id)
                    self._selected_phones.clear()
                    continue
                except SessionExpiredError:
                    self._store.reset_selected_to_pending(self._job.id)
                    self._selected_phones.clear()
                    self._emit(EvtBanner(level="red", message=strings_vi.BANNER_SESSION_EXPIRED))
                    self._set_state("PAUSED_ERROR", "Hết phiên đăng nhập")
                    break

            # Classify result and record in DB + RateLimitDetector
            self._lookups_today += 1
            self._lookups_since_export += 1
            self._quota_timestamps.append(time.monotonic())

            if outcome.status == "TICKABLE":
                try:
                    self._driver.tick_current(phone_rec.phone)
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Không thể tick chọn %s: %s", phone_rec.phone, exc)
                    capture_failure_artifacts(self._page, self.logs_dir, "tick_failed")  # type: ignore[arg-type]
                    self._store.update_phone_status(
                        self._job.id, phone_rec.phone, "ERROR", note=str(exc), increment_attempts=True
                    )
                    self._store.reset_selected_to_pending(self._job.id)
                    self._selected_phones.clear()
                    self._emit(EvtBanner(level="red", message=strings_vi.BANNER_UI_ERROR))
                    self._set_state("PAUSED_ERROR", str(exc))
                    break

                self._store.update_phone_status(
                    self._job.id,
                    phone_rec.phone,
                    "SELECTED",
                    display_name=outcome.display_name,
                    increment_attempts=True,
                )
                self._selected_phones.append(phone_rec.phone)
                self._consecutive_cooldowns = 0
                self._probing_after_cooldown = False
                decision = self._detector.record_lookup(phone_rec.phone, hit=True)
                if decision.confirmed_no_account:
                    self._store.bulk_update_status(self._job.id, decision.confirmed_no_account, "NO_ACCOUNT")

            elif outcome.status == "ALREADY_MEMBER":
                self._consecutive_cooldowns = 0
                self._probing_after_cooldown = False
                self._store.update_phone_status(
                    self._job.id,
                    phone_rec.phone,
                    "ALREADY_MEMBER",
                    display_name=outcome.display_name,
                    increment_attempts=True,
                )
                decision = self._detector.record_lookup(phone_rec.phone, hit=True)
                if decision.confirmed_no_account:
                    self._store.bulk_update_status(self._job.id, decision.confirmed_no_account, "NO_ACCOUNT")

            elif outcome.status == "UNKNOWN":
                self._consecutive_cooldowns = 0
                self._probing_after_cooldown = False
                self._store.update_phone_status(
                    self._job.id,
                    phone_rec.phone,
                    "UNKNOWN",
                    note="Tài khoản không hiện tên và SĐT trên Tammi — đã bỏ qua",
                    increment_attempts=True,
                )
                decision = self._detector.record_lookup(phone_rec.phone, hit=True)
                if decision.confirmed_no_account:
                    self._store.bulk_update_status(self._job.id, decision.confirmed_no_account, "NO_ACCOUNT")

            else:  # EMPTY
                self._store.update_phone_status(
                    self._job.id,
                    phone_rec.phone,
                    "NO_ACCOUNT_UNCONFIRMED",
                    increment_attempts=True,
                )
                decision = self._detector.record_lookup(phone_rec.phone, hit=False)
                # Fast-probe after cooldown: if 12 misses occur with 0 hits since resume, re-enter cooldown early.
                fast_limit = min(12, self.config.miss_streak_trigger)
                if (
                    not decision.suspect
                    and self._probing_after_cooldown
                    and self._detector.miss_streak >= fast_limit
                ):
                    decision = DetectorDecision(
                        suspect=True,
                        reason=f"thăm dò nhanh sau nghỉ: trượt {self._detector.miss_streak}>={fast_limit} số (0 tìm thấy)",
                    )

            status_vi = {
                "TICKABLE": "Có thể thêm",
                "ALREADY_MEMBER": "Đã trong nhóm",
                "UNKNOWN": "Không xác định",
                "EMPTY": "Không thấy",
            }.get(outcome.status, outcome.status)
            logger.info(
                "Tra cứu %s -> %s (đã chọn=%d, trượt liên tiếp=%d, tỉ lệ thấy=%s)",
                phone_rec.phone,
                status_vi,
                len(self._selected_phones),
                self._detector.miss_streak,
                f"{self._detector.rolling_hit_rate:.0%}" if self._detector.rolling_hit_rate is not None else "chưa có",
            )

            # Check detector suspicion (cooldown then push RECHECK to end of queue)
            if decision.suspect:
                logger.warning("Cảnh báo nghi giới hạn tìm kiếm (%s)", decision.reason)
                resolution = self._detector.resolve_suspicion(throttled=True)
                attempts_map = self._store.get_phone_attempts(
                    self._job.id, resolution.affected_phones
                )
                recheck_phones = [
                    p for p in resolution.affected_phones if attempts_map.get(p, 1) < 2
                ]
                confirmed_no_account = [
                    p for p in resolution.affected_phones if attempts_map.get(p, 1) >= 2
                ]
                logger.warning(
                    "Sau %d lượt quét: dời %d số chưa có thông tin xuống cuối đợt để quét lại, chốt %d số Không có tài khoản.",
                    resolution.lookups_before_throttle,
                    len(recheck_phones),
                    len(confirmed_no_account),
                )
                if recheck_phones:
                    self._store.bulk_update_status(
                        self._job.id,
                        recheck_phones,
                        "RECHECK",
                        note="Nghi giới hạn tìm kiếm — dời xuống quét lại ở cuối đợt",
                    )
                if confirmed_no_account:
                    self._store.bulk_update_status(
                        self._job.id,
                        confirmed_no_account,
                        "NO_ACCOUNT",
                    )
                throttle_id = self._store.record_throttle_event(
                    self._job.id, resolution.lookups_before_throttle
                )
                # Best effort commit any already-selected people before closing modal.
                if self._selected_phones:
                    if not self._commit_current_batch():
                        break
                try:
                    self._driver.close_modal()
                except Exception:  # noqa: BLE001
                    pass

                self._export_results()
                self._emit_stats()
                resumed = self._handle_throttled_cooldown(throttle_id)
                if not resumed:
                    break
                continue

            # Check batch commit
            if self._selected_phones and (
                len(self._selected_phones) >= self.config.add_batch_size
                or not self._store.has_pending_work(self._job.id)
            ):
                if not self._commit_current_batch():
                    break
                if self._store.has_pending_work(self._job.id):
                    rest = random.uniform(*self.config.batch_rest_sec)
                    if not self._sleep_batch_rest(rest):
                        break

            if self._lookups_since_export >= self.export_every_n:
                self._export_results()
                self._lookups_since_export = 0

            self._emit_stats()

            delay = random.uniform(*self.config.lookup_delay_sec)
            if not self._interruptible_sleep(delay):
                break

        # Clean flush on cooperative Pause or Stop
        if self.state in ("PAUSED_USER", "PAUSED_ERROR") or self._pause_requested or self._stop_requested:
            self._store.requeue_unconfirmed_misses(self._job.id)
            self._detector.flush_confirmed_misses()
            if self._stop_requested and self.state != "PAUSED_ERROR":
                # Commit any selected items cleanly before marking READY
                if self._selected_phones:
                    self._commit_current_batch()
                try:
                    self._driver.close_modal()
                except Exception:  # noqa: BLE001
                    pass
                self._export_results()
                self._emit_stats()
                if self.state != "PAUSED_ERROR":
                    self._set_state("READY")
            elif self._pause_requested or self.state == "PAUSED_USER":
                if self._selected_phones:
                    self._commit_current_batch()
                try:
                    self._driver.close_modal()
                except Exception:  # noqa: BLE001
                    pass
                self._export_results()
                self._emit_stats()
                if self.state != "PAUSED_ERROR":
                    self._set_state("PAUSED_USER")
            else:
                self._export_results()
                self._emit_stats()

    def _handle_throttled_cooldown(self, throttle_id: int) -> bool:
        """Wait out cooldown (with adaptive backoff) and resume RUNNING directly."""
        assert self._store is not None
        assert self._job is not None
        assert self._driver is not None

        self._set_state("PAUSED_THROTTLED")
        started_at = time.monotonic()

        if not self.config.auto_resume:
            self._emit(
                EvtBanner(
                    level="red",
                    message=strings_vi.BANNER_THROTTLED_MANUAL,
                    manual_retry=True,
                )
            )
            while not self._shutdown_requested:
                try:
                    cmd = self.cmd_queue.get(timeout=0.5)
                except queue.Empty:
                    continue
                if isinstance(cmd, CmdShutdown):
                    self._shutdown_requested = True
                    return False
                if isinstance(cmd, CmdStop):
                    self._stop_requested = True
                    self._set_state("READY")
                    return False
                if isinstance(cmd, (CmdRetryThrottle, CmdResume)):
                    elapsed_min = (time.monotonic() - started_at) / 60.0
                    self._store.update_throttle_recovery(throttle_id, round(elapsed_min, 2))
                    self._probing_after_cooldown = True
                    self._emit(EvtBanner(level="none"))
                    self._set_state("RUNNING")
                    return True
                if isinstance(cmd, CmdUpdateConfig):
                    self._handle_command(cmd)
            return False

        self._consecutive_cooldowns += 1
        cooldown_min = next_recovery_delay_minutes(
            self.config.cooldown_minutes, self._consecutive_cooldowns
        )
        wait_seconds = max(1, int(cooldown_min * 60))
        logger.info(
            "Bắt đầu tạm nghỉ %d phút để chờ hồi phục (đợt liên tiếp thứ %d).",
            cooldown_min,
            self._consecutive_cooldowns,
        )

        deadline = time.monotonic() + wait_seconds
        while not self._shutdown_requested and time.monotonic() < deadline:
            remaining = int(max(0, deadline - time.monotonic()))
            mins, secs = divmod(remaining, 60)
            self._emit(
                EvtBanner(
                    level="red",
                    message=strings_vi.BANNER_THROTTLED.format(
                        minutes=max(1, (remaining + 59) // 60),
                        countdown=f"{mins:02d}:{secs:02d}",
                    ),
                    countdown_sec=remaining,
                    manual_retry=True,
                )
            )
            try:
                cmd = self.cmd_queue.get(timeout=min(1.0, max(0.05, deadline - time.monotonic())))
            except queue.Empty:
                continue

            if isinstance(cmd, CmdShutdown):
                self._shutdown_requested = True
                return False
            if isinstance(cmd, CmdStop):
                self._stop_requested = True
                self._set_state("READY")
                return False
            if isinstance(cmd, CmdPause):
                self._set_state("PAUSED_USER")
                return False
            if isinstance(cmd, CmdRetryThrottle):
                break
            if isinstance(cmd, CmdUpdateConfig):
                self._handle_command(cmd)

        if self._shutdown_requested:
            return False

        elapsed_min = (time.monotonic() - started_at) / 60.0
        self._store.update_throttle_recovery(throttle_id, round(elapsed_min, 2))
        logger.info("Đã hết thời gian nghỉ (%.2f phút); tiếp tục quét tiếp.", elapsed_min)
        self._probing_after_cooldown = True
        self._emit(EvtBanner(level="none"))
        self._set_state("RUNNING")
        return True

    def _cleanup(self) -> None:
        if self._store is not None:
            try:
                self._store.close()
            except Exception:  # noqa: BLE001
                pass
            self._store = None
        if self._context is not None:
            try:
                self._context.close()
            except Exception:  # noqa: BLE001
                pass
            self._context = None
        if self._pw is not None:
            try:
                self._pw.stop()
            except Exception:  # noqa: BLE001
                pass
            self._pw = None
