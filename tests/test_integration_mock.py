"""Integration tests running TammiPageDriver and WorkerThread against tests/mock_tammi/."""

from __future__ import annotations

import queue
import time
from pathlib import Path
from urllib.parse import urlencode

from playwright.sync_api import sync_playwright

from tammi_adder.config import AppConfig
from tammi_adder.events import (
    CmdConfirmGroup,
    CmdLaunchBrowser,
    CmdLoadJob,
    CmdPause,
    CmdResume,
    CmdShutdown,
    CmdStart,
    EvtBanner,
    EvtBatchCountdown,
    EvtGroupConfirmed,
    EvtLoginStatus,
    EvtStateChanged,
    EvtStatsUpdated,
)
from tammi_adder.phones import ProcessedPhoneEntry
from tammi_adder.tammi_page import TammiPageDriver
from tammi_adder.worker import WorkerThread

MOCK_HTML = (Path(__file__).resolve().parent / "mock_tammi" / "index.html").resolve()


def _mock_url(**query: object) -> str:
    base = MOCK_HTML.as_uri()
    if not query:
        return base
    return f"{base}?{urlencode(query)}"


def _wait_for_event(evt_q: queue.Queue, predicate, timeout: float = 20.0):
    deadline = time.monotonic() + timeout
    seen = []
    while time.monotonic() < deadline:
        try:
            evt = evt_q.get(timeout=0.1)
        except queue.Empty:
            continue
        seen.append(evt)
        if predicate(evt):
            return evt, seen
    raise AssertionError(f"Timed out waiting for event; seen={seen[-10:]}")


def test_page_driver_lookup_delay_tick_and_commit(tmp_path):
    url = _mock_url(delayMin=200, delayMax=900)
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            user_data_dir=str(tmp_path / "prof"),
            channel="chrome",
            headless=True,
        )
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto(url, wait_until="domcontentloaded")
            driver = TammiPageDriver(page, tmp_path / "logs")

            assert driver.is_logged_in() is True
            info = driver.read_group_info()
            assert info.member_count == 599

            driver.open_modal()

            # 1. Tickable account under delayed results
            r1 = driver.lookup("0375176768", typing_delay_ms=(5, 10), empty_confirm_ms=500, timeout_sec=5.0)
            assert r1.status == "TICKABLE"
            assert r1.display_name == "ĐỖ THANH NGÂN"
            assert driver.tick_current("0375176768") == 1

            # 2. Already member -> never tickable
            r2 = driver.lookup("0977374629", typing_delay_ms=(5, 10), empty_confirm_ms=500, timeout_sec=5.0)
            assert r2.status == "ALREADY_MEMBER"

            # 3. Non-existent number -> EMPTY
            r3 = driver.lookup("0900000001", typing_delay_ms=(5, 10), empty_confirm_ms=500, timeout_sec=5.0)
            assert r3.status == "EMPTY"

            # 4. Second tickable account; selection must persist across searches
            r4 = driver.lookup("0336689440", typing_delay_ms=(5, 10), empty_confirm_ms=500, timeout_sec=5.0)
            assert r4.status == "TICKABLE"
            assert driver.tick_current("0336689440") == 2

            verified, before, after = driver.commit_batch(2)
            assert verified is True
            assert before == 599
            assert after == 601
        finally:
            ctx.close()


