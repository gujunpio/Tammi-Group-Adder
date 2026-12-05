"""Tkinter GUI for Tammi Group Adder (runs strictly on the main thread)."""

from __future__ import annotations

import os
import queue
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk
from typing import Any

from tammi_adder import APP_VERSION, strings_vi
from tammi_adder.config import AppConfig, PRESETS, apply_preset, save_config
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
from tammi_adder.paths import get_logs_dir
from tammi_adder.phones import PhoneBatchSummary, prepare_phone_entries


class TammiAdderApp:
    """Main Tkinter window communicating with WorkerThread over two queues."""

    def __init__(
        self,
        root: tk.Tk,
        cmd_queue: queue.Queue[Any],
        evt_queue: queue.Queue[Any],
        config: AppConfig,
        initial_logs: list[str] | None = None,
    ) -> None:
        self.root = root
        self.cmd_queue = cmd_queue
        self.evt_queue = evt_queue
        self.config = config

        self.root.title(f"{strings_vi.WINDOW_TITLE} v{APP_VERSION}")
        screen_w = max(800, self.root.winfo_screenwidth())
        screen_h = max(600, self.root.winfo_screenheight())
        init_w = min(960, max(720, screen_w - 60))
        init_h = min(700, max(540, screen_h - 90))
        min_w = min(760, max(620, screen_w - 80))
        min_h = min(500, max(440, screen_h - 120))
        self.root.geometry(f"{init_w}x{init_h}")
        self.root.minsize(min_w, min_h)

        self.worker_state = "IDLE"
        self.logged_in = False
        self.confirmed_group_name = ""
        self.confirmed_member_count: int | None = None

        self.excel_path: Path | None = None
        self.current_inspection: SheetInspection | None = None
        self.current_summary: PhoneBatchSummary | None = None
        self.results_path: Path | None = None

        self._build_ui()
        if initial_logs:
            for line in initial_logs:
                self._append_log_line(line)

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(100, self._poll_events)

    # --- UI construction ---

    def _make_scrollable_tab(self, title: str) -> ttk.Frame:
        """Create a vertically scrollable notebook tab that adapts cleanly to laptop screens."""
        outer = ttk.Frame(self.notebook)
        self.notebook.add(outer, text=title)

        canvas = tk.Canvas(outer, highlightthickness=0, borderwidth=0)
        vbar = ttk.Scrollbar(outer, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=vbar.set)
        vbar.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)

        inner = ttk.Frame(canvas, padding=8)
        win_id = canvas.create_window((0, 0), window=inner, anchor="nw")

        def _sync_scrollregion(_event: Any = None) -> None:
            canvas.configure(scrollregion=canvas.bbox("all"))

        def _sync_width(event: Any) -> None:
            canvas.itemconfigure(win_id, width=max(300, event.width))

        inner.bind("<Configure>", _sync_scrollregion)
        canvas.bind("<Configure>", _sync_width)

        def _on_mousewheel(event: Any) -> None:
            w = event.widget
            # Keep mousewheel inside ScrolledText scrolling the log widget itself.
            if isinstance(w, tk.Text):
                return
            canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

        def _bind_wheel(_e: Any) -> None:
            canvas.bind_all("<MouseWheel>", _on_mousewheel)

        def _unbind_wheel(_e: Any) -> None:
            canvas.unbind_all("<MouseWheel>")

        outer.bind("<Enter>", _bind_wheel)
        outer.bind("<Leave>", _unbind_wheel)
        return inner

    def _build_ui(self) -> None:
        # Warning banner at the very top (hidden by default; kept compact on small screens)
        self.banner_frame = tk.Frame(self.root, padx=12, pady=6)
        self.banner_label = tk.Label(
            self.banner_frame,
            text="",
            anchor="w",
            justify="left",
            wraplength=760,
            font=("Segoe UI", 9, "bold"),
        )
        self.banner_label.pack(side="left", fill="x", expand=True)
        self.banner_action_btn = ttk.Button(
            self.banner_frame, text=strings_vi.BTN_RETRY_NOW, command=self._on_banner_action
        )
        self._banner_action_mode = "retry"

        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill="both", expand=True, padx=8, pady=6)

        self.tab_main = self._make_scrollable_tab(strings_vi.TAB_MAIN)
        self.tab_settings = self._make_scrollable_tab(strings_vi.TAB_SETTINGS)

        self._build_main_tab()
        self._build_settings_tab()
        self._refresh_button_states()

        def _on_root_resize(event: Any) -> None:
            if event.widget is not self.root:
                return
            wrap = max(360, event.width - 150)
            self.banner_label.config(wraplength=wrap)
            self.lbl_blocks.config(wraplength=max(360, event.width - 70))

        self.root.bind("<Configure>", _on_root_resize)

    def _build_main_tab(self) -> None:
        # Step 1: Browser & Login
        step1 = ttk.LabelFrame(self.tab_main, text=strings_vi.STEP1_TITLE, padding=8)
        step1.pack(fill="x", pady=(0, 6))

        ttk.Button(step1, text=strings_vi.STEP1_BTN_OPEN, command=self._on_open_browser).pack(
            side="left", padx=(0, 6)
        )
        ttk.Button(step1, text="Kiểm tra đăng nhập", command=self._on_check_login).pack(
            side="left", padx=(0, 12)
        )
        self.lbl_login_status = ttk.Label(
            step1, text=strings_vi.LOGIN_NOT_LOGGED_IN, foreground="#b45309", font=("Segoe UI", 9, "bold")
        )
        self.lbl_login_status.pack(side="left")

        # Step 2: Excel selection
        step2 = ttk.LabelFrame(self.tab_main, text=strings_vi.STEP2_TITLE, padding=8)
        step2.pack(fill="x", pady=(0, 6))

        row2a = ttk.Frame(step2)
        row2a.pack(fill="x", pady=(0, 4))
        ttk.Button(row2a, text=strings_vi.STEP2_BTN_BROWSE, command=self._on_browse_excel).pack(
            side="left", padx=(0, 8)
        )
        self.lbl_excel_path = ttk.Label(row2a, text="Chưa chọn file", foreground="#555")
        self.lbl_excel_path.pack(side="left", fill="x", expand=True)

        row2b = ttk.Frame(step2)
        row2b.pack(fill="x", pady=(0, 4))
        ttk.Label(row2b, text=strings_vi.STEP2_SHEET_LABEL).pack(side="left")
        self.var_sheet = tk.StringVar()
        self.cmb_sheet = ttk.Combobox(row2b, textvariable=self.var_sheet, state="readonly", width=22)
        self.cmb_sheet.pack(side="left", padx=(4, 12))
        self.cmb_sheet.bind("<<ComboboxSelected>>", lambda _e: self._inspect_selected_sheet())

        ttk.Label(row2b, text=strings_vi.STEP2_PHONE_COL_LABEL).pack(side="left")
        self.var_phone_col = tk.StringVar()
        self.cmb_phone_col = ttk.Combobox(
            row2b, textvariable=self.var_phone_col, state="readonly", width=20
        )
        self.cmb_phone_col.pack(side="left", padx=(4, 12))
        self.cmb_phone_col.bind("<<ComboboxSelected>>", lambda _e: self._prepare_job_from_sheet())

        ttk.Label(row2b, text=strings_vi.STEP2_START_ROW_LABEL).pack(side="left")
        self.var_start_row = tk.IntVar(value=2)
        self.spn_start_row = ttk.Spinbox(
            row2b, from_=1, to=999999, textvariable=self.var_start_row, width=8
        )
        self.spn_start_row.pack(side="left", padx=(4, 6))
        ttk.Button(row2b, text="Áp dụng dòng", command=self._prepare_job_from_sheet).pack(side="left")

        self.lbl_excel_summary = ttk.Label(step2, text="", foreground="#1f2937")
        self.lbl_excel_summary.pack(fill="x")

        # Step 3: Confirm group
        step3 = ttk.LabelFrame(self.tab_main, text=strings_vi.STEP3_TITLE, padding=8)
        step3.pack(fill="x", pady=(0, 6))

        ttk.Button(step3, text=strings_vi.STEP3_BTN_CONFIRM, command=self._on_confirm_group).pack(
            side="left", padx=(0, 12)
        )
        self.lbl_group_info = ttk.Label(
            step3, text=strings_vi.STEP3_GROUP_NONE, font=("Segoe UI", 9, "bold")
        )
        self.lbl_group_info.pack(side="left")

        # Controls bar
        ctrl = ttk.Frame(self.tab_main)
        ctrl.pack(fill="x", pady=(0, 6))

        self.btn_start = ttk.Button(ctrl, text=strings_vi.BTN_START, command=self._on_start)
        self.btn_start.pack(side="left", padx=(0, 6))
        self.btn_pause = ttk.Button(ctrl, text=strings_vi.BTN_PAUSE, command=self._on_pause)
        self.btn_pause.pack(side="left", padx=(0, 6))
        self.btn_resume = ttk.Button(ctrl, text=strings_vi.BTN_RESUME, command=self._on_resume)
        self.btn_resume.pack(side="left", padx=(0, 6))
        self.btn_stop = ttk.Button(ctrl, text=strings_vi.BTN_STOP, command=self._on_stop)
        self.btn_stop.pack(side="left", padx=(0, 16))

        self.lbl_state = ttk.Label(
            ctrl,
            text=f"Trạng thái: {strings_vi.STATE_LABELS['IDLE']}",
            font=("Segoe UI", 9, "bold"),
        )
        self.lbl_state.pack(side="left")

        self.lbl_batch_countdown = ttk.Label(
            ctrl,
            text="",
            foreground="#1d4ed8",
            font=("Segoe UI", 9, "bold"),
        )
        self.lbl_batch_countdown.pack(side="left", padx=(12, 0))

        # Dashboard metrics
        dash = ttk.LabelFrame(self.tab_main, text="Tiến độ & Thống kê", padding=8)
        dash.pack(fill="x", pady=(0, 6))

        self.lbl_row_progress = ttk.Label(
            dash,
            text="Vị trí dữ liệu Excel: —",
            font=("Segoe UI", 9, "bold"),
        )
        self.lbl_row_progress.pack(fill="x", pady=(0, 2))

        self.lbl_stats_main = ttk.Label(
            dash,
            text="Đã xử lý: 0/0 | Đã thêm: 0 | Đã trong nhóm: 0 | Không có TK: 0 | Quét lại: 0 | Lỗi: 0",
        )
        self.lbl_stats_main.pack(fill="x")

        self.lbl_stats_rate = ttk.Label(
            dash,
            text="Tỉ lệ tìm thấy gần nhất: — | Lượt từ lần giới hạn trước: 0",
        )
        self.lbl_stats_rate.pack(fill="x", pady=(2, 4))

        self.lbl_blocks = ttk.Label(dash, text="Theo lô 50 số: —", wraplength=900, justify="left")
        self.lbl_blocks.pack(fill="x")

        # Logs & output buttons
        log_frame = ttk.LabelFrame(self.tab_main, text="Nhật ký hoạt động (100 dòng gần nhất)", padding=6)
        log_frame.pack(fill="both", expand=True)

        self.txt_logs = scrolledtext.ScrolledText(
            log_frame, height=8, state="disabled", font=("Consolas", 9)
        )
        self.txt_logs.pack(fill="both", expand=True, pady=(0, 6))

        footer_btns = ttk.Frame(log_frame)
        footer_btns.pack(fill="x")
        self.btn_open_results = ttk.Button(
            footer_btns, text=strings_vi.BTN_OPEN_RESULTS, command=self._on_open_results
        )
        self.btn_open_results.pack(side="left", padx=(0, 8))
        ttk.Button(footer_btns, text=strings_vi.BTN_OPEN_LOGS, command=self._on_open_logs).pack(
            side="left"
        )

    def _build_settings_tab(self) -> None:
        # Presets
        top_box = ttk.LabelFrame(self.tab_settings, text="Chế độ tốc độ", padding=10)
        top_box.pack(fill="x", pady=(0, 8))

        preset_row = ttk.Frame(top_box)
        preset_row.pack(fill="x")
        ttk.Label(preset_row, text="Cấu hình nhanh:").pack(side="left", padx=(0, 8))
        self.var_preset = tk.StringVar(value=self.config.preset)
        for key, label in strings_vi.PRESET_LABELS.items():
            ttk.Radiobutton(
                preset_row,
                text=label,
                value=key,
                variable=self.var_preset,
                command=lambda k=key: self._on_select_preset(k),
            ).pack(side="left", padx=(0, 12))

        # Collapsible Advanced section
        adv_toggle_row = ttk.Frame(self.tab_settings)
        adv_toggle_row.pack(fill="x", pady=(0, 4))
        self._adv_visible = False
        self.btn_toggle_adv = ttk.Button(
            adv_toggle_row, text="▶ Cài đặt nâng cao", command=self._toggle_advanced
        )
        self.btn_toggle_adv.pack(side="left")

        self.adv_frame = ttk.LabelFrame(self.tab_settings, text="Thông số chi tiết", padding=10)

        self.var_lookup_min = tk.DoubleVar(value=self.config.lookup_delay_sec[0])
        self.var_lookup_max = tk.DoubleVar(value=self.config.lookup_delay_sec[1])
        self.var_type_min = tk.IntVar(value=self.config.typing_delay_ms[0])
        self.var_type_max = tk.IntVar(value=self.config.typing_delay_ms[1])
        self.var_empty_ms = tk.IntVar(value=self.config.empty_confirm_ms)
        self.var_timeout_sec = tk.DoubleVar(value=self.config.lookup_timeout_sec)
        self.var_batch_size = tk.IntVar(value=self.config.add_batch_size)
        self.var_rest_min = tk.DoubleVar(value=self.config.batch_rest_sec[0])
        self.var_rest_max = tk.DoubleVar(value=self.config.batch_rest_sec[1])
        self.var_window_size = tk.IntVar(value=self.config.window_size)
        self.var_min_hit_rate = tk.DoubleVar(value=self.config.min_hit_rate)
        self.var_miss_streak = tk.IntVar(value=self.config.miss_streak_trigger)
        self.var_cooldown_min = tk.IntVar(value=self.config.cooldown_minutes)
        self.var_auto_resume = tk.BooleanVar(value=self.config.auto_resume)
        self.var_pq_enabled = tk.BooleanVar(value=self.config.proactive_quota.enabled)
        self.var_pq_max = tk.IntVar(value=self.config.proactive_quota.max_lookups)
        self.var_pq_min = tk.IntVar(value=self.config.proactive_quota.per_minutes)
        self.var_daily_cap = tk.IntVar(value=self.config.daily_cap_lookups)
        self.var_unlimited_cap = tk.BooleanVar(value=(self.config.daily_cap_lookups <= 0))
        self._last_nonzero_cap = self.config.daily_cap_lookups if self.config.daily_cap_lookups > 0 else 350
        self.var_update_url = tk.StringVar(value=self.config.update_url)

        fields = [
            (
                "Độ trễ giữa các lượt tìm (giây min / max):",
                self.var_lookup_min,
                self.var_lookup_max,
                "Nghỉ ngẫu nhiên giữa mỗi SĐT để tránh thao tác quá nhanh.",
            ),
            (
                "Độ trễ gõ từng phím (ms min / max):",
                self.var_type_min,
                self.var_type_max,
                "Tốc độ gõ từng chữ số như người thật vào ô tìm kiếm.",
            ),
            (
                "Thời gian chờ xác nhận không thấy (ms):",
                self.var_empty_ms,
                None,
                "Chờ ổn định sau khi hiện trống/ẩn để tránh đọc nhầm khi mạng chậm.",
            ),
            (
                "Timeout mỗi lượt tìm (giây):",
                self.var_timeout_sec,
                None,
                "Thời gian tối đa chờ phản hồi cho 1 SĐT (quá giờ sẽ thử lại 1 lần).",
            ),
            (
                "Số người chọn trước khi bấm Thêm:",
                self.var_batch_size,
                None,
                "Số người tick tối đa trong 1 đợt rồi tự bấm nút Thêm và mở lại hộp thoại.",
            ),
            (
                "Nghỉ giữa các lần Thêm (giây min / max):",
                self.var_rest_min,
                self.var_rest_max,
                "Thời gian nghỉ ngẫu nhiên sau khi bấm Thêm xong 1 đợt.",
            ),
            (
                "Cửa sổ đánh giá tỉ lệ tìm thấy (số lượt):",
                self.var_window_size,
                None,
                "Số lượt quét gần nhất dùng để tính tỉ lệ ra số (mặc định 30).",
            ),
            (
                "Ngưỡng tỉ lệ tìm thấy tối thiểu (0..1):",
                self.var_min_hit_rate,
                None,
                "Dưới mức này (0.10 = 10%) khi đủ cửa sổ sẽ tạm nghỉ chờ phục hồi.",
            ),
            (
                "Số lượt không thấy liên tiếp tạm nghỉ:",
                self.var_miss_streak,
                None,
                "Trượt liên tiếp từng này số sẽ tạm nghỉ chờ phục hồi (tự giãn dần nếu tiếp tục trượt).",
            ),
            (
                "Thời gian nghỉ lần đầu (phút):",
                self.var_cooldown_min,
                None,
                "Thời gian nghỉ lần đầu khi nghi giới hạn (tự giãn 1x → 2x → 4x tối đa 60 phút nếu vẫn trượt).",
            ),
            (
                "Giới hạn lượt quét trong ngày:",
                self.var_daily_cap,
                None,
                "Đạt mốc này trong ngày tool tự tạm dừng (chọn Không giới hạn để chạy liên tục).",
            ),
            (
                "Hạn mức chủ động (số lượt / phút):",
                self.var_pq_max,
                self.var_pq_min,
                "Tạm nghỉ chờ khi chạm X lượt trong Y phút (chỉ chạy khi tick bật bên dưới).",
            ),
        ]

        self.adv_frame.columnconfigure(3, weight=1)
        self.entry_daily_cap: ttk.Entry | None = None
        for r_idx, (label, v1, v2, note) in enumerate(fields):
            ttk.Label(self.adv_frame, text=label).grid(row=r_idx, column=0, sticky="w", pady=2)
            entry = ttk.Entry(self.adv_frame, textvariable=v1, width=10)
            entry.grid(row=r_idx, column=1, sticky="w", padx=6, pady=2)
            if v1 is self.var_daily_cap:
                self.entry_daily_cap = entry
                ttk.Checkbutton(
                    self.adv_frame,
                    text="Không giới hạn",
                    variable=self.var_unlimited_cap,
                    command=self._on_toggle_unlimited_cap,
                ).grid(row=r_idx, column=2, sticky="w", padx=6, pady=2)
            if v2 is not None:
                ttk.Entry(self.adv_frame, textvariable=v2, width=10).grid(
                    row=r_idx, column=2, sticky="w", padx=6, pady=2
                )
            ttk.Label(
                self.adv_frame,
                text=note,
                foreground="#4b5563",
                font=("Segoe UI", 8),
                wraplength=430,
                justify="left",
            ).grid(row=r_idx, column=3, sticky="w", padx=(10, 0), pady=2)

        self._sync_daily_cap_ui()

        next_r = len(fields)
        ttk.Checkbutton(
            self.adv_frame,
            text="Tự động chạy tiếp sau khi hết thời gian nghỉ",
            variable=self.var_auto_resume,
        ).grid(row=next_r, column=0, columnspan=4, sticky="w", pady=3)
        ttk.Checkbutton(
            self.adv_frame,
            text="Bật hạn mức chủ động (tạm nghỉ trước khi chạm giới hạn)",
            variable=self.var_pq_enabled,
        ).grid(row=next_r + 1, column=0, columnspan=4, sticky="w", pady=3)

        ttk.Label(self.adv_frame, text="URL kiểm tra cập nhật:").grid(
            row=next_r + 2, column=0, sticky="w", pady=3
        )
        ttk.Entry(self.adv_frame, textvariable=self.var_update_url, width=38).grid(
            row=next_r + 2, column=1, columnspan=2, sticky="w", padx=6, pady=3
        )
        ttk.Label(
            self.adv_frame,
            text="Link tải bản mới (mở trình duyệt khi bấm Kiểm tra cập nhật).",
            foreground="#4b5563",
            font=("Segoe UI", 8),
        ).grid(row=next_r + 2, column=3, sticky="w", padx=(10, 0), pady=3)

        self.btn_reset_defaults = ttk.Button(
            self.adv_frame,
            text=strings_vi.BTN_RESET_DEFAULTS,
            command=self._on_reset_defaults,
        )
        self.btn_reset_defaults.grid(row=next_r + 3, column=0, sticky="w", pady=(8, 2))
        ttk.Label(
            self.adv_frame,
            text="Đưa toàn bộ thông số nâng cao về mặc định ban đầu.",
            foreground="#4b5563",
            font=("Segoe UI", 8),
        ).grid(row=next_r + 3, column=1, columnspan=3, sticky="w", padx=(6, 0), pady=(8, 2))

        # Save + Check update buttons
        self.settings_actions = ttk.Frame(self.tab_settings)
        self.settings_actions.pack(fill="x", pady=10)
        ttk.Button(
            self.settings_actions, text=strings_vi.BTN_SAVE_SETTINGS, command=self._on_save_settings
        ).pack(side="left", padx=(0, 10))
        ttk.Button(
            self.settings_actions, text=strings_vi.BTN_CHECK_UPDATE, command=self._on_check_update
        ).pack(side="left")

    # --- Actions ---

    def _on_open_browser(self) -> None:
        self.cmd_queue.put(CmdLaunchBrowser())

    def _on_check_login(self) -> None:
        self.cmd_queue.put(CmdCheckLogin())

    def _on_browse_excel(self) -> None:
        chosen = filedialog.askopenfilename(
            title="Chọn file Excel danh sách SĐT",
            filetypes=[("Excel files", "*.xlsx"), ("All files", "*.*")],
        )
        if not chosen:
            return
        self.excel_path = Path(chosen)
        self.lbl_excel_path.config(text=str(self.excel_path))
        try:
            sheets = list_sheets(self.excel_path)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("Lỗi đọc file Excel", f"Không thể mở file:\n{exc}")
            return
        self.cmb_sheet["values"] = sheets
        if sheets:
            self.var_sheet.set(sheets[0])
            self._inspect_selected_sheet()

    def _inspect_selected_sheet(self) -> None:
        if not self.excel_path or not self.var_sheet.get():
            return
        try:
            ins = inspect_sheet(self.excel_path, self.var_sheet.get())
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("Lỗi đọc sheet", f"Không thể phân tích sheet:\n{exc}")
            return

        self.current_inspection = ins
        col_options = [f"{idx + 1}: {name or '(trống)'}" for idx, name in enumerate(ins.headers)]
        self.cmb_phone_col["values"] = col_options
        if ins.phone_col_idx is not None and ins.phone_col_idx < len(col_options):
            self.var_phone_col.set(col_options[ins.phone_col_idx])
        elif col_options:
            self.var_phone_col.set(col_options[0])

        self.var_start_row.set(ins.suggested_start_row)
        self._prepare_job_from_sheet()

    def _selected_phone_col_index(self) -> int | None:
        val = self.var_phone_col.get()
        if not val or ":" not in val:
            return self.current_inspection.phone_col_idx if self.current_inspection else None
        try:
            return int(val.split(":", 1)[0]) - 1
        except ValueError:
            return None

    def _prepare_job_from_sheet(self) -> None:
        if not self.excel_path or not self.current_inspection:
            return
        col_idx = self._selected_phone_col_index()
        if col_idx is None:
            return
        try:
            start_row = max(self.current_inspection.first_data_row, int(self.var_start_row.get()))
        except (ValueError, tk.TclError):
            start_row = self.current_inspection.suggested_start_row
            self.var_start_row.set(start_row)

        try:
            rows = read_sheet_rows(
                self.excel_path,
                self.current_inspection.sheet_name,
                self.current_inspection,
                phone_col_idx=col_idx,
            )
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("Lỗi đọc dữ liệu", str(exc))
            return

        summary = prepare_phone_entries(rows, start_row=start_row)
        self.current_summary = summary
        self.results_path = default_results_path(self.excel_path, self.current_inspection.sheet_name)

        self.lbl_excel_summary.config(
            text=(
                f"Tổng dòng từ dòng {start_row}: {summary.total_rows} | "
                f"Hợp lệ duy nhất: {summary.valid_unique} | "
                f"Không hợp lệ: {summary.invalid} | "
                f"Trùng: {summary.duplicates} | "
                f"Ô tách nhiều số: {summary.multi_cell_splits}"
            )
        )
        self.cmd_queue.put(
            CmdLoadJob(
                input_path=self.excel_path,
                sheet=self.current_inspection.sheet_name,
                start_row=start_row,
                group_name=self.confirmed_group_name,
                entries=summary.entries,
                results_path=self.results_path,
            )
        )
        self._refresh_button_states()

    def _on_confirm_group(self) -> None:
        self.cmd_queue.put(CmdConfirmGroup())

    def _on_start(self) -> None:
        self.cmd_queue.put(CmdStart())

    def _on_pause(self) -> None:
        self.cmd_queue.put(CmdPause())

    def _on_resume(self) -> None:
        self.cmd_queue.put(CmdResume())

    def _on_stop(self) -> None:
        self.cmd_queue.put(CmdStop())

    def _on_banner_action(self) -> None:
        if self._banner_action_mode == "retry":
            self.cmd_queue.put(CmdRetryThrottle())

    def _on_select_preset(self, preset_key: str) -> None:
        values = PRESETS[preset_key]
        self.var_lookup_min.set(values["lookup_delay_sec"][0])
        self.var_lookup_max.set(values["lookup_delay_sec"][1])
        self.var_batch_size.set(values["add_batch_size"])
        self.var_rest_min.set(values["batch_rest_sec"][0])
        self.var_rest_max.set(values["batch_rest_sec"][1])
        self.var_daily_cap.set(values["daily_cap_lookups"])
        self._sync_daily_cap_ui()
        apply_preset(self.config, preset_key)

    def _on_toggle_unlimited_cap(self) -> None:
        if self.var_unlimited_cap.get():
            try:
                cur = int(self.var_daily_cap.get())
                if cur > 0:
                    self._last_nonzero_cap = cur
            except (ValueError, tk.TclError):
                pass
            self.var_daily_cap.set(0)
            if self.entry_daily_cap is not None:
                self.entry_daily_cap.config(state="disabled")
        else:
            if self.entry_daily_cap is not None:
                self.entry_daily_cap.config(state="normal")
            try:
                cur = int(self.var_daily_cap.get())
            except (ValueError, tk.TclError):
                cur = 0
            if cur <= 0:
                self.var_daily_cap.set(self._last_nonzero_cap)

    def _sync_daily_cap_ui(self) -> None:
        try:
            cur = int(self.var_daily_cap.get())
        except (ValueError, tk.TclError):
            cur = 0
        unlimited = cur <= 0
        self.var_unlimited_cap.set(unlimited)
        if self.entry_daily_cap is not None:
            self.entry_daily_cap.config(state="disabled" if unlimited else "normal")

    def _toggle_advanced(self) -> None:
        self._adv_visible = not self._adv_visible
        if self._adv_visible:
            self.btn_toggle_adv.config(text="▼ Cài đặt nâng cao")
            self.adv_frame.pack(fill="x", pady=4, before=self.settings_actions)
        else:
            self.btn_toggle_adv.config(text="▶ Cài đặt nâng cao")
            self.adv_frame.pack_forget()

    def _apply_advanced_defaults(self) -> None:
        """Reset all advanced settings variables and preset back to AppConfig defaults."""
        defaults = AppConfig()
        self.var_preset.set(defaults.preset)
        self.var_lookup_min.set(defaults.lookup_delay_sec[0])
        self.var_lookup_max.set(defaults.lookup_delay_sec[1])
        self.var_type_min.set(defaults.typing_delay_ms[0])
        self.var_type_max.set(defaults.typing_delay_ms[1])
        self.var_empty_ms.set(defaults.empty_confirm_ms)
        self.var_timeout_sec.set(defaults.lookup_timeout_sec)
        self.var_batch_size.set(defaults.add_batch_size)
        self.var_rest_min.set(defaults.batch_rest_sec[0])
        self.var_rest_max.set(defaults.batch_rest_sec[1])
        self.var_window_size.set(defaults.window_size)
        self.var_min_hit_rate.set(defaults.min_hit_rate)
        self.var_miss_streak.set(defaults.miss_streak_trigger)
        self.var_cooldown_min.set(defaults.cooldown_minutes)
        self.var_auto_resume.set(defaults.auto_resume)
        self.var_pq_enabled.set(defaults.proactive_quota.enabled)
        self.var_pq_max.set(defaults.proactive_quota.max_lookups)
        self.var_pq_min.set(defaults.proactive_quota.per_minutes)
        self.var_daily_cap.set(defaults.daily_cap_lookups)
        self._sync_daily_cap_ui()
        self.var_update_url.set(defaults.update_url)

    def _on_reset_defaults(self) -> None:
        if not messagebox.askyesno(
            strings_vi.BTN_RESET_DEFAULTS,
            "Đưa toàn bộ thông số trong Cài đặt nâng cao về mặc định (Cân bằng)?",
        ):
            return
        self._apply_advanced_defaults()
        self._save_current_settings(show_notice=False)
        messagebox.showinfo("Đã khôi phục", "Đã đưa các thông số nâng cao về mặc định và lưu lại.")

    def _save_current_settings(self, *, show_notice: bool = True) -> None:
        try:
            self.config.preset = self.var_preset.get()
            self.config.lookup_delay_sec = (float(self.var_lookup_min.get()), float(self.var_lookup_max.get()))
            self.config.typing_delay_ms = (int(self.var_type_min.get()), int(self.var_type_max.get()))
            self.config.empty_confirm_ms = int(self.var_empty_ms.get())
            self.config.lookup_timeout_sec = float(self.var_timeout_sec.get())
            self.config.add_batch_size = int(self.var_batch_size.get())
            self.config.batch_rest_sec = (float(self.var_rest_min.get()), float(self.var_rest_max.get()))
            self.config.window_size = int(self.var_window_size.get())
            self.config.min_hit_rate = float(self.var_min_hit_rate.get())
            self.config.miss_streak_trigger = int(self.var_miss_streak.get())
            self.config.cooldown_minutes = int(self.var_cooldown_min.get())
            self.config.auto_resume = bool(self.var_auto_resume.get())
            self.config.proactive_quota.enabled = bool(self.var_pq_enabled.get())
            self.config.proactive_quota.max_lookups = int(self.var_pq_max.get())
            self.config.proactive_quota.per_minutes = int(self.var_pq_min.get())
            if self.var_unlimited_cap.get():
                self.var_daily_cap.set(0)
            self.config.daily_cap_lookups = int(self.var_daily_cap.get())
            if self.config.daily_cap_lookups > 0:
                self._last_nonzero_cap = self.config.daily_cap_lookups
            self.config.update_url = self.var_update_url.get().strip()
        except (ValueError, tk.TclError) as exc:
            messagebox.showerror("Giá trị không hợp lệ", f"Vui lòng kiểm tra lại các ô số:\n{exc}")
            return

        save_config(self.config)
        self.cmd_queue.put(CmdUpdateConfig(config=self.config))
        if show_notice:
            messagebox.showinfo("Đã lưu", "Đã lưu cài đặt thành công.")

    def _on_save_settings(self) -> None:
        self._save_current_settings(show_notice=True)

    def _on_check_update(self) -> None:
        url = self.var_update_url.get().strip() or self.config.update_url
        if not url:
            messagebox.showinfo("Cập nhật", "Chưa cấu hình URL cập nhật.")
            return
        webbrowser.open(url)

    def _on_open_results(self) -> None:
        if not self.results_path or not self.results_path.exists():
            messagebox.showinfo("Chưa có file", "File kết quả chưa được tạo.")
            return
        os.startfile(str(self.results_path))  # type: ignore[attr-defined]

    def _on_open_logs(self) -> None:
        os.startfile(str(get_logs_dir()))  # type: ignore[attr-defined]

    def _on_close(self) -> None:
        if self.worker_state == "RUNNING":
            if not messagebox.askyesno(
                "Xác nhận thoát",
                "Tool đang chạy. Bạn có chắc muốn dừng và đóng ứng dụng không? Tiến độ đã được lưu.",
            ):
                return
        self.cmd_queue.put(CmdShutdown())
        self.root.destroy()

    # --- Event handling from worker ---

    def _poll_events(self) -> None:
        while True:
            try:
                evt = self.evt_queue.get_nowait()
            except queue.Empty:
                break
            self._handle_event(evt)
        self.root.after(100, self._poll_events)

    def _handle_event(self, evt: Any) -> None:
        if isinstance(evt, EvtStateChanged):
            self.worker_state = evt.state
            label = strings_vi.STATE_LABELS.get(evt.state, evt.state)
            self.lbl_state.config(text=f"Trạng thái: {label}")
            if evt.state != "RUNNING":
                self.lbl_batch_countdown.config(text="")
            self._refresh_button_states()

        elif isinstance(evt, EvtLoginStatus):
            self.logged_in = evt.logged_in
            self.lbl_login_status.config(
                text=evt.message,
                foreground="#15803d" if evt.logged_in else "#b45309",
            )
            self._refresh_button_states()

        elif isinstance(evt, EvtGroupConfirmed):
            if evt.ok:
                prev_group = self.confirmed_group_name
                self.confirmed_group_name = evt.group_name
                self.confirmed_member_count = evt.member_count
                self.lbl_group_info.config(
                    text=f"{evt.group_name} ({evt.member_count} thành viên)",
                    foreground="#15803d",
                )
                if (
                    prev_group
                    and prev_group != evt.group_name
                    and self.excel_path is not None
                    and self.current_inspection is not None
                ):
                    self.results_path = default_results_path(
                        self.excel_path, self.current_inspection.sheet_name
                    )
            else:
                messagebox.showwarning("Chưa xác nhận được nhóm", evt.error)
            self._refresh_button_states()

        elif isinstance(evt, EvtStatsUpdated):
            c = evt.counts
            added = c.get("ADDED", 0)
            already = c.get("ALREADY_MEMBER", 0)
            no_acc = c.get("NO_ACCOUNT", 0) + c.get("NO_ACCOUNT_UNCONFIRMED", 0)
            unknown = c.get("UNKNOWN", 0)
            recheck = c.get("RECHECK", 0) + c.get("UNVERIFIED", 0)
            err = c.get("ERROR", 0)
            selected = c.get("SELECTED", 0)
            pending = c.get("PENDING", 0)
            total_lookup = added + already + no_acc + unknown + recheck + err + selected + pending
            processed = added + already + no_acc + unknown + err + selected
            self.lbl_stats_main.config(
                text=(
                    f"Đã xử lý: {processed}/{total_lookup} | Đã thêm: {added} | "
                    f"Đã trong nhóm: {already} | Không có TK: {no_acc} | "
                    f"Không xác định: {unknown} | Quét lại: {recheck} | Lỗi: {err}"
                )
            )
            if evt.current_row is not None and evt.max_row is not None:
                stt_part = f" (STT: {evt.current_stt})" if evt.current_stt else ""
                self.lbl_row_progress.config(
                    text=f"Vị trí dữ liệu Excel: Dòng {evt.current_row}{stt_part} / Dòng cuối {evt.max_row}"
                )
            elif evt.max_row is not None:
                self.lbl_row_progress.config(
                    text=f"Vị trí dữ liệu Excel: Chưa quét / Dòng cuối {evt.max_row}"
                )
            rate_str = f"{evt.rolling_hit_rate:.1%}" if evt.rolling_hit_rate is not None else "—"
            self.lbl_stats_rate.config(
                text=f"Tỉ lệ tìm thấy gần nhất: {rate_str} | Lượt từ lần giới hạn trước: {evt.lookups_since_throttle}"
            )
            if evt.blocks:
                parts = [f"Lô {b['block']}: {b['found']}/{b['total']}" for b in evt.blocks]
                self.lbl_blocks.config(text="Theo lô 50 số: " + " | ".join(parts))
            if evt.results_path:
                self.results_path = Path(evt.results_path)

        elif isinstance(evt, EvtBatchCountdown):
            if evt.remaining_sec is not None and evt.remaining_sec > 0:
                self.lbl_batch_countdown.config(
                    text=f"Đang nghỉ sau khi thêm nhóm: còn {evt.remaining_sec}s đến lượt quét tiếp theo"
                )
            else:
                self.lbl_batch_countdown.config(text="")

        elif isinstance(evt, EvtBanner):
            self._show_banner(
                evt.level,
                evt.message,
                action_mode="retry" if evt.manual_retry else None,
                action_text=strings_vi.BTN_RETRY_NOW,
            )

        elif isinstance(evt, EvtLogLine):
            self._append_log_line(evt.line)

        elif isinstance(evt, EvtError):
            messagebox.showerror("Lỗi", evt.message)

    def _show_banner(
        self,
        level: str,
        message: str,
        *,
        action_mode: str | None = None,
        action_text: str = "",
    ) -> None:
        if level == "none" or not message:
            self.banner_frame.pack_forget()
            return
        # Keep banner compact so long stack/call-log details never push controls off laptop screens.
        compact = " ".join(part.strip() for part in message.splitlines() if part.strip())
        if len(compact) > 220:
            compact = compact[:200].rstrip() + "… (xem chi tiết ở Nhật ký bên dưới)"
        wrap = max(360, (self.root.winfo_width() or 860) - 150)

        bg = "#fee2e2" if level == "red" else "#fef3c7"
        fg = "#991b1b" if level == "red" else "#92400e"
        self.banner_frame.config(bg=bg)
        self.banner_label.config(text=compact, bg=bg, fg=fg, wraplength=wrap)
        self.banner_frame.pack(fill="x", before=self.notebook)
        if action_mode:
            self._banner_action_mode = action_mode
            self.banner_action_btn.config(text=action_text)
            self.banner_action_btn.pack(side="right", padx=(8, 0))
        else:
            self.banner_action_btn.pack_forget()

    def _append_log_line(self, line: str) -> None:
        self.txt_logs.config(state="normal")
        self.txt_logs.insert("end", line + "\n")
        # Keep approximately the last 100 lines
        line_count = int(self.txt_logs.index("end-1c").split(".")[0])
        if line_count > 120:
            self.txt_logs.delete("1.0", f"{line_count - 100}.0")
        self.txt_logs.see("end")
        self.txt_logs.config(state="disabled")

    def _refresh_button_states(self) -> None:
        ready_to_start = (
            self.logged_in
            and bool(self.confirmed_group_name)
            and self.current_summary is not None
            and self.worker_state in ("READY", "LOGGED_IN", "DONE")
        )
        running = self.worker_state == "RUNNING"
        paused = self.worker_state in ("PAUSED_USER", "PAUSED_ERROR")
        throttled = self.worker_state == "PAUSED_THROTTLED"

        self.btn_start.config(state="normal" if ready_to_start else "disabled")
        self.btn_pause.config(state="normal" if running else "disabled")
        self.btn_resume.config(state="normal" if paused else "disabled")
        self.btn_stop.config(state="normal" if (running or paused or throttled) else "disabled")
