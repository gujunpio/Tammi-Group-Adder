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
from tammi_adder.detector import RateLimitDetector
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
    CmdTestCanary,
    CmdUpdateConfig,
    EvtBanner,
    EvtBatchCountdown,
    EvtCanaryResult,
    EvtError,
    EvtGroupConfirmed,
    EvtLoginStatus,
    EvtStateChanged,
    EvtStatsUpdated,
)
from tammi_adder.excel_io import write_results_workbook
from tammi_adder.paths import get_db_dir, get_logs_dir, get_profile_dir
from tammi_adder.power import SleepGuard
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
        canary_retry_delay_sec: float = 5.0,
        export_every_n: int = 50,
    ) -> None:
        super().__init__(name="TammiWorker", daemon=True)
        self.cmd_queue = cmd_queue
        self.evt_queue = evt_queue
        self.config = config
        self.data_dir = Path(data_dir) if data_dir is not None else None
        self.headless = headless
        self.canary_retry_delay_sec = canary_retry_delay_sec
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
        self._results_path: Path | None = None
        self._detector: RateLimitDetector | None = None

        self._selected_phones: list[str] = []
        self._current_source_row: int | None = None
        self._current_stt: str = ""
        self._lookups_since_export = 0
        self._lookups_today = 0
        self._lookups_day = date.today()
        self._quota_timestamps: deque[float] = deque()
        self._sleep_guard = SleepGuard()

    # --- Public lifecycle ---

    def run(self) -> None:
        logger.info("Worker thread started.")
        try:
            while not self._shutdown_requested:
                try:
                    cmd = self.cmd_queue.get(timeout=0.25)
                except queue.Empty:
                    continue
                self._handle_command(cmd)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Fatal error in worker thread: %s", exc)
            self._emit(EvtError(message=f"{strings_vi.BANNER_UI_ERROR} ({exc})"))
        finally:
            self._sleep_guard.release()
            self._cleanup()
            logger.info("Worker thread exited.")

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
            logger.info("State transition: %s -> %s %s", self.state, new_state, detail)
            if self._store is not None and self._job is not None:
                self._store.log_event(self._job.id, "INFO", "STATE", f"{self.state} -> {new_state} {detail}".strip())
        self.state = new_state
        self._sync_sleep_guard()
        self._emit(EvtStateChanged(state=new_state, detail=detail))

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
            )
        )

    def _export_results(self) -> None:
        if self._store is None or self._job is None or self._results_path is None:
            return
        rows = self._store.list_all_for_export(self._job.id)
        written, used_fallback = write_results_workbook(rows, self._results_path)
        self._results_path = written
        if used_fallback:
            logger.warning("Results file was locked; wrote fallback file: %s", written)
        else:
            logger.info("Exported results workbook (%d rows) to %s", len(rows), written)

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
            logger.info("Updated worker config (preset=%s).", self.config.preset)
            return

        if isinstance(cmd, CmdLaunchBrowser):
            self._cmd_launch_browser()
        elif isinstance(cmd, CmdCheckLogin):
            self._cmd_check_login()
        elif isinstance(cmd, CmdConfirmGroup):
            self._cmd_confirm_group()
        elif isinstance(cmd, CmdTestCanary):
            self._cmd_test_canary(cmd.canary_phone)
        elif isinstance(cmd, CmdLoadJob):
            self._cmd_load_job(cmd)
        elif isinstance(cmd, CmdStart):
            self._cmd_start(skip_initial_canary=cmd.skip_initial_canary)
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
                logger.info("Launched browser (channel=%s, headless=%s)", ch, self.headless)
                return
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                logger.warning("Browser launch failed for channel=%s: %s", ch, exc)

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
            logger.exception("Failed to launch browser: %s", exc)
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
            if self._store is not None and self._job is not None:
                self._store.update_job_group(self._job.id, info.name)
                self._job = self._store.get_job(self._job.id)
            logger.info("Confirmed group: %r (%d members)", info.name, info.member_count)
            self._emit(EvtGroupConfirmed(ok=True, group_name=info.name, member_count=info.member_count))
            if self._job is not None:
                self._set_state("READY")
            else:
                self._set_state("LOGGED_IN")
        except Exception as exc:  # noqa: BLE001
            logger.warning("Group confirmation failed: %s", exc)
            self._emit(
                EvtGroupConfirmed(
                    ok=False,
                    error="Chưa đọc được tên nhóm hoặc số thành viên. Hãy mở đúng nhóm chat trên Chrome.",
                )
            )

    def _cmd_load_job(self, cmd: CmdLoadJob) -> None:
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
            group_name=cmd.group_name,
            config_dict=self.config.to_dict(),
        )
        if created:
            self._store.seed_entries(self._job.id, cmd.entries)
        reverted = self._store.reset_selected_to_pending(self._job.id)
        if reverted:
            logger.info("Reverted %d uncommitted SELECTED phones back to PENDING.", reverted)

        self._results_path = cmd.results_path
        if self._driver is not None and cmd.group_name:
            self._driver.target_group_name = cmd.group_name
        self._detector = RateLimitDetector(
            window_size=self.config.window_size,
            min_hit_rate=self.config.min_hit_rate,
            miss_streak_trigger=self.config.miss_streak_trigger,
        )
        self._selected_phones.clear()
        self._current_source_row = None
        self._current_stt = ""
        logger.info("Loaded job id=%d (created=%s, db=%s)", self._job.id, created, db_path)
        self._emit_stats()
        if self._driver is not None and self._driver.is_logged_in(timeout_ms=1000):
            self._set_state("READY")

    def _run_canary_once(self, phone: str) -> bool:
        """Execute a canary lookup (does NOT feed into RateLimitDetector stats)."""
        assert self._driver is not None
        outcome = self._driver.lookup(
            phone,
            typing_delay_ms=self.config.typing_delay_ms,
            empty_confirm_ms=self.config.empty_confirm_ms,
            timeout_sec=self.config.lookup_timeout_sec,
        )
        logger.info("Canary lookup (%s) -> %s", phone, outcome.status)
        return outcome.status in ("TICKABLE", "ALREADY_MEMBER")

    def _run_canary_with_retry(self, phone: str) -> bool:
        """Run canary check, retrying once after ~5s if the first attempt misses."""
        if self._run_canary_once(phone):
            return True
        if not self._interruptible_sleep(self.canary_retry_delay_sec):
            return False
        return self._run_canary_once(phone)

    def _cmd_test_canary(self, phone: str) -> None:
        if self._driver is None:
            self._emit(EvtCanaryResult(ok=False, message="Trình duyệt chưa được mở."))
            return
        try:
            ok = self._run_canary_once(phone)
            msg = (
                f"Số mẫu {phone} tìm thấy kết quả bình thường."
                if ok
                else strings_vi.BANNER_CANARY_START_FAILED
            )
            self._emit(EvtCanaryResult(ok=ok, message=msg, during_run=False))
        except SessionExpiredError:
            self._emit(EvtCanaryResult(ok=False, message=strings_vi.BANNER_SESSION_EXPIRED))
        except Exception as exc:  # noqa: BLE001
            logger.exception("Canary test error: %s", exc)
            self._emit(EvtCanaryResult(ok=False, message=str(exc)))

    # --- Main execution flow ---

    def _cmd_start(self, *, skip_initial_canary: bool) -> None:
        if self._driver is None or self._store is None or self._job is None:
            self._emit(EvtError(message="Vui lòng mở Tammi, chọn file Excel và xác nhận nhóm trước."))
            return

        if not skip_initial_canary:
            try:
                ok = self._run_canary_with_retry(self.config.canary_phone)
            except SessionExpiredError:
                self._emit(EvtBanner(level="red", message=strings_vi.BANNER_SESSION_EXPIRED))
                self._set_state("PAUSED_ERROR", "Session expired")
                return
            except Exception as exc:  # noqa: BLE001
                capture_failure_artifacts(self._page, self.logs_dir, "initial_canary_error")  # type: ignore[arg-type]
                self._emit(EvtBanner(level="red", message=f"{strings_vi.BANNER_UI_ERROR} ({exc})"))
                self._set_state("PAUSED_ERROR", str(exc))
                return

            if not ok:
                self._emit(EvtBanner(level="amber", message=strings_vi.BANNER_CANARY_START_FAILED))
                self._emit(
                    EvtCanaryResult(
                        ok=False,
                        message=strings_vi.BANNER_CANARY_START_FAILED,
                        during_run=False,
                    )
                )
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
            logger.exception("Commit batch failed with UI error: %s", exc)
            capture_failure_artifacts(self._page, self.logs_dir, "commit_exception")  # type: ignore[arg-type]
            self._store.bulk_update_status(
                self._job.id, batch, "UNVERIFIED", note=f"Commit error: {exc}"
            )
            self._selected_phones.clear()
            self._export_results()
            self._emit_stats()
            self._emit(EvtBanner(level="red", message=strings_vi.BANNER_VERIFY_FAILED))
            self._set_state("PAUSED_ERROR", "Commit failed")
            return False

        if verified:
            self._store.bulk_update_status(self._job.id, batch, "ADDED", note=f"{before}->{after}")
            logger.info("Batch committed & verified: +%d (%d -> %d)", len(batch), before, after)
            self._selected_phones.clear()
            self._emit_stats()
            return True

        # Verification failed: mark UNVERIFIED, screenshot already saved, pause error, NEVER auto-retry!
        self._store.bulk_update_status(
            self._job.id,
            batch,
            "UNVERIFIED",
            note=f"Expected {before}+{len(batch)}, got {after}",
        )
        self._selected_phones.clear()
        logger.error(
            "Batch verification mismatch: before=%d, selected=%d, after=%s",
            before,
            len(batch),
            after,
        )
        self._export_results()
        self._emit_stats()
        self._emit(EvtBanner(level="red", message=strings_vi.BANNER_VERIFY_FAILED))
        self._set_state("PAUSED_ERROR", "Member count mismatch")
        return False

    def _enforce_caps_and_quota(self) -> bool:
        """Check daily cap and proactive quota. Returns False if paused/stopped."""
        today = date.today()
        if today != self._lookups_day:
            self._lookups_day = today
            self._lookups_today = 0

        if self.config.daily_cap_lookups > 0 and self._lookups_today >= self.config.daily_cap_lookups:
            msg = strings_vi.BANNER_DAILY_CAP.format(cap=self.config.daily_cap_lookups)
            logger.warning("Daily lookup cap reached (%d).", self.config.daily_cap_lookups)
            self._emit(EvtBanner(level="amber", message=msg))
            self._set_state("PAUSED_USER", "Daily cap reached")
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
        self._selected_phones.clear()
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
                    logger.warning("Lookup timeout for %s; retrying once.", phone_rec.phone)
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
                self._set_state("PAUSED_ERROR", "Session expired")
                break
            except Exception as exc:  # noqa: BLE001
                logger.warning("UI error during lookup(%s): %s", phone_rec.phone, exc)
                try:
                    recovered = self._driver.recover_ui()
                except SessionExpiredError:
                    self._store.reset_selected_to_pending(self._job.id)
                    self._selected_phones.clear()
                    self._emit(EvtBanner(level="red", message=strings_vi.BANNER_SESSION_EXPIRED))
                    self._set_state("PAUSED_ERROR", "Session expired")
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
                    note="Lookup timed out twice",
                    increment_attempts=True,
                )
                try:
                    if not self._driver.recover_ui():
                        self._store.reset_selected_to_pending(self._job.id)
                        self._selected_phones.clear()
                        self._emit(EvtBanner(level="red", message=strings_vi.BANNER_UI_ERROR))
                        self._set_state("PAUSED_ERROR", "Lookup timeout recovery failed")
                        break
                    self._store.reset_selected_to_pending(self._job.id)
                    self._selected_phones.clear()
                    continue
                except SessionExpiredError:
                    self._store.reset_selected_to_pending(self._job.id)
                    self._selected_phones.clear()
                    self._emit(EvtBanner(level="red", message=strings_vi.BANNER_SESSION_EXPIRED))
                    self._set_state("PAUSED_ERROR", "Session expired")
                    break

            # Classify result and record in DB + RateLimitDetector
            self._lookups_today += 1
            self._lookups_since_export += 1
            self._quota_timestamps.append(time.monotonic())

            if outcome.status == "TICKABLE":
                try:
                    self._driver.tick_current(phone_rec.phone)
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Tick failed for %s: %s", phone_rec.phone, exc)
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
                decision = self._detector.record_lookup(phone_rec.phone, hit=True)
                if decision.confirmed_no_account:
                    self._store.bulk_update_status(self._job.id, decision.confirmed_no_account, "NO_ACCOUNT")

            elif outcome.status == "ALREADY_MEMBER":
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

            logger.info(
                "Lookup %s -> %s (selected=%d, streak=%d, hit_rate=%s)",
                phone_rec.phone,
                outcome.status,
                len(self._selected_phones),
                self._detector.miss_streak,
                f"{self._detector.rolling_hit_rate:.0%}" if self._detector.rolling_hit_rate is not None else "n/a",
            )

            # Check detector suspicion
            if decision.suspect:
                logger.warning("Detector suspicion fired: %s", decision.reason)
                try:
                    canary_ok = self._run_canary_with_retry(self.config.canary_phone)
                except SessionExpiredError:
                    self._store.reset_selected_to_pending(self._job.id)
                    self._selected_phones.clear()
                    self._emit(EvtBanner(level="red", message=strings_vi.BANNER_SESSION_EXPIRED))
                    self._set_state("PAUSED_ERROR", "Session expired during canary")
                    break
                except Exception as exc:  # noqa: BLE001
                    capture_failure_artifacts(self._page, self.logs_dir, "canary_exception")  # type: ignore[arg-type]
                    self._store.reset_selected_to_pending(self._job.id)
                    self._selected_phones.clear()
                    self._emit(EvtBanner(level="red", message=strings_vi.BANNER_UI_ERROR))
                    self._set_state("PAUSED_ERROR", str(exc))
                    break

                resolution = self._detector.resolve_canary(canary_ok)
                if resolution.healthy:
                    if resolution.confirmed_no_account:
                        self._store.bulk_update_status(
                            self._job.id, resolution.confirmed_no_account, "NO_ACCOUNT"
                        )
                    logger.info("Canary PASSED; continuing with amber low-hit-rate banner.")
                    self._emit(EvtBanner(level="amber", message=strings_vi.BANNER_LOW_HIT_RATE))
                else:
                    logger.warning(
                        "Canary FAILED after %d lookups; marking %d phones RECHECK.",
                        resolution.lookups_before_throttle,
                        len(resolution.recheck_phones),
                    )
                    if resolution.recheck_phones:
                        self._store.bulk_update_status(
                            self._job.id,
                            resolution.recheck_phones,
                            "RECHECK",
                            note="Suspected rate-limit false miss",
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
                    # Loop continues directly into RUNNING with RECHECK phones first.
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
        """Wait out cooldown and recover via canary. Returns True to resume RUNNING."""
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
                    if self._run_canary_once(self.config.canary_phone):
                        elapsed_min = (time.monotonic() - started_at) / 60.0
                        self._store.update_throttle_recovery(throttle_id, round(elapsed_min, 2))
                        self._emit(EvtBanner(level="none"))
                        self._set_state("RUNNING")
                        return True
                    self._emit(
                        EvtBanner(
                            level="red",
                            message=strings_vi.BANNER_THROTTLED_MANUAL,
                            manual_retry=True,
                        )
                    )
            return False

        # Auto-resume mode: initial cooldown then periodic single-probe recovery checks with backoff.
        wait_seconds = max(1, int(self.config.cooldown_minutes * 60))
        recovery_attempt = 0
        while not self._shutdown_requested:
            deadline = time.monotonic() + wait_seconds
            while time.monotonic() < deadline:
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

            try:
                ok = self._run_canary_once(self.config.canary_phone)
            except SessionExpiredError:
                self._emit(EvtBanner(level="red", message=strings_vi.BANNER_SESSION_EXPIRED))
                self._set_state("PAUSED_ERROR", "Session expired during recovery")
                return False
            except Exception as exc:  # noqa: BLE001
                capture_failure_artifacts(self._page, self.logs_dir, "recovery_canary_err")  # type: ignore[arg-type]
                self._emit(EvtBanner(level="red", message=strings_vi.BANNER_UI_ERROR))
                self._set_state("PAUSED_ERROR", str(exc))
                return False

            if ok:
                elapsed_min = (time.monotonic() - started_at) / 60.0
                self._store.update_throttle_recovery(throttle_id, round(elapsed_min, 2))
                logger.info("Canary recovered after %.2f min; resuming.", elapsed_min)
                self._emit(EvtBanner(level="none"))
                self._set_state("RUNNING")
                return True

            recovery_attempt += 1
            next_minutes = next_recovery_delay_minutes(
                self.config.recovery_check_minutes, recovery_attempt
            )
            logger.info(
                "Canary still throttled; next check in %d minutes (attempt %d).",
                next_minutes,
                recovery_attempt,
            )
            wait_seconds = max(1, int(next_minutes * 60))

        return False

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