def test_worker_happy_path_and_repeated_miss_finishes_cleanly(tmp_path):
    # Enough non-existent numbers to trigger miss_streak=3 -> cooldown once, recheck once,
    # confirm NO_ACCOUNT on 2nd miss without infinite loop, and complete remaining rows.
    cfg = AppConfig(
        browser_channel="chrome",
        tammi_url=_mock_url(delayMin=50, delayMax=120),
        lookup_delay_sec=(0.05, 0.08),
        typing_delay_ms=(5, 10),
        empty_confirm_ms=250,
        lookup_timeout_sec=4.0,
        add_batch_size=1,
        batch_rest_sec=(1.1, 1.2),
        window_size=10,
        min_hit_rate=0.10,
        miss_streak_trigger=3,
        cooldown_minutes=0,  # wait_seconds clamps to 1s
    )
    cmd_q: queue.Queue = queue.Queue()
    evt_q: queue.Queue = queue.Queue()
    worker = WorkerThread(
        cmd_q, evt_q, cfg, data_dir=tmp_path / "data", headless=True
    )
    worker.start()

    try:
        cmd_q.put(CmdLaunchBrowser())
        evt, _ = _wait_for_event(evt_q, lambda e: isinstance(e, EvtLoginStatus))
        assert evt.logged_in is True

        cmd_q.put(CmdConfirmGroup())
        grp, _ = _wait_for_event(evt_q, lambda e: isinstance(e, EvtGroupConfirmed))
        assert grp.ok is True

        entries = [
            ProcessedPhoneEntry("S1", 2, "1", "0900000001", "0900000001", "", "PENDING"),
            ProcessedPhoneEntry("S1", 3, "2", "0900000002", "0900000002", "", "PENDING"),
            ProcessedPhoneEntry("S1", 4, "3", "0900000003", "0900000003", "", "PENDING"),
            ProcessedPhoneEntry("S1", 5, "4", "0375176768", "0375176768", "", "PENDING"),
            ProcessedPhoneEntry("S1", 6, "5", "0972367118", "0972367118", "", "PENDING"),  # already member
        ]
        results_xlsx = tmp_path / "results.xlsx"
        cmd_q.put(
            CmdLoadJob(
                input_path=tmp_path / "in.xlsx",
                sheet="S1",
                start_row=2,
                group_name=grp.group_name,
                entries=entries,
                results_path=results_xlsx,
            )
        )
        cmd_q.put(CmdStart())

        _, seen = _wait_for_event(
            evt_q, lambda e: isinstance(e, EvtStateChanged) and e.state == "DONE", timeout=35.0
        )
        states = [e.state for e in seen if isinstance(e, EvtStateChanged)]
        assert "PAUSED_THROTTLED" in states
        countdown_evts = [e for e in seen if isinstance(e, EvtBatchCountdown)]
        assert any(e.remaining_sec is not None and e.remaining_sec >= 1 for e in countdown_evts)
        assert countdown_evts[-1].remaining_sec is None

        stats_evts = [e for e in seen if isinstance(e, EvtStatsUpdated)]
        final_counts = stats_evts[-1].counts
        assert final_counts.get("ADDED") == 1
        assert final_counts.get("ALREADY_MEMBER") == 1
        assert final_counts.get("NO_ACCOUNT") == 3
        # RECHECK rows (2..4) run strictly at the end AFTER main rows (5..6)
        assert any(e.current_row == 6 for e in stats_evts)
        assert stats_evts[-1].current_row == 4
        assert any(e.is_recheck_phase for e in stats_evts)
        assert stats_evts[-1].max_row == 6
        assert results_xlsx.exists()
    finally:
        cmd_q.put(CmdShutdown())
        worker.join(timeout=5.0)


def test_worker_throttle_recovery_and_verify_mismatch(tmp_path):
    # Phone 1-2 = hits; throttleAfter=2 activates on search 3 for 2200ms.
    # 3 misses (~1.1s < 2.2s) trigger miss_streak_trigger=3 -> PAUSED_THROTTLED for 1s -> recovers -> RECHECKs succeed!
    cfg = AppConfig(
        browser_channel="chrome",
        tammi_url=_mock_url(delayMin=40, delayMax=60, throttleAfter=2, throttleDurationMs=2200),
        lookup_delay_sec=(0.05, 0.08),
        typing_delay_ms=(5, 10),
        empty_confirm_ms=200,
        lookup_timeout_sec=4.0,
        add_batch_size=5,
        batch_rest_sec=(0.05, 0.08),
        window_size=10,
        min_hit_rate=0.10,
        miss_streak_trigger=3,
        cooldown_minutes=0,  # wait_seconds clamps to 1s
        auto_resume=True,
    )
    cmd_q: queue.Queue = queue.Queue()
    evt_q: queue.Queue = queue.Queue()
    worker = WorkerThread(
        cmd_q, evt_q, cfg, data_dir=tmp_path / "data2", headless=True
    )
    worker.start()

    try:
        cmd_q.put(CmdLaunchBrowser())
        _wait_for_event(evt_q, lambda e: isinstance(e, EvtLoginStatus))
        cmd_q.put(CmdConfirmGroup())
        grp, _ = _wait_for_event(evt_q, lambda e: isinstance(e, EvtGroupConfirmed))

        entries = [
            ProcessedPhoneEntry("S1", 2, "1", "0375176768", "0375176768", "", "PENDING"),
            ProcessedPhoneEntry("S1", 3, "2", "0336689440", "0336689440", "", "PENDING"),
            ProcessedPhoneEntry("S1", 4, "3", "0386075827", "0386075827", "", "PENDING"),
            ProcessedPhoneEntry("S1", 5, "4", "0975059413", "0975059413", "", "PENDING"),
            ProcessedPhoneEntry("S1", 6, "5", "0986038922", "0986038922", "", "PENDING"),
        ]
        cmd_q.put(
            CmdLoadJob(
                input_path=tmp_path / "in2.xlsx",
                sheet="S1",
                start_row=2,
                group_name=grp.group_name,
                entries=entries,
                results_path=tmp_path / "results2.xlsx",
            )
        )
        cmd_q.put(CmdStart())

        _, seen = _wait_for_event(
            evt_q, lambda e: isinstance(e, EvtStateChanged) and e.state == "DONE", timeout=35.0
        )
        states = [e.state for e in seen if isinstance(e, EvtStateChanged)]
        assert "PAUSED_THROTTLED" in states
        stats_evts = [e for e in seen if isinstance(e, EvtStatsUpdated)]
        assert stats_evts[-1].counts.get("ADDED") == 5
    finally:
        cmd_q.put(CmdShutdown())
        worker.join(timeout=5.0)


def test_worker_invite_pending_marks_added_without_pausing(tmp_path):
    """When Tammi sends invites without immediately increasing member count, mark ADDED and finish."""
    cfg = AppConfig(
        browser_channel="chrome",
        tammi_url=_mock_url(delayMin=20, delayMax=40, verifyMismatch=1),
        lookup_delay_sec=(0.02, 0.05),
        typing_delay_ms=(5, 10),
        empty_confirm_ms=200,
        lookup_timeout_sec=4.0,
        add_batch_size=2,
        batch_rest_sec=(0.02, 0.05),
    )
    cmd_q: queue.Queue = queue.Queue()
    evt_q: queue.Queue = queue.Queue()
    data_dir = tmp_path / "data3"
    worker = WorkerThread(
        cmd_q, evt_q, cfg, data_dir=data_dir, headless=True
    )
    worker.start()

    try:
        cmd_q.put(CmdLaunchBrowser())
        _wait_for_event(evt_q, lambda e: isinstance(e, EvtLoginStatus))
        cmd_q.put(CmdConfirmGroup())
        grp, _ = _wait_for_event(evt_q, lambda e: isinstance(e, EvtGroupConfirmed))
        assert grp.ok is True
        assert grp.prev_member_count is None
        assert grp.member_delta is None

        entries = [
            ProcessedPhoneEntry("S1", 2, "1", "0375176768", "0375176768", "", "PENDING"),
            ProcessedPhoneEntry("S1", 3, "2", "0336689440", "0336689440", "", "PENDING"),
        ]
        cmd_q.put(
            CmdLoadJob(
                input_path=tmp_path / "in3.xlsx",
                sheet="S1",
                start_row=2,
                group_name=grp.group_name,
                entries=entries,
                results_path=tmp_path / "results3.xlsx",
            )
        )
        cmd_q.put(CmdStart())

        _, seen = _wait_for_event(
            evt_q, lambda e: isinstance(e, EvtStateChanged) and e.state == "DONE", timeout=25.0
        )
        states = [e.state for e in seen if isinstance(e, EvtStateChanged)]
        assert "PAUSED_ERROR" not in states
        stats_evts = [e for e in seen if isinstance(e, EvtStatsUpdated)]
        assert stats_evts[-1].counts.get("ADDED") == 2
        assert stats_evts[-1].counts.get("UNVERIFIED", 0) == 0
    finally:
        cmd_q.put(CmdShutdown())
        worker.join(timeout=5.0)

    # Next session: group member count increased from 599 -> 606 after invitees accepted!
    cfg2 = AppConfig(
        browser_channel="chrome",
        tammi_url=_mock_url(delayMin=20, delayMax=40, initialMembers=606),
    )
    cmd_q2: queue.Queue = queue.Queue()
    evt_q2: queue.Queue = queue.Queue()
    worker2 = WorkerThread(cmd_q2, evt_q2, cfg2, data_dir=data_dir, headless=True)
    worker2.start()
    try:
        cmd_q2.put(CmdLaunchBrowser())
        _wait_for_event(evt_q2, lambda e: isinstance(e, EvtLoginStatus))
        cmd_q2.put(CmdConfirmGroup())
        grp2, _ = _wait_for_event(evt_q2, lambda e: isinstance(e, EvtGroupConfirmed))
        assert grp2.ok is True
        assert grp2.member_count == 606
        assert grp2.prev_member_count == 599
        assert grp2.member_delta == 7
        assert grp2.prev_invited_count == 2
        assert grp2.prev_updated_at != ""
    finally:
        cmd_q2.put(CmdShutdown())
        worker2.join(timeout=5.0)


def test_worker_pause_and_resume_preserves_consistency(tmp_path):
    cfg = AppConfig(
        browser_channel="chrome",
        tammi_url=_mock_url(delayMin=50, delayMax=100),
        lookup_delay_sec=(0.25, 0.30),
        typing_delay_ms=(5, 10),
        empty_confirm_ms=200,
        lookup_timeout_sec=4.0,
        add_batch_size=5,
        batch_rest_sec=(0.05, 0.08),
    )
    cmd_q: queue.Queue = queue.Queue()
    evt_q: queue.Queue = queue.Queue()
    worker = WorkerThread(
        cmd_q, evt_q, cfg, data_dir=tmp_path / "data4", headless=True
    )
    worker.start()

    try:
        cmd_q.put(CmdLaunchBrowser())
        _wait_for_event(evt_q, lambda e: isinstance(e, EvtLoginStatus))
        cmd_q.put(CmdConfirmGroup())
        grp, _ = _wait_for_event(evt_q, lambda e: isinstance(e, EvtGroupConfirmed))

        entries = [
            ProcessedPhoneEntry("S1", 2, "1", "0375176768", "0375176768", "", "PENDING"),
            ProcessedPhoneEntry("S1", 3, "2", "0336689440", "0336689440", "", "PENDING"),
            ProcessedPhoneEntry("S1", 4, "3", "0386075827", "0386075827", "", "PENDING"),
        ]
        cmd_q.put(
            CmdLoadJob(
                input_path=tmp_path / "in4.xlsx",
                sheet="S1",
                start_row=2,
                group_name=grp.group_name,
                entries=entries,
                results_path=tmp_path / "results4.xlsx",
            )
        )
        cmd_q.put(CmdStart())
        # Wait until RUNNING, then wait for at least 1 stats update before pausing
        _wait_for_event(evt_q, lambda e: isinstance(e, EvtStateChanged) and e.state == "RUNNING")
        _wait_for_event(evt_q, lambda e: isinstance(e, EvtStatsUpdated) and sum(e.counts.values()) > 0)
        cmd_q.put(CmdPause())

        _, paused_seen = _wait_for_event(
            evt_q, lambda e: isinstance(e, EvtStateChanged) and e.state == "PAUSED_USER", timeout=15.0
        )
        paused_stats = [e for e in paused_seen if isinstance(e, EvtStatsUpdated)]
        # On cooperative pause, any SELECTED item was committed cleanly (never left SELECTED)
        if paused_stats:
            assert paused_stats[-1].counts.get("SELECTED", 0) == 0

        cmd_q.put(CmdResume())
        _, done_seen = _wait_for_event(
            evt_q, lambda e: isinstance(e, EvtStateChanged) and e.state == "DONE", timeout=20.0
        )
        done_stats = [e for e in done_seen if isinstance(e, EvtStatsUpdated)]
        assert done_stats[-1].counts.get("ADDED") == 3
    finally:
        cmd_q.put(CmdShutdown())
        worker.join(timeout=5.0)


def test_worker_skips_unknown_blank_account_and_exports_note(tmp_path):
    from openpyxl import load_workbook

    cfg = AppConfig(
        browser_channel="chrome",
        tammi_url=_mock_url(delayMin=30, delayMax=60),
        lookup_delay_sec=(0.03, 0.05),
        typing_delay_ms=(5, 10),
        empty_confirm_ms=200,
        lookup_timeout_sec=4.0,
        add_batch_size=5,
        batch_rest_sec=(0.03, 0.05),
    )
    cmd_q: queue.Queue = queue.Queue()
    evt_q: queue.Queue = queue.Queue()
    worker = WorkerThread(
        cmd_q, evt_q, cfg, data_dir=tmp_path / "data5", headless=True
    )
    worker.start()

    try:
        cmd_q.put(CmdLaunchBrowser())
        _wait_for_event(evt_q, lambda e: isinstance(e, EvtLoginStatus))
        cmd_q.put(CmdConfirmGroup())
        grp, _ = _wait_for_event(evt_q, lambda e: isinstance(e, EvtGroupConfirmed))

        results_xlsx = tmp_path / "results_unknown.xlsx"
        entries = [
            ProcessedPhoneEntry("S1", 2, "1", "0375176768", "0375176768", "", "PENDING"),
            ProcessedPhoneEntry("S1", 3, "2", "0972341507", "0972341507", "", "PENDING"),  # blank profile
            ProcessedPhoneEntry("S1", 4, "3", "0336689440", "0336689440", "", "PENDING"),
        ]
        cmd_q.put(
            CmdLoadJob(
                input_path=tmp_path / "in5.xlsx",
                sheet="S1",
                start_row=2,
                group_name=grp.group_name,
                entries=entries,
                results_path=results_xlsx,
            )
        )
        cmd_q.put(CmdStart())

        _, seen = _wait_for_event(
            evt_q, lambda e: isinstance(e, EvtStateChanged) and e.state == "DONE", timeout=25.0
        )
        final_counts = [e for e in seen if isinstance(e, EvtStatsUpdated)][-1].counts
        assert final_counts.get("ADDED") == 2
        assert final_counts.get("UNKNOWN") == 1

        wb = load_workbook(str(results_xlsx))
        ws = wb["Results"]
        rows = list(ws.iter_rows(min_row=2, values_only=True))
        unknown_rows = [r for r in rows if r[3] == "0972341507"]
        assert len(unknown_rows) == 1
        assert unknown_rows[0][5] == "Không xác định"
        assert unknown_rows[0][9]  # clear note populated in Ghi chú column
        wb.close()
    finally:
        cmd_q.put(CmdShutdown())
        worker.join(timeout=5.0)


def test_page_driver_recovers_collapsed_panel_and_closed_chat(tmp_path):
    url = _mock_url(delayMin=20, delayMax=40)
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            user_data_dir=str(tmp_path / "prof_rec"),
            channel="chrome",
            headless=True,
        )
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto(url, wait_until="domcontentloaded")
            driver = TammiPageDriver(page, tmp_path / "logs")

            info = driver.read_group_info()
            assert info.name == "Mai Linh HR_ Việc Làm"

            # 1. Collapse right panel -> open_modal() must auto-expand via info button and open modal.
            page.evaluate("window.__setPanelVisible(false)")
            driver.open_modal()
            assert driver.is_modal_open() is True
            driver.close_modal()

            # 2. Close active chat (simulating escaped chat view) -> recover_ui() must re-open group & modal.
            page.evaluate("window.__setChatOpen(false)")
            assert driver.recover_ui() is True
            assert driver.is_modal_open() is True
        finally:
            ctx.close()


def test_page_driver_handles_populated_contacts_and_recent_chats(tmp_path):
    """Named contacts / recent chats visible during debounce must never trigger false UNKNOWN or errors."""
    url = _mock_url(delayMin=400, delayMax=450, populatedContacts=1)
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            user_data_dir=str(tmp_path / "prof_pop"),
            channel="chrome",
            headless=True,
        )
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto(url, wait_until="domcontentloaded")
            driver = TammiPageDriver(page, tmp_path / "logs")
            driver.open_modal()

            # empty_confirm_ms=200 is shorter than debounce/API delay (400ms),
            # so initial "Trò chuyện gần đây" / "Danh sách liên hệ" rows are visible past 200ms.
            r_tick = driver.lookup("0375176768", typing_delay_ms=(5, 10), empty_confirm_ms=200, timeout_sec=5.0)
            assert r_tick.status == "TICKABLE"
            assert driver.tick_current("0375176768") == 1

            r_empty = driver.lookup("0900000099", typing_delay_ms=(5, 10), empty_confirm_ms=200, timeout_sec=5.0)
            assert r_empty.status == "EMPTY"

            r_unknown = driver.lookup("0972341507", typing_delay_ms=(5, 10), empty_confirm_ms=200, timeout_sec=5.0)
            assert r_unknown.status == "UNKNOWN"

            r_member = driver.lookup("0972367118", typing_delay_ms=(5, 10), empty_confirm_ms=200, timeout_sec=5.0)
            assert r_member.status == "ALREADY_MEMBER"
        finally:
            ctx.close()


def test_page_driver_handles_stacked_duplicate_modals_without_intercept_timeout(tmp_path):
    """If two stacked 'Thêm thành viên' modals exist, target topmost and close_modal dismisses both."""
    url = _mock_url(delayMin=30, delayMax=60)
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            user_data_dir=str(tmp_path / "prof_stacked"),
            channel="chrome",
            headless=True,
        )
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto(url, wait_until="domcontentloaded")
            driver = TammiPageDriver(page, tmp_path / "logs")
            driver.open_modal()

            # Simulate an overlapping duplicate overlay above the first modal (cdk-global-overlay-wrapper).
            page.evaluate(
                """() => {
                    const host = document.getElementById("modal-host");
                    const clone = host.firstElementChild.cloneNode(true);
                    clone.id = "duplicate-overlay";
                    const btnCancel = clone.querySelector("#mock-btn-cancel");
                    const btnClose = clone.querySelector("#mock-btn-close");
                    const inp = clone.querySelector("input");
                    if (btnCancel) btnCancel.addEventListener("click", () => clone.remove());
                    if (btnClose) btnClose.addEventListener("click", () => clone.remove());
                    if (inp) inp.id = "dup-search-input";
                    host.appendChild(clone);
                }"""
            )
            assert page.locator('[role="dialog"]').count() == 2

            # recover_ui() must dismiss BOTH modals and reopen a single clean modal without 30s timeout.
            assert driver.recover_ui() is True
            assert page.locator('[role="dialog"]').count() == 1
            assert driver.is_modal_open() is True
        finally:
            ctx.close()


def test_page_driver_auto_confirms_discard_popup_on_close_modal(tmp_path):
    """When Tammi prompts 'Bạn muốn huỷ thêm thành viên?', close_modal clicks 'Xác nhận'."""
    url = _mock_url(delayMin=20, delayMax=40, confirmCancel=1)
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            user_data_dir=str(tmp_path / "prof_confirm"),
            channel="chrome",
            headless=True,
        )
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto(url, wait_until="domcontentloaded")
            driver = TammiPageDriver(page, tmp_path / "logs")
            driver.open_modal()

            # Searching sets input query -> clicking Hủy opens 'Bạn muốn huỷ thêm thành viên?'
            r = driver.lookup("0900000099", typing_delay_ms=(5, 10), empty_confirm_ms=200, timeout_sec=5.0)
            assert r.status == "EMPTY"

            driver.close_modal(timeout_ms=3000)
            assert page.locator('[role="dialog"]').count() == 0
            assert driver.is_modal_open() is False
        finally:
            ctx.close()


def test_worker_isolates_progress_across_different_groups(tmp_path):
    """Loading the same Excel/sheet/row before or after switching groups must not reuse another group's DONE job."""
    cfg = AppConfig(
        browser_channel="chrome",
        tammi_url=_mock_url(delayMin=20, delayMax=40),
        lookup_delay_sec=(0.02, 0.04),
        typing_delay_ms=(5, 10),
        empty_confirm_ms=150,
        lookup_timeout_sec=4.0,
        add_batch_size=5,
        batch_rest_sec=(0.02, 0.04),
    )
    cmd_q: queue.Queue = queue.Queue()
    evt_q: queue.Queue = queue.Queue()
    worker = WorkerThread(cmd_q, evt_q, cfg, data_dir=tmp_path / "data_groups", headless=True)
    worker.start()

    try:
        cmd_q.put(CmdLaunchBrowser())
        _wait_for_event(evt_q, lambda e: isinstance(e, EvtLoginStatus))

        entries = [
            ProcessedPhoneEntry("S1", 2, "1", "0375176768", "0375176768", "", "PENDING"),
            ProcessedPhoneEntry("S1", 3, "2", "0336689440", "0336689440", "", "PENDING"),
        ]
        excel_in = tmp_path / "shared.xlsx"

        # Simulate Bước 2 BEFORE Bước 3: load Excel with empty group_name first, then confirm Group A.
        cmd_q.put(
            CmdLoadJob(
                input_path=excel_in,
                sheet="S1",
                start_row=2,
                group_name="",
                entries=entries,
                results_path=tmp_path / "res_a.xlsx",
            )
        )
        cmd_q.put(CmdConfirmGroup())
        grp_a, _ = _wait_for_event(evt_q, lambda e: isinstance(e, EvtGroupConfirmed))
        assert grp_a.ok is True
        _wait_for_event(evt_q, lambda e: isinstance(e, EvtStateChanged) and e.state == "READY")

        cmd_q.put(CmdStart())
        _, seen_a = _wait_for_event(
            evt_q, lambda e: isinstance(e, EvtStateChanged) and e.state == "DONE", timeout=20.0
        )
        assert [e for e in seen_a if isinstance(e, EvtStatsUpdated)][-1].counts.get("ADDED") == 2

        # Switch to a different group & load the exact same Excel/sheet/start_row.
        cmd_q.put(
            CmdLoadJob(
                input_path=excel_in,
                sheet="S1",
                start_row=2,
                group_name="Nhóm B Mới",
                entries=entries,
                results_path=tmp_path / "res_b.xlsx",
            )
        )
        stats_b, _ = _wait_for_event(evt_q, lambda e: isinstance(e, EvtStatsUpdated))
        assert stats_b.counts.get("PENDING") == 2
        assert stats_b.counts.get("ADDED", 0) == 0

        # Switching back to Group A preserves Group A's DONE counts cleanly.
        cmd_q.put(
            CmdLoadJob(
                input_path=excel_in,
                sheet="S1",
                start_row=2,
                group_name=grp_a.group_name,
                entries=entries,
                results_path=tmp_path / "res_a2.xlsx",
            )
        )
        stats_a2, _ = _wait_for_event(evt_q, lambda e: isinstance(e, EvtStatsUpdated))
        assert stats_a2.counts.get("ADDED") == 2
        assert stats_a2.counts.get("PENDING", 0) == 0
    finally:
        cmd_q.put(CmdShutdown())
        worker.join(timeout=5.0)


def test_worker_runs_pending_before_recheck_and_fast_probes(tmp_path):
    """Verify RECHECK runs strictly after main PENDING queue and post-cooldown fast-probe triggers early."""
    cfg = AppConfig(
        browser_channel="chrome",
        tammi_url=_mock_url(delayMin=10, delayMax=20),
        lookup_delay_sec=(0.01, 0.02),
        typing_delay_ms=(2, 5),
        empty_confirm_ms=80,
        lookup_timeout_sec=4.0,
        add_batch_size=5,
        batch_rest_sec=(0.05, 0.05),
        miss_streak_trigger=16,
        window_size=40,
        min_hit_rate=0.02,
        cooldown_minutes=0,
        auto_resume=False,
    )
    cmd_q: queue.Queue = queue.Queue()
    evt_q: queue.Queue = queue.Queue()
    results_xlsx = tmp_path / "results_recheck.xlsx"

    worker = WorkerThread(
        cmd_q,
        evt_q,
        cfg,
        data_dir=tmp_path / "data_fastprobe",
        headless=True,
    )
    worker.start()
    try:
        cmd_q.put(CmdLaunchBrowser())
        _wait_for_event(evt_q, lambda e: isinstance(e, EvtLoginStatus) and e.logged_in)
        cmd_q.put(CmdConfirmGroup())
        grp, _ = _wait_for_event(evt_q, lambda e: isinstance(e, EvtGroupConfirmed))
        assert grp.ok is True

        # 16 empty + 14 empty + 1 valid tail (0375176768) = 31 rows
        entries = [
            ProcessedPhoneEntry("S1", i, str(i - 1), f"091111{i:04d}", f"091111{i:04d}", "", "PENDING")
            for i in range(2, 32)
        ] + [
            ProcessedPhoneEntry("S1", 32, "31", "0375176768", "0375176768", "", "PENDING"),
        ]
        cmd_q.put(
            CmdLoadJob(
                input_path=tmp_path / "fastprobe.xlsx",
                sheet="S1",
                start_row=2,
                group_name=grp.group_name,
                entries=entries,
                results_path=results_xlsx,
            )
        )
        cmd_q.put(CmdStart())

        # Pass 1: 16 misses trigger normal miss_streak=16 -> RECHECK=16, PENDING=15
        _, seen1 = _wait_for_event(
            evt_q, lambda e: isinstance(e, EvtStateChanged) and e.state == "PAUSED_THROTTLED", timeout=25.0
        )
        s1 = [e for e in seen1 if isinstance(e, EvtStatsUpdated)][-1]
        assert s1.counts.get("RECHECK") == 16
        assert s1.counts.get("PENDING") == 15

        # Pass 2 (post-cooldown): fast-probe must trigger early at 12 misses instead of 16 -> RECHECK=28, PENDING=3
        from tammi_adder.events import CmdRetryThrottle

        cmd_q.put(CmdRetryThrottle())
        _, seen2 = _wait_for_event(
            evt_q, lambda e: isinstance(e, EvtStateChanged) and e.state == "PAUSED_THROTTLED", timeout=25.0
        )
        s2 = [e for e in seen2 if isinstance(e, EvtStatsUpdated)][-1]
        assert s2.counts.get("RECHECK") == 28
        assert s2.counts.get("PENDING") == 3

        # Pass 3: remaining 2 misses + valid tail (row 32) finish BEFORE any RECHECK runs, then RECHECK runs at end
        cmd_q.put(CmdRetryThrottle())
        all_stats = []
        deadline = time.monotonic() + 35.0
        done = False
        while time.monotonic() < deadline and not done:
            evt, batch_seen = _wait_for_event(
                evt_q,
                lambda e: isinstance(e, EvtStateChanged) and e.state in ("PAUSED_THROTTLED", "DONE"),
                timeout=max(5.0, deadline - time.monotonic()),
            )
            all_stats.extend(e for e in batch_seen if isinstance(e, EvtStatsUpdated))
            if evt.state == "PAUSED_THROTTLED":
                cmd_q.put(CmdRetryThrottle())
            elif evt.state == "DONE":
                done = True
        assert done is True
        # Row 32 (PENDING) must be found & SELECTED before ANY RECHECK row is processed
        selected_idx = next(idx for idx, s in enumerate(all_stats) if s.counts.get("SELECTED", 0) == 1)
        assert all_stats[selected_idx].counts.get("RECHECK", 0) == 28
        assert all_stats[selected_idx].counts.get("PENDING", 0) == 0
        assert all_stats[-1].counts.get("RECHECK", 0) == 0
        assert all_stats[-1].counts.get("ADDED", 0) == 1
        assert all_stats[-1].counts.get("NO_ACCOUNT", 0) == 30
        assert any(s.is_recheck_phase for s in all_stats)
    finally:
        cmd_q.put(CmdShutdown())
        worker.join(timeout=5.0)


def test_page_driver_matches_plus84_international_phone_format(tmp_path):
    """Verify Tammi cards formatted as '+84 xxx xxx xxx' match canonical '0xxxxxxxxx' numbers."""
    url = _mock_url(phoneFormat="plus84", delayMin=20, delayMax=40)
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            user_data_dir=str(tmp_path / "prof_plus84"),
            channel="chrome",
            headless=True,
        )
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto(url, wait_until="domcontentloaded")
            driver = TammiPageDriver(page, tmp_path / "logs")
            driver.open_modal()

            r1 = driver.lookup("0375176768", typing_delay_ms=(2, 5), empty_confirm_ms=200, timeout_sec=5.0)
            assert r1.status == "TICKABLE"
            assert r1.display_name == "ĐỖ THANH NGÂN"
            assert driver.tick_current("0375176768") == 1

            r2 = driver.lookup("0972367118", typing_delay_ms=(2, 5), empty_confirm_ms=200, timeout_sec=5.0)
            assert r2.status == "ALREADY_MEMBER"

            verified, before, after = driver.commit_batch(1)
            assert verified is True
            assert before == 599
            assert after == 600
        finally:
            ctx.close()



