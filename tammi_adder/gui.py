"""Tkinter GUI for Tammi Group Adder following the Tammi Web Design System.

Runs strictly on the main thread and communicates with WorkerThread over two queues.
"""

from __future__ import annotations

import os
import queue
import threading
import tkinter as tk
import tkinter.font as tkfont
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk
from typing import Any

from tammi_adder import APP_VERSION, strings_vi, theme_tammi as T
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
from tammi_adder.paths import get_asset_path, get_logs_dir, get_recent_sessions_path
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
from tammi_adder.widgets_tammi import (
    RoundedButton,
    RoundedCard,
    RoundedNavButton,
    RoundedPill,
    load_brand_logo,
)

_BTN_PALETTES: dict[str, dict[str, str]] = {
    "primary": {
        "bg": T.BRAND_PRIMARY,
        "hover": T.BRAND_PRIMARY_HOVER,
        "fg": T.TEXT_ON_BRAND,
        "border": T.BRAND_PRIMARY,
        "disabled_bg": T.BG_DISABLED,
        "disabled_fg": T.TEXT_DISABLED,
        "disabled_border": T.BORDER_CARD,
    },
    "pink": {
        "bg": T.BRAND_SOFT_BG,
        "hover": T.BRAND_SOFT_HOVER,
        "fg": T.BRAND_PRIMARY,
        "border": T.BRAND_SOFT_BORDER,
        "disabled_bg": T.BG_DISABLED,
        "disabled_fg": T.TEXT_DISABLED,
        "disabled_border": T.BORDER_CARD,
    },
    "secondary": {
        "bg": T.BG_CARD,
        "hover": T.BG_HOVER,
        "fg": T.TEXT_PRIMARY,
        "border": T.BORDER_CONTROL,
        "disabled_bg": T.BG_DISABLED,
        "disabled_fg": T.TEXT_DISABLED,
        "disabled_border": T.BORDER_CARD,
    },
    "danger": {
        "bg": T.BG_CARD,
        "hover": T.SEMANTIC_ERROR_BG,
        "fg": T.SEMANTIC_ERROR_FG,
        "border": T.SEMANTIC_ERROR_BORDER,
        "disabled_bg": T.BG_DISABLED,
        "disabled_fg": T.TEXT_DISABLED,
        "disabled_border": T.BORDER_CARD,
    },
}


class TammiAdderApp:
    """Main Tkinter window communicating with WorkerThread over two queues."""

    def __init__(
        self,
        root: tk.Tk,
        cmd_queue: queue.Queue[Any],
        evt_queue: queue.Queue[Any],
        config: AppConfig,
        initial_logs: list[str] | None = None,
        sessions_path: Path | None = None,
    ) -> None:
        self.root = root
        self.cmd_queue = cmd_queue
        self.evt_queue = evt_queue
        self.config = config
        self._recent_sessions_path = sessions_path or get_recent_sessions_path()
        self._recent_sessions: list[RecentSession] = load_recent_sessions(
            path=self._recent_sessions_path
        )
        self._expected_resume_group: str = ""
        self._recent_dismissed: bool = False

        self.root.title(f"{strings_vi.WINDOW_TITLE} v{APP_VERSION}")
        self.root.configure(bg=T.BG_CANVAS)
        self._app_icon_photo: Any = None
        self._apply_window_icon()

        dpi_scale = 1.0
        try:
            dpi_scale = max(1.0, min(2.0, float(self.root.winfo_fpixels("1i")) / 96.0))
        except Exception:  # noqa: BLE001
            dpi_scale = 1.0
        screen_w = max(800, self.root.winfo_screenwidth())
        screen_h = max(600, self.root.winfo_screenheight())
        init_w = min(int(1080 * dpi_scale), max(820, screen_w - 60))
        init_h = min(int(760 * dpi_scale), max(580, screen_h - 80))
        min_w = min(int(820 * dpi_scale), max(660, screen_w - 80))
        min_h = min(int(520 * dpi_scale), max(440, screen_h - 120))
        self.root.geometry(f"{init_w}x{init_h}")
        self.root.minsize(min_w, min_h)

        self._font_family = self._resolve_font_family()
        self._mono_family = self._resolve_mono_font()
        self._configure_ttk_styles()

        self.worker_state = "IDLE"
        self.logged_in = False
        self.confirmed_group_name = ""
        self.confirmed_member_count: int | None = None
        self._active_tab = "main"
        self._is_recheck_phase = False

        self.excel_path: Path | None = None
        self.current_inspection: SheetInspection | None = None
        self.current_summary: PhoneBatchSummary | None = None
        self.results_path: Path | None = None
        self._latest_update: UpdateInfo | None = None
        self._update_in_progress = False

        self._build_ui()
        if initial_logs:
            for line in initial_logs:
                self._append_log_line(line)

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.after(100, self._poll_events)
        self.root.after(2000, self._schedule_startup_update_check)

    # --- Theme & styling helpers ---

    def _apply_window_icon(self) -> None:
        """Replace default Tk feather icon with crisp Tammi T+ crimson brand icon."""
        try:
            ico_path = get_asset_path("tammi_adder.ico")
            if ico_path.exists():
                self.root.iconbitmap(default=str(ico_path))
        except Exception:  # noqa: BLE001
            pass
        try:
            logo = load_brand_logo(self.root, size=64)
            if logo is not None:
                self._app_icon_photo = logo
                self.root.iconphoto(True, logo)
        except Exception:  # noqa: BLE001
            pass

    def _resolve_font_family(self) -> str:
        """Use native Windows ClearType-hinted Segoe UI for crisp Vietnamese rendering."""
        try:
            available = set(tkfont.families(self.root))
        except Exception:  # noqa: BLE001
            available = set()
        for candidate in ("Segoe UI", "Segoe UI Variable Text"):
            if candidate in available:
                return candidate
        return "Segoe UI"

    def _resolve_mono_font(self) -> str:
        try:
            available = set(tkfont.families(self.root))
        except Exception:  # noqa: BLE001
            available = set()
        for candidate in ("Cascadia Mono", "Consolas"):
            if candidate in available:
                return candidate
        return "Consolas"

    def _configure_ttk_styles(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except Exception:  # noqa: BLE001
            pass

        f_base = (self._font_family, 9)
        f_bold = (self._font_family, 9, "bold")
        style.configure(".", background=T.BG_CARD, foreground=T.TEXT_PRIMARY, font=f_base)
        style.configure("Tammi.TFrame", background=T.BG_CARD)
        style.configure("TammiCanvas.TFrame", background=T.BG_CANVAS)
        style.configure("Tammi.TLabel", background=T.BG_CARD, foreground=T.TEXT_PRIMARY, font=f_base)
        style.configure("TammiMuted.TLabel", background=T.BG_CARD, foreground=T.TEXT_TERTIARY, font=f_base)
        style.configure("TammiBold.TLabel", background=T.BG_CARD, foreground=T.TEXT_PRIMARY, font=f_bold)
        style.configure(
            "Tammi.TEntry",
            fieldbackground=T.BG_INPUT,
            background=T.BG_INPUT,
            foreground=T.TEXT_PRIMARY,
            bordercolor=T.BORDER_MUTED,
            lightcolor=T.BORDER_MUTED,
            darkcolor=T.BORDER_MUTED,
            padding=(6, 4),
        )
        style.map(
            "Tammi.TEntry",
            bordercolor=[("focus", T.BRAND_PRIMARY)],
            fieldbackground=[("disabled", T.BG_HOVER)],
        )
        style.configure(
            "Tammi.TCombobox",
            fieldbackground=T.BG_INPUT,
            background=T.BG_CARD,
            foreground=T.TEXT_PRIMARY,
            bordercolor=T.BORDER_MUTED,
            arrowcolor=T.TEXT_SECONDARY,
            padding=(6, 4),
        )
        style.map(
            "Tammi.TCombobox",
            fieldbackground=[("readonly", T.BG_INPUT)],
            bordercolor=[("focus", T.BRAND_PRIMARY)],
        )
        style.configure(
            "Tammi.TSpinbox",
            fieldbackground=T.BG_INPUT,
            background=T.BG_CARD,
            foreground=T.TEXT_PRIMARY,
            bordercolor=T.BORDER_MUTED,
            arrowcolor=T.TEXT_SECONDARY,
            padding=(4, 4),
        )
        style.configure(
            "Tammi.TCheckbutton",
            background=T.BG_CARD,
            foreground=T.TEXT_PRIMARY,
            font=f_base,
        )
        style.map(
            "Tammi.TCheckbutton",
            background=[("active", T.BG_CARD)],
            indicatorcolor=[("selected", T.BRAND_PRIMARY), ("!selected", T.BG_CARD)],
        )
        style.configure(
            "Tammi.TRadiobutton",
            background=T.BG_CARD,
            foreground=T.TEXT_PRIMARY,
            font=f_base,
        )
        style.map(
            "Tammi.TRadiobutton",
            background=[("active", T.BG_CARD)],
            indicatorcolor=[("selected", T.BRAND_PRIMARY), ("!selected", T.BG_CARD)],
        )
        style.configure(
            "Tammi.Vertical.TScrollbar",
            background=T.BORDER_MUTED,
            troughcolor=T.BG_CANVAS,
            bordercolor=T.BG_CANVAS,
            arrowcolor=T.TEXT_TERTIARY,
        )

    def _make_button(
        self,
        parent: tk.Misc,
        text: str,
        command: Any,
        *,
        variant: str = "secondary",
        padx: int = 14,
        pady: int = 6,
        radius: int = 9,
        icon_name: str | None = None,
        parent_bg: str | None = None,
    ) -> RoundedButton:
        pal = _BTN_PALETTES[variant]
        bg_hint = parent_bg
        if bg_hint is None:
            try:
                bg_hint = str(parent.cget("bg"))
            except Exception:  # noqa: BLE001
                bg_hint = T.BG_CARD
        weight = "bold" if variant in ("primary", "pink") else "normal"
        btn = RoundedButton(
            parent,
            text=text,
            command=command,
            palette=pal,
            font=(self._font_family, 9, weight),
            parent_bg=bg_hint,
            radius=radius,
            padx=padx,
            pady=pady,
            icon_name=icon_name,
        )
        btn._tammi_variant = variant  # type: ignore[attr-defined]
        return btn

    def _set_button_enabled(self, btn: RoundedButton, enabled: bool) -> None:
        btn.config(state="normal" if enabled else "disabled")

    def _make_card(
        self,
        parent: tk.Misc,
        title: str,
        *,
        subtitle: str = "",
        expand: bool = False,
        pady_bottom: int = 10,
    ) -> tuple[RoundedCard, tk.Frame]:
        """Build a clean white rounded Tammi card (#FFFFFF + #ECEEF2 hairline on #F5F6F8)."""
        card = RoundedCard(
            parent,
            bg=T.BG_CARD,
            border=T.BORDER_CARD,
            parent_bg=T.BG_CANVAS,
            radius=14,
            padx=16,
            pady=12,
        )
        card.pack(fill="both" if expand else "x", expand=expand, pady=(0, pady_bottom))

        hdr = tk.Frame(card.inner, bg=T.BG_CARD)
        hdr.pack(fill="x", pady=(0, 8))
        tk.Label(
            hdr,
            text=title,
            bg=T.BG_CARD,
            fg=T.TEXT_PRIMARY,
            font=(self._font_family, 10, "bold"),
            anchor="w",
        ).pack(side="left")
        if subtitle:
            tk.Label(
                hdr,
                text=subtitle,
                bg=T.BG_CARD,
                fg=T.TEXT_TERTIARY,
                font=(self._font_family, 8),
                anchor="w",
            ).pack(side="left", padx=(8, 0))

        body = tk.Frame(card.inner, bg=T.BG_CARD)
        body.pack(fill="both" if expand else "x", expand=expand)
        return card, body

    def _make_scrollable_page(self, parent: tk.Misc) -> tuple[tk.Frame, tk.Frame]:
        """Create a vertically scrollable canvas page with Tammi canvas background."""
        outer = tk.Frame(parent, bg=T.BG_CANVAS)
        canvas = tk.Canvas(outer, bg=T.BG_CANVAS, highlightthickness=0, borderwidth=0)
        vbar = ttk.Scrollbar(
            outer, orient="vertical", command=canvas.yview, style="Tammi.Vertical.TScrollbar"
        )
        canvas.configure(yscrollcommand=vbar.set)
        vbar.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)

        inner = tk.Frame(canvas, bg=T.BG_CANVAS, padx=14, pady=12)
        win_id = canvas.create_window((0, 0), window=inner, anchor="nw")

        def _sync_scrollregion(_event: Any = None) -> None:
            canvas.configure(scrollregion=canvas.bbox("all"))

        def _sync_width(event: Any) -> None:
            canvas.itemconfigure(win_id, width=max(320, event.width))

        inner.bind("<Configure>", _sync_scrollregion)
        canvas.bind("<Configure>", _sync_width)

        def _on_mousewheel(event: Any) -> None:
            w = event.widget
            if isinstance(w, tk.Text):
                return
            canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

        def _bind_wheel(_e: Any) -> None:
            canvas.bind_all("<MouseWheel>", _on_mousewheel)

        def _unbind_wheel(_e: Any) -> None:
            canvas.unbind_all("<MouseWheel>")

        outer.bind("<Enter>", _bind_wheel)
        outer.bind("<Leave>", _unbind_wheel)
        return outer, inner

    # --- UI construction ---

    def _build_ui(self) -> None:
        shell = tk.Frame(self.root, bg=T.BG_CANVAS)
        shell.pack(fill="both", expand=True)

        # Left navigation rail (Pure white #FFFFFF + 1px #EFEFEF right divider per Tammi Settings)
        sidebar = tk.Frame(shell, bg=T.BG_SIDEBAR, width=212)
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)
        tk.Frame(shell, bg=T.BORDER_DIVIDER, width=1).pack(side="left", fill="y")

        brand_box = tk.Frame(sidebar, bg=T.BG_SIDEBAR, padx=16, pady=16)
        brand_box.pack(fill="x")

        logo_row = tk.Frame(brand_box, bg=T.BG_SIDEBAR)
        logo_row.pack(fill="x")
        logo_img = load_brand_logo(logo_row, size=36)
        if logo_img is not None:
            self._sidebar_logo_photo = logo_img
            tk.Label(logo_row, image=logo_img, bg=T.BG_SIDEBAR, bd=0).pack(side="left")
        else:
            tk.Label(
                logo_row,
                text="T+",
                bg=T.BRAND_PRIMARY,
                fg=T.TEXT_ON_BRAND,
                font=(self._font_family, 10, "bold"),
                width=3,
                pady=4,
            ).pack(side="left")
        title_col = tk.Frame(logo_row, bg=T.BG_SIDEBAR)
        title_col.pack(side="left", padx=(10, 0))
        tk.Label(
            title_col,
            text="Tammi Adder",
            bg=T.BG_SIDEBAR,
            fg=T.TEXT_PRIMARY,
            font=(self._font_family, 11, "bold"),
            anchor="w",
        ).pack(anchor="w")
        tk.Label(
            title_col,
            text="Quản lý thêm nhóm",
            bg=T.BG_SIDEBAR,
            fg=T.TEXT_TERTIARY,
            font=(self._font_family, 8),
            anchor="w",
        ).pack(anchor="w")

        tk.Frame(sidebar, bg=T.BORDER_DIVIDER, height=1).pack(fill="x", padx=16, pady=(0, 12))

        nav_wrap = tk.Frame(sidebar, bg=T.BG_SIDEBAR, padx=12)
        nav_wrap.pack(fill="x")
        self.nav_btn_main = RoundedNavButton(
            nav_wrap,
            text=strings_vi.TAB_MAIN,
            icon_name="dashboard",
            command=lambda: self._select_tab("main"),
            font_regular=(self._font_family, 9),
            font_bold=(self._font_family, 9, "bold"),
            parent_bg=T.BG_SIDEBAR,
            height=40,
            radius=10,
        )
        self.nav_btn_main.pack(fill="x", pady=(0, 6))

        self.nav_btn_settings = RoundedNavButton(
            nav_wrap,
            text=strings_vi.TAB_SETTINGS,
            icon_name="settings",
            command=lambda: self._select_tab("settings"),
            font_regular=(self._font_family, 9),
            font_bold=(self._font_family, 9, "bold"),
            parent_bg=T.BG_SIDEBAR,
            height=40,
            radius=10,
        )
        self.nav_btn_settings.pack(fill="x")

        # Bottom phase + version block in sidebar (mirrors 'Tammi Web - v1.2.19' footer)
        side_bottom = tk.Frame(sidebar, bg=T.BG_SIDEBAR, padx=14, pady=14)
        side_bottom.pack(side="bottom", fill="x")

        self.phase_card = RoundedCard(
            side_bottom,
            bg=T.BG_SUBTLE,
            border=T.BORDER_CARD,
            parent_bg=T.BG_SIDEBAR,
            radius=10,
            padx=10,
            pady=8,
        )
        self.phase_card.pack(fill="x", pady=(0, 10))
        tk.Label(
            self.phase_card.inner,
            text="Pha xử lý hiện tại",
            bg=T.BG_SUBTLE,
            fg=T.TEXT_QUATERNARY,
            font=(self._font_family, 8),
            anchor="w",
        ).pack(fill="x")
        self.lbl_phase_badge = RoundedPill(
            self.phase_card.inner,
            text="Danh sách chính",
            bg=T.SEMANTIC_INFO_BG,
            fg=T.SEMANTIC_INFO_FG,
            border=T.SEMANTIC_INFO_BORDER,
            parent_bg=T.BG_SUBTLE,
            font=(self._font_family, 8, "bold"),
            padx=8,
            pady=3,
            full_width=True,
            radius=8,
        )
        self.lbl_phase_badge.pack(fill="x", pady=(5, 0))

        tk.Label(
            side_bottom,
            text="Mẹo: Mở cửa sổ Tammi toàn màn hình để thao tác ổn định nhất.",
            bg=T.BG_SIDEBAR,
            fg=T.TEXT_QUATERNARY,
            font=(self._font_family, 8),
            wraplength=180,
            justify="left",
            anchor="w",
        ).pack(fill="x", pady=(0, 10))

        tk.Label(
            side_bottom,
            text=f"Tammi Adder - v{APP_VERSION}",
            bg=T.BG_SIDEBAR,
            fg=T.TEXT_TERTIARY,
            font=(self._font_family, 8, "bold"),
            anchor="w",
        ).pack(fill="x")

        # Right workspace column
        workspace = tk.Frame(shell, bg=T.BG_CANVAS)
        workspace.pack(side="left", fill="both", expand=True)

        # Clean White Header bar (#FFFFFF + 1px #EFEFEF bottom divider per Tammi Settings)
        header = tk.Frame(workspace, bg=T.BG_HEADER, padx=18, pady=12)
        header.pack(fill="x")
        tk.Frame(workspace, bg=T.BORDER_DIVIDER, height=1).pack(fill="x")

        hdr_left = tk.Frame(header, bg=T.BG_HEADER)
        hdr_left.pack(side="left", fill="x", expand=True)
        self.lbl_header_title = tk.Label(
            hdr_left,
            text="Điều khiển & Theo dõi thêm thành viên",
            bg=T.BG_HEADER,
            fg=T.TEXT_PRIMARY,
            font=(self._font_family, 12, "bold"),
            anchor="w",
        )
        self.lbl_header_title.pack(anchor="w")
        self.lbl_header_sub = tk.Label(
            hdr_left,
            text="Quy trình tự động: Quét danh sách chính → Quét lại số chưa có thông tin ở cuối đợt",
            bg=T.BG_HEADER,
            fg=T.TEXT_TERTIARY,
            font=(self._font_family, 8),
            anchor="w",
        )
        self.lbl_header_sub.pack(anchor="w", pady=(2, 0))

        self._hdr_right = tk.Frame(header, bg=T.BG_HEADER)
        self._hdr_right.pack(side="right")

        # Hidden until countdown is active so no empty rectangle appears in header
        self.lbl_batch_countdown = RoundedPill(
            self._hdr_right,
            text="",
            bg=T.SEMANTIC_INFO_BG,
            fg=T.SEMANTIC_INFO_FG,
            border=T.SEMANTIC_INFO_BORDER,
            parent_bg=T.BG_HEADER,
            font=(self._font_family, 8, "bold"),
            padx=11,
            pady=4,
        )

        self.lbl_state = RoundedPill(
            self._hdr_right,
            text=f"Trạng thái: {strings_vi.STATE_LABELS['IDLE']}",
            bg=T.BG_SUBTLE,
            fg=T.TEXT_SECONDARY,
            border=T.BORDER_CARD,
            parent_bg=T.BG_HEADER,
            font=(self._font_family, 9, "bold"),
            padx=12,
            pady=5,
        )
        self.lbl_state.pack(side="left")

        # Online Update Notification Bar (hidden by default; packs above content_stack)
        self.update_bar_frame = tk.Frame(
            workspace,
            bg=T.BRAND_SOFT_BG,
            padx=14,
            pady=7,
            highlightbackground=T.BRAND_SOFT_BORDER,
            highlightthickness=1,
        )
        self.update_bar_label = tk.Label(
            self.update_bar_frame,
            text="",
            bg=T.BRAND_SOFT_BG,
            fg=T.TEXT_PRIMARY,
            anchor="w",
            justify="left",
            wraplength=640,
            font=(self._font_family, 9, "bold"),
        )
        self.update_bar_label.pack(side="left", fill="x", expand=True)
        self.btn_update_now = self._make_button(
            self.update_bar_frame,
            "Cập nhật ngay",
            self._on_install_update,
            variant="primary",
            padx=10,
            pady=4,
            parent_bg=T.BRAND_SOFT_BG,
        )
        self.btn_update_now.pack(side="left", padx=(8, 6))
        self.btn_update_dismiss = self._make_button(
            self.update_bar_frame,
            "Để sau",
            lambda: self.update_bar_frame.pack_forget(),
            variant="secondary",
            padx=8,
            pady=4,
            parent_bg=T.BRAND_SOFT_BG,
        )
        self.btn_update_dismiss.pack(side="left")

        # Compact Alert Banner (hidden by default; packs directly above content stack)
        self.banner_frame = tk.Frame(
            workspace,
            bg=T.SEMANTIC_ERROR_BG,
            padx=14,
            pady=7,
            highlightbackground=T.SEMANTIC_ERROR_BORDER,
            highlightthickness=1,
        )
        self.banner_label = tk.Label(
            self.banner_frame,
            text="",
            anchor="w",
            justify="left",
            wraplength=700,
            font=(self._font_family, 9, "bold"),
        )
        self.banner_label.pack(side="left", fill="x", expand=True)
        self.banner_action_btn = self._make_button(
            self.banner_frame,
            strings_vi.BTN_RETRY_NOW,
            self._on_banner_action,
            variant="pink",
            padx=10,
            pady=3,
        )
        self._banner_action_mode = "retry"

        # Scrollable content area holding Main and Settings views
        self.content_stack = tk.Frame(workspace, bg=T.BG_CANVAS)
        self.content_stack.pack(fill="both", expand=True)

        self._main_outer, self.tab_main = self._make_scrollable_page(self.content_stack)
        self._settings_outer, self.tab_settings = self._make_scrollable_page(self.content_stack)

        self._build_main_tab()
        self._build_settings_tab()
        self._select_tab("main")
        self._refresh_button_states()

        def _on_root_resize(event: Any) -> None:
            if event.widget is not self.root:
                return
            avail = max(360, event.width - 270)
            self.banner_label.config(wraplength=max(320, avail - 110))
            self.lbl_recent_detail.config(wraplength=avail)
            self.lbl_blocks.config(wraplength=avail)
            note_wrap = max(180, avail - 510)
            for nlbl in getattr(self, "_adv_note_labels", ()):
                nlbl.config(wraplength=note_wrap)

        self.root.bind("<Configure>", _on_root_resize)

    def _select_tab(self, tab_key: str) -> None:
        self._active_tab = tab_key
        if tab_key == "main":
            self._settings_outer.pack_forget()
            self._main_outer.pack(fill="both", expand=True)
            self.nav_btn_main.set_active(True)
            self.nav_btn_settings.set_active(False)
            self.lbl_header_title.config(text="Điều khiển & Theo dõi thêm thành viên")
        else:
            self._main_outer.pack_forget()
            self._settings_outer.pack(fill="both", expand=True)
            self.nav_btn_settings.set_active(True)
            self.nav_btn_main.set_active(False)
            self.lbl_header_title.config(text="Cài đặt tốc độ & Giới hạn bảo vệ")

    def _build_main_tab(self) -> None:
        # Recent working session reminder & 1-click resume card (hidden automatically if no history)
        self.recent_card, recent_body = self._make_card(
            self.tab_main,
            "Phiên làm việc gần nhất",
            subtitle="Nhắc tiến độ cũ & nạp nhanh để chạy nối tiếp",
            pady_bottom=8,
        )
        rec_top = tk.Frame(recent_body, bg=T.BG_CARD)
        rec_top.pack(fill="x", pady=(0, 6))
        ttk.Label(rec_top, text="Chọn phiên:", style="Tammi.TLabel").pack(side="left", padx=(0, 8))
        self.var_recent_choice = tk.StringVar()
        self.cmb_recent_session = ttk.Combobox(
            rec_top,
            textvariable=self.var_recent_choice,
            state="readonly",
            width=58,
            style="Tammi.TCombobox",
        )
        self.cmb_recent_session.pack(side="left", fill="x", expand=True)
        self.cmb_recent_session.bind("<<ComboboxSelected>>", lambda _e: self._on_select_recent_session())

        self.lbl_recent_detail = tk.Label(
            recent_body,
            text="",
            bg=T.SEMANTIC_INFO_BG,
            fg=T.TEXT_PRIMARY,
            font=(self._font_family, 9),
            padx=10,
            pady=6,
            anchor="w",
            justify="left",
            wraplength=760,
            highlightbackground=T.SEMANTIC_INFO_BORDER,
            highlightthickness=1,
        )
        self.lbl_recent_detail.pack(fill="x", pady=(0, 6))

        rec_btns = tk.Frame(recent_body, bg=T.BG_CARD)
        rec_btns.pack(fill="x")
        self.btn_resume_recent = self._make_button(
            rec_btns,
            "Nạp lại file & thông số",
            self._on_apply_recent_session,
            variant="pink",
            padx=12,
            pady=4,
        )
        self.btn_resume_recent.pack(side="left", padx=(0, 8))
        self.btn_open_recent_results = self._make_button(
            rec_btns,
            "Mở file kết quả cũ",
            self._on_open_recent_results,
            variant="secondary",
            padx=10,
            pady=4,
        )
        self.btn_open_recent_results.pack(side="left", padx=(0, 8))
        self.btn_hide_recent = self._make_button(
            rec_btns,
            "Ẩn",
            self._on_hide_recent_card,
            variant="secondary",
            padx=10,
            pady=4,
        )
        self.btn_hide_recent.pack(side="right")
        self.lbl_recent_hint = tk.Label(
            rec_btns,
            text="",
            bg=T.BG_CARD,
            fg=T.SEMANTIC_WARNING_FG,
            font=(self._font_family, 8, "bold"),
            anchor="w",
        )
        self.lbl_recent_hint.pack(side="left", padx=(6, 8), fill="x", expand=True)

        # Step 1 & Step 3 sit cleanly side-by-side or compact stacked; keeping crisp cards
        self._step1_card, step1 = self._make_card(
            self.tab_main,
            strings_vi.STEP1_TITLE,
            subtitle="Mở Tammi Web và đăng nhập tài khoản",
            pady_bottom=8,
        )
        self._sync_recent_sessions_ui()
        row1 = tk.Frame(step1, bg=T.BG_CARD)
        row1.pack(fill="x")
        self._make_button(
            row1, strings_vi.STEP1_BTN_OPEN, self._on_open_browser, variant="secondary"
        ).pack(side="left", padx=(0, 8))
        self._make_button(
            row1, "Kiểm tra đăng nhập", self._on_check_login, variant="secondary"
        ).pack(side="left", padx=(0, 12))
        self.lbl_login_status = RoundedPill(
            row1,
            text=strings_vi.LOGIN_NOT_LOGGED_IN,
            bg=T.SEMANTIC_WARNING_BG,
            fg=T.SEMANTIC_WARNING_FG,
            border=T.SEMANTIC_WARNING_BORDER,
            parent_bg=T.BG_CARD,
            font=(self._font_family, 9, "bold"),
            padx=11,
            pady=4,
        )
        self.lbl_login_status.pack(side="left")

        # Step 2: Excel selection
        _, step2 = self._make_card(
            self.tab_main,
            strings_vi.STEP2_TITLE,
            subtitle="Chọn danh sách SĐT và dòng bắt đầu",
            pady_bottom=8,
        )
        row2a = tk.Frame(step2, bg=T.BG_CARD)
        row2a.pack(fill="x", pady=(0, 6))
        self._make_button(
            row2a, strings_vi.STEP2_BTN_BROWSE, self._on_browse_excel, variant="secondary"
        ).pack(side="left", padx=(0, 10))
        self.lbl_excel_path = tk.Label(
            row2a,
            text="Chưa chọn file Excel",
            bg=T.BG_CARD,
            fg=T.TEXT_TERTIARY,
            font=(self._font_family, 9),
            anchor="w",
        )
        self.lbl_excel_path.pack(side="left", fill="x", expand=True)

        row2b = tk.Frame(step2, bg=T.BG_CARD)
        row2b.pack(fill="x", pady=(0, 6))
        ttk.Label(row2b, text=strings_vi.STEP2_SHEET_LABEL, style="Tammi.TLabel").pack(side="left")
        self.var_sheet = tk.StringVar()
        self.cmb_sheet = ttk.Combobox(
            row2b, textvariable=self.var_sheet, state="readonly", width=20, style="Tammi.TCombobox"
        )
        self.cmb_sheet.pack(side="left", padx=(4, 10))
        self.cmb_sheet.bind("<<ComboboxSelected>>", lambda _e: self._inspect_selected_sheet())

        ttk.Label(row2b, text=strings_vi.STEP2_PHONE_COL_LABEL, style="Tammi.TLabel").pack(side="left")
        self.var_phone_col = tk.StringVar()
        self.cmb_phone_col = ttk.Combobox(
            row2b, textvariable=self.var_phone_col, state="readonly", width=18, style="Tammi.TCombobox"
        )
        self.cmb_phone_col.pack(side="left", padx=(4, 10))
        self.cmb_phone_col.bind("<<ComboboxSelected>>", lambda _e: self._prepare_job_from_sheet())

        ttk.Label(row2b, text=strings_vi.STEP2_START_ROW_LABEL, style="Tammi.TLabel").pack(side="left")
        self.var_start_row = tk.IntVar(value=2)
        self.spn_start_row = ttk.Spinbox(
            row2b, from_=1, to=999999, textvariable=self.var_start_row, width=7, style="Tammi.TSpinbox"
        )
        self.spn_start_row.pack(side="left", padx=(4, 8))
        self._make_button(
            row2b, "Áp dụng dòng", self._prepare_job_from_sheet, variant="secondary", padx=10, pady=3
        ).pack(side="left")

        self.lbl_excel_summary = tk.Label(
            step2,
            text="",
            bg=T.BG_CARD,
            fg=T.TEXT_SECONDARY,
            font=(self._font_family, 9),
            anchor="w",
        )
        self.lbl_excel_summary.pack(fill="x")

        # Step 3: Confirm group
        _, step3 = self._make_card(
            self.tab_main,
            strings_vi.STEP3_TITLE,
            subtitle="Mở đúng nhóm trên trình duyệt Tammi rồi bấm Xác nhận",
            pady_bottom=8,
        )
        row3 = tk.Frame(step3, bg=T.BG_CARD)
        row3.pack(fill="x")
        self._make_button(
            row3, strings_vi.STEP3_BTN_CONFIRM, self._on_confirm_group, variant="secondary"
        ).pack(side="left", padx=(0, 12))
        self.lbl_group_info = RoundedPill(
            row3,
            text=strings_vi.STEP3_GROUP_NONE,
            bg=T.BG_SUBTLE,
            fg=T.TEXT_TERTIARY,
            border=T.BORDER_CARD,
            parent_bg=T.BG_CARD,
            font=(self._font_family, 9, "bold"),
            padx=11,
            pady=4,
        )
        self.lbl_group_info.pack(side="left")
        self.lbl_group_delta = tk.Label(
            step3,
            text="",
            bg=T.BG_CARD,
            fg=T.TEXT_SECONDARY,
            font=(self._font_family, 9),
            anchor="w",
            justify="left",
        )
        self.lbl_group_delta.pack(fill="x", pady=(6, 0))

        # Execution Control Bar Card (rounded white floating card)
        ctrl_card = RoundedCard(
            self.tab_main,
            bg=T.BG_CARD,
            border=T.BORDER_CARD,
            parent_bg=T.BG_CANVAS,
            radius=14,
            padx=16,
            pady=10,
        )
        ctrl_card.pack(fill="x", pady=(0, 8))

        self.btn_start = self._make_button(
            ctrl_card.inner,
            strings_vi.BTN_START,
            self._on_start,
            variant="primary",
            padx=16,
            pady=7,
            radius=10,
            icon_name="play",
        )
        self.btn_start.pack(side="left", padx=(0, 8))
        self.btn_pause = self._make_button(
            ctrl_card.inner, strings_vi.BTN_PAUSE, self._on_pause, variant="secondary", padx=14, pady=7, radius=10
        )
        self.btn_pause.pack(side="left", padx=(0, 8))
        self.btn_resume = self._make_button(
            ctrl_card.inner, strings_vi.BTN_RESUME, self._on_resume, variant="pink", padx=14, pady=7, radius=10
        )
        self.btn_resume.pack(side="left", padx=(0, 8))
        self.btn_stop = self._make_button(
            ctrl_card.inner, strings_vi.BTN_STOP, self._on_stop, variant="danger", padx=14, pady=7, radius=10
        )
        self.btn_stop.pack(side="left", padx=(0, 12))

        self.lbl_ctrl_hint = tk.Label(
            ctrl_card.inner,
            text="Số chưa có thông tin do nghi giới hạn sẽ tự dời xuống cuối đợt để quét lại.",
            bg=T.BG_CARD,
            fg=T.TEXT_QUATERNARY,
            font=(self._font_family, 8),
            anchor="w",
        )
        self.lbl_ctrl_hint.pack(side="right")

        # Dashboard metrics Card
        _, dash = self._make_card(self.tab_main, "Tiến độ & Thống kê", pady_bottom=8)

        self.lbl_row_progress = tk.Label(
            dash,
            text="Vị trí dữ liệu Excel: —",
            bg=T.BG_CARD,
            fg=T.TEXT_PRIMARY,
            font=(self._font_family, 9, "bold"),
            anchor="w",
        )
        self.lbl_row_progress.pack(fill="x", pady=(0, 4))

        self.lbl_stats_main = tk.Label(
            dash,
            text="Đã xử lý: 0/0 | Đã thêm: 0 | Đã trong nhóm: 0 | Không có TK: 0 | Không xác định: 0 | Chờ quét lại: 0 | Lỗi: 0",
            bg=T.BG_SUBTLE,
            fg=T.TEXT_PRIMARY,
            font=(self._font_family, 9),
            padx=10,
            pady=7,
            anchor="w",
            highlightbackground=T.BORDER_CARD,
            highlightthickness=1,
        )
        self.lbl_stats_main.pack(fill="x", pady=(0, 4))

        self.lbl_stats_rate = tk.Label(
            dash,
            text="Tỉ lệ tìm thấy gần nhất: — | Lượt từ lần giới hạn trước: 0",
            bg=T.BG_CARD,
            fg=T.TEXT_SECONDARY,
            font=(self._font_family, 9),
            anchor="w",
        )
        self.lbl_stats_rate.pack(fill="x", pady=(0, 4))

        self.lbl_blocks = tk.Label(
            dash,
            text="Theo lô 50 số: —",
            bg=T.BG_CARD,
            fg=T.TEXT_TERTIARY,
            font=(self._font_family, 8),
            wraplength=760,
            justify="left",
            anchor="w",
        )
        self.lbl_blocks.pack(fill="x")

        # Logs & output buttons Card
        _, log_frame = self._make_card(
            self.tab_main,
            "Nhật ký hoạt động (100 dòng gần nhất)",
            subtitle="Tiếng Việt theo thời gian thực",
            expand=True,
            pady_bottom=0,
        )

        self.txt_logs = scrolledtext.ScrolledText(
            log_frame,
            height=8,
            state="disabled",
            bg=T.BG_SUBTLE,
            fg=T.TEXT_PRIMARY,
            font=(self._mono_family, 9),
            relief="flat",
            bd=0,
            highlightbackground=T.BORDER_CARD,
            highlightthickness=1,
            padx=8,
            pady=6,
        )
        self.txt_logs.pack(fill="both", expand=True, pady=(0, 8))

        footer_btns = tk.Frame(log_frame, bg=T.BG_CARD)
        footer_btns.pack(fill="x")
        self.btn_open_results = self._make_button(
            footer_btns, strings_vi.BTN_OPEN_RESULTS, self._on_open_results, variant="secondary"
        )
        self.btn_open_results.pack(side="left", padx=(0, 8))
        self._make_button(
            footer_btns, strings_vi.BTN_OPEN_LOGS, self._on_open_logs, variant="secondary"
        ).pack(side="left")

    def _build_settings_tab(self) -> None:
        _, top_box = self._make_card(
            self.tab_settings,
            "Chế độ tốc độ",
            subtitle="Chọn nhịp quét phù hợp với tài khoản của bạn",
            pady_bottom=10,
        )
        preset_row = tk.Frame(top_box, bg=T.BG_CARD)
        preset_row.pack(fill="x")
        ttk.Label(preset_row, text="Cấu hình nhanh:", style="TammiBold.TLabel").pack(
            side="left", padx=(0, 12)
        )
        self.var_preset = tk.StringVar(value=self.config.preset)
        for key, label in strings_vi.PRESET_LABELS.items():
            ttk.Radiobutton(
                preset_row,
                text=label,
                value=key,
                variable=self.var_preset,
                style="Tammi.TRadiobutton",
                command=lambda k=key: self._on_select_preset(k),
            ).pack(side="left", padx=(0, 16))

        # Collapsible Advanced section
        adv_toggle_row = tk.Frame(self.tab_settings, bg=T.BG_CANVAS)
        adv_toggle_row.pack(fill="x", pady=(0, 8))
        self._adv_visible = False
        self.btn_toggle_adv = self._make_button(
            adv_toggle_row,
            "Mở cài đặt nâng cao",
            self._toggle_advanced,
            variant="secondary",
            parent_bg=T.BG_CANVAS,
        )
        self.btn_toggle_adv.pack(side="left")

        self.adv_frame = RoundedCard(
            self.tab_settings,
            bg=T.BG_CARD,
            border=T.BORDER_CARD,
            parent_bg=T.BG_CANVAS,
            radius=14,
            padx=16,
            pady=12,
        )
        adv_body = self.adv_frame.inner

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
        self._last_nonzero_cap = (
            self.config.daily_cap_lookups if self.config.daily_cap_lookups > 0 else 350
        )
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
                "Thời gian chờ tối đa mỗi lượt tìm (giây):",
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
                "Chỉ ghi nhận cảnh báo khi xuống dưới mức này (không tự dừng làm gián đoạn).",
            ),
            (
                "Số lượt không thấy liên tiếp tạm nghỉ:",
                self.var_miss_streak,
                None,
                "Trượt liên tiếp từng này số sẽ tạm nghỉ và dời số chưa có thông tin xuống cuối đợt quét lại.",
            ),
            (
                "Thời gian nghỉ lần đầu (phút):",
                self.var_cooldown_min,
                None,
                "Thời gian nghỉ khi nghi giới hạn (tự giãn 1x → 2x → 4x tối đa 60 phút nếu vừa mở lại vẫn trượt).",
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

        self._adv_note_labels: list[tk.Label] = []
        adv_body.columnconfigure(3, weight=1)
        self.entry_daily_cap: ttk.Entry | None = None
        for r_idx, (label, v1, v2, note) in enumerate(fields):
            ttk.Label(adv_body, text=label, style="Tammi.TLabel").grid(
                row=r_idx, column=0, sticky="w", pady=3
            )
            entry = ttk.Entry(adv_body, textvariable=v1, width=9, style="Tammi.TEntry")
            entry.grid(row=r_idx, column=1, sticky="w", padx=6, pady=3)
            if v1 is self.var_daily_cap:
                self.entry_daily_cap = entry
                ttk.Checkbutton(
                    adv_body,
                    text="Không giới hạn",
                    variable=self.var_unlimited_cap,
                    style="Tammi.TCheckbutton",
                    command=self._on_toggle_unlimited_cap,
                ).grid(row=r_idx, column=2, sticky="w", padx=6, pady=3)
            if v2 is not None:
                ttk.Entry(adv_body, textvariable=v2, width=9, style="Tammi.TEntry").grid(
                    row=r_idx, column=2, sticky="w", padx=6, pady=3
                )
            note_lbl = tk.Label(
                adv_body,
                text=note,
                bg=T.BG_CARD,
                fg=T.TEXT_QUATERNARY,
                font=(self._font_family, 8),
                wraplength=260,
                justify="left",
                anchor="w",
            )
            note_lbl.grid(row=r_idx, column=3, sticky="we", padx=(10, 4), pady=3)
            self._adv_note_labels.append(note_lbl)

        self._sync_daily_cap_ui()

        next_r = len(fields)
        ttk.Checkbutton(
            adv_body,
            text="Tự động chạy tiếp sau khi hết thời gian nghỉ",
            variable=self.var_auto_resume,
            style="Tammi.TCheckbutton",
        ).grid(row=next_r, column=0, columnspan=4, sticky="w", pady=4)
        ttk.Checkbutton(
            adv_body,
            text="Bật hạn mức chủ động (tạm nghỉ trước khi chạm giới hạn)",
            variable=self.var_pq_enabled,
            style="Tammi.TCheckbutton",
        ).grid(row=next_r + 1, column=0, columnspan=4, sticky="w", pady=4)

        ttk.Label(adv_body, text="URL kiểm tra cập nhật:", style="Tammi.TLabel").grid(
            row=next_r + 2, column=0, sticky="w", pady=4
        )
        ttk.Entry(
            adv_body, textvariable=self.var_update_url, width=32, style="Tammi.TEntry"
        ).grid(row=next_r + 2, column=1, columnspan=2, sticky="w", padx=6, pady=4)
        upd_note = tk.Label(
            adv_body,
            text="Link tải bản mới (mở trình duyệt khi bấm Kiểm tra cập nhật).",
            bg=T.BG_CARD,
            fg=T.TEXT_QUATERNARY,
            font=(self._font_family, 8),
            wraplength=260,
            justify="left",
            anchor="w",
        )
        upd_note.grid(row=next_r + 2, column=3, sticky="we", padx=(10, 4), pady=4)
        self._adv_note_labels.append(upd_note)

        self.btn_reset_defaults = self._make_button(
            adv_body,
            strings_vi.BTN_RESET_DEFAULTS,
            self._on_reset_defaults,
            variant="danger",
        )
        self.btn_reset_defaults.grid(row=next_r + 3, column=0, sticky="w", pady=(10, 2))
        tk.Label(
            adv_body,
            text="Đưa toàn bộ thông số nâng cao về mặc định ban đầu.",
            bg=T.BG_CARD,
            fg=T.TEXT_QUATERNARY,
            font=(self._font_family, 8),
            anchor="w",
        ).grid(row=next_r + 3, column=1, columnspan=3, sticky="w", padx=(8, 0), pady=(10, 2))

        # Save + Check update buttons
        self.settings_actions = tk.Frame(self.tab_settings, bg=T.BG_CANVAS)
        self.settings_actions.pack(fill="x", pady=10)
        self._make_button(
            self.settings_actions,
            strings_vi.BTN_SAVE_SETTINGS,
            self._on_save_settings,
            variant="primary",
            padx=18,
            pady=7,
            radius=10,
            parent_bg=T.BG_CANVAS,
        ).pack(side="left", padx=(0, 10))
        self._make_button(
            self.settings_actions,
            strings_vi.BTN_CHECK_UPDATE,
            self._on_check_update,
            variant="secondary",
            padx=14,
            pady=7,
            radius=10,
            parent_bg=T.BG_CANVAS,
        ).pack(side="left")

    # --- Actions ---

    def _on_open_browser(self) -> None:
        self.cmd_queue.put(CmdLaunchBrowser())

    def _on_check_login(self) -> None:
        self.cmd_queue.put(CmdCheckLogin())

    def _sync_recent_sessions_ui(self) -> None:
        self._recent_sessions = load_recent_sessions(path=self._recent_sessions_path)
        if not self._recent_sessions or self._recent_dismissed:
            self.recent_card.pack_forget()
            return
        options = [format_session_option(s) for s in self._recent_sessions]
        self.cmb_recent_session["values"] = options
        if self.var_recent_choice.get() not in options:
            self.var_recent_choice.set(options[0])
        self.recent_card.pack(fill="x", pady=(0, 8), before=self._step1_card)
        self._on_select_recent_session()

    def _selected_recent_session(self) -> RecentSession | None:
        if not self._recent_sessions:
            return None
        idx = self.cmb_recent_session.current()
        if 0 <= idx < len(self._recent_sessions):
            return self._recent_sessions[idx]
        return self._recent_sessions[0]

    def _on_select_recent_session(self) -> None:
        sess = self._selected_recent_session()
        if sess is None:
            return
        state_vi = strings_vi.STATE_LABELS.get(sess.state, sess.state)
        row_info = (
            f"Dòng {sess.last_row}"
            + (f" (STT: {sess.last_stt})" if sess.last_stt else "")
            + (f" / {sess.max_row}" if sess.max_row is not None else "")
            if sess.last_row is not None
            else (f"Chưa quét (dòng cuối {sess.max_row})" if sess.max_row is not None else "Chưa rõ dòng")
        )
        updated_str = sess.updated_at or "—"
        self.lbl_recent_detail.config(
            text=(
                f"Nhóm: {sess.group_name}  |  Trạng thái cũ: {state_vi}  |  Cập nhật: {updated_str}\n"
                f"Vị trí gần nhất: {row_info}  |  Đã xử lý: {sess.processed}/{sess.total_lookup} "
                f"(Đã thêm: {sess.added}, Chờ quét lại: {sess.recheck}, Chưa quét: {sess.pending})"
            )
        )
        self.lbl_recent_hint.config(text="")
        has_res = bool(sess.results_path) and Path(sess.results_path).exists()
        self._set_button_enabled(self.btn_open_recent_results, has_res)

    def _on_apply_recent_session(self) -> None:
        sess = self._selected_recent_session()
        if sess is None:
            return
        excel_file = Path(sess.input_path)
        if not excel_file.exists():
            messagebox.showerror(
                "Không tìm thấy file cũ",
                f"File Excel của phiên gần nhất không còn ở đường dẫn:\n{excel_file}",
            )
            return
        ok = self._load_excel_file(
            excel_file,
            preferred_sheet=sess.sheet,
            preferred_col_idx=sess.phone_col_idx,
            preferred_start_row=sess.start_row,
        )
        if not ok:
            return
        self._expected_resume_group = sess.group_name
        if self.confirmed_group_name == sess.group_name:
            self.lbl_recent_hint.config(
                text=f"Đã khớp đúng nhóm '{sess.group_name}' — tiến độ cũ đã sẵn sàng chạy tiếp!",
                fg=T.SEMANTIC_SUCCESS_FG,
            )
        else:
            self.lbl_recent_hint.config(
                text=f"Hãy mở Chrome vào nhóm '{sess.group_name}' rồi bấm Xác nhận nhóm để chạy tiếp.",
                fg=T.SEMANTIC_WARNING_FG,
            )

    def _on_open_recent_results(self) -> None:
        sess = self._selected_recent_session()
        if sess is None or not sess.results_path or not Path(sess.results_path).exists():
            messagebox.showinfo("Chưa có file", "File kết quả của phiên này chưa được tạo hoặc đã bị di chuyển.")
            return
        os.startfile(sess.results_path)  # type: ignore[attr-defined]

    def _on_hide_recent_card(self) -> None:
        self._recent_dismissed = True
        self.recent_card.pack_forget()

    def _load_excel_file(
        self,
        path: Path,
        *,
        preferred_sheet: str | None = None,
        preferred_col_idx: int | None = None,
        preferred_start_row: int | None = None,
    ) -> bool:
        self.excel_path = path
        self.lbl_excel_path.config(text=str(self.excel_path), fg=T.TEXT_PRIMARY)
        try:
            sheets = list_sheets(self.excel_path)
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror("Lỗi đọc file Excel", f"Không thể mở file:\n{exc}")
            return False
        self.cmb_sheet["values"] = sheets
        if sheets:
            target_sheet = preferred_sheet if preferred_sheet in sheets else sheets[0]
            self.var_sheet.set(target_sheet)
            self._inspect_selected_sheet(
                preferred_col_idx=preferred_col_idx,
                preferred_start_row=preferred_start_row,
            )
        return True

    def _on_browse_excel(self) -> None:
        chosen = filedialog.askopenfilename(
            title="Chọn file Excel danh sách SĐT",
            filetypes=[("Tệp Excel", "*.xlsx"), ("Tất cả tệp", "*.*")],
        )
        if not chosen:
            return
        self._expected_resume_group = ""
        self._load_excel_file(Path(chosen))

    def _inspect_selected_sheet(
        self,
        *,
        preferred_col_idx: int | None = None,
        preferred_start_row: int | None = None,
    ) -> None:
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
        chosen_col = preferred_col_idx if preferred_col_idx is not None else ins.phone_col_idx
        if chosen_col is not None and 0 <= chosen_col < len(col_options):
            self.var_phone_col.set(col_options[chosen_col])
        elif col_options:
            self.var_phone_col.set(col_options[0])

        if preferred_start_row is not None and preferred_start_row >= ins.first_data_row:
            self.var_start_row.set(preferred_start_row)
        else:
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
                phone_col_idx=col_idx,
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
            self.btn_toggle_adv.config(text="Thu gọn cài đặt nâng cao")
            self.adv_frame.pack(fill="x", pady=(0, 8), before=self.settings_actions)
        else:
            self.btn_toggle_adv.config(text="Mở cài đặt nâng cao")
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

    def _schedule_startup_update_check(self) -> None:
        if not self.root.winfo_exists():
            return
        url = self.config.update_url

        def _bg() -> None:
            try:
                info = check_for_update(url, current_version=APP_VERSION, timeout=8.0)
            except Exception:  # noqa: BLE001
                return
            if info.has_update:
                try:
                    self.root.after(0, lambda i=info: self._show_update_bar(i))
                except tk.TclError:
                    pass

        threading.Thread(target=_bg, name="TammiTkUpdateCheck", daemon=True).start()

    def _show_update_bar(self, info: UpdateInfo) -> None:
        self._latest_update = info
        self.update_bar_label.config(
            text=f"Đã có phiên bản mới v{info.latest_version} (hiện tại v{info.current_version})."
        )
        self.btn_update_now.config(
            text="Cập nhật ngay" if info.can_auto_install else "Mở trang tải"
        )
        if not self.update_bar_frame.winfo_manager():
            self.update_bar_frame.pack(fill="x", before=self.content_stack)

    def _on_check_update(self) -> None:
        url = self.var_update_url.get().strip() or self.config.update_url

        def _bg() -> None:
            try:
                info = check_for_update(url, current_version=APP_VERSION, timeout=10.0)
            except Exception as exc:  # noqa: BLE001
                try:
                    self.root.after(
                        0,
                        lambda m=str(exc): messagebox.showwarning("Kiểm tra cập nhật", m),
                    )
                except tk.TclError:
                    pass
                return

            def _ui_done() -> None:
                self._latest_update = info
                if not info.has_update:
                    messagebox.showinfo("Cập nhật", info.message)
                    return
                self._show_update_bar(info)
                notes_block = f"\n\nNội dung thay đổi:\n{info.notes}" if info.notes else ""
                if info.can_auto_install:
                    if messagebox.askyesno(
                        f"Có phiên bản mới v{info.latest_version}",
                        f"{info.message}{notes_block}\n\nBạn có muốn tự động tải và cập nhật ngay bây giờ không?",
                    ):
                        self._on_install_update()
                else:
                    if messagebox.askyesno(
                        f"Có phiên bản mới v{info.latest_version}",
                        f"{info.message}{notes_block}\n\nMở trang tải bản mới trên trình duyệt?",
                    ):
                        target = info.html_url or info.download_url
                        if target:
                            webbrowser.open(target)

            try:
                self.root.after(0, _ui_done)
            except tk.TclError:
                pass

        threading.Thread(target=_bg, name="TammiTkUpdateManual", daemon=True).start()

    def _on_install_update(self) -> None:
        if self.worker_state == "RUNNING":
            messagebox.showwarning(
                "Đang chạy",
                "Vui lòng bấm Dừng quá trình quét trước khi cập nhật phần mềm.",
            )
            return
        if self._update_in_progress:
            return
        info = self._latest_update
        if info is None or not info.has_update:
            self._on_check_update()
            return
        if not info.can_auto_install:
            target = info.html_url or info.download_url
            if target:
                webbrowser.open(target)
            return

        install_dir = get_install_dir()
        writable, err_msg = check_install_dir_writable(install_dir)
        if not writable:
            messagebox.showerror("Không thể tự cập nhật", err_msg)
            return

        self._update_in_progress = True
        self._set_button_enabled(self.btn_update_now, False)
        self.update_bar_label.config(text=f"Đang tải phiên bản v{info.latest_version}...")

        def _bg_dl() -> None:
            last_pct = -1

            def _prog(done: int, total: int, phase: str) -> None:
                nonlocal last_pct
                if phase == "extracting":
                    txt = "Đang kiểm tra và giải nén gói cập nhật..."
                else:
                    pct = int(min(99, (done * 100) / total)) if total > 0 else 0
                    if pct == last_pct:
                        return
                    last_pct = pct
                    txt = f"Đang tải phiên bản v{info.latest_version}: {pct}%..."
                try:
                    self.root.after(0, lambda t=txt: self.update_bar_label.config(text=t))
                except tk.TclError:
                    pass

            try:
                staging_root, zip_path = download_and_stage_update(info, progress_cb=_prog)
                launch_windows_updater(staging_root, install_dir, zip_path=zip_path)

                def _exit_now() -> None:
                    self.cmd_queue.put(CmdShutdown())
                    self.root.destroy()

                self.root.after(200, _exit_now)
            except Exception as exc:  # noqa: BLE001
                def _fail(msg: str = str(exc)) -> None:
                    self._update_in_progress = False
                    self._set_button_enabled(self.btn_update_now, True)
                    self.update_bar_label.config(text=f"Lỗi cập nhật: {msg}")
                    messagebox.showerror("Cập nhật thất bại", msg)

                try:
                    self.root.after(0, _fail)
                except tk.TclError:
                    pass

        threading.Thread(target=_bg_dl, name="TammiTkUpdater", daemon=True).start()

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

    def _style_state_pill(self, state: str) -> None:
        palette_map = {
            "IDLE": (T.BG_CARD, T.BORDER_MUTED, T.TEXT_SECONDARY),
            "LOGGED_IN": (T.SEMANTIC_INFO_BG, T.SEMANTIC_INFO_BORDER, T.SEMANTIC_INFO_FG),
            "READY": (T.SEMANTIC_INFO_BG, T.SEMANTIC_INFO_BORDER, T.SEMANTIC_INFO_FG),
            "RUNNING": (T.SEMANTIC_SUCCESS_BG, T.SEMANTIC_SUCCESS_BORDER, T.SEMANTIC_SUCCESS_FG),
            "DONE": (T.SEMANTIC_SUCCESS_BG, T.SEMANTIC_SUCCESS_BORDER, T.SEMANTIC_SUCCESS_FG),
            "PAUSED_USER": (T.SEMANTIC_WARNING_BG, T.SEMANTIC_WARNING_BORDER, T.SEMANTIC_WARNING_FG),
            "PAUSED_THROTTLED": (T.SEMANTIC_WARNING_BG, T.SEMANTIC_WARNING_BORDER, T.SEMANTIC_WARNING_FG),
            "PAUSED_ERROR": (T.SEMANTIC_ERROR_BG, T.SEMANTIC_ERROR_BORDER, T.SEMANTIC_ERROR_FG),
        }
        bg, border, fg = palette_map.get(state, (T.BG_CARD, T.BORDER_MUTED, T.TEXT_SECONDARY))
        self.lbl_state.config(bg=bg, fg=fg, highlightbackground=border, highlightcolor=border)

    def _handle_event(self, evt: Any) -> None:
        if isinstance(evt, EvtStateChanged):
            self.worker_state = evt.state
            label = strings_vi.STATE_LABELS.get(evt.state, evt.state)
            self.lbl_state.config(text=f"Trạng thái: {label}")
            self._style_state_pill(evt.state)
            if evt.state != "RUNNING":
                self.lbl_batch_countdown.config(text="")
                self.lbl_batch_countdown.pack_forget()
                self._sync_recent_sessions_ui()
            else:
                self.recent_card.pack_forget()
            self._refresh_button_states()

        elif isinstance(evt, EvtLoginStatus):
            self.logged_in = evt.logged_in
            self.lbl_login_status.config(
                text=evt.message,
                bg=T.SEMANTIC_SUCCESS_BG if evt.logged_in else T.SEMANTIC_WARNING_BG,
                fg=T.SEMANTIC_SUCCESS_FG if evt.logged_in else T.SEMANTIC_WARNING_FG,
                border=T.SEMANTIC_SUCCESS_BORDER if evt.logged_in else T.SEMANTIC_WARNING_BORDER,
            )
            self._refresh_button_states()

        elif isinstance(evt, EvtGroupConfirmed):
            if evt.ok:
                prev_group = self.confirmed_group_name
                self.confirmed_group_name = evt.group_name
                self.confirmed_member_count = evt.member_count
                self.lbl_group_info.config(
                    text=f"{evt.group_name} ({evt.member_count} thành viên)",
                    bg=T.SEMANTIC_SUCCESS_BG,
                    fg=T.SEMANTIC_SUCCESS_FG,
                    border=T.SEMANTIC_SUCCESS_BORDER,
                )
                if evt.prev_member_count is not None and evt.member_delta is not None:
                    at = f" lúc {evt.prev_updated_at}" if evt.prev_updated_at else ""
                    inv = (
                        f" (phiên trước đã gửi mời {evt.prev_invited_count} số)"
                        if evt.prev_invited_count > 0
                        else ""
                    )
                    if evt.member_delta > 0:
                        self.lbl_group_delta.config(
                            text=(
                                f"So với phiên trước ({evt.prev_member_count} thành viên{at}): "
                                f"+{evt.member_delta} thành viên mới đã chấp nhận vào nhóm{inv}."
                            ),
                            fg=T.SEMANTIC_SUCCESS_FG,
                            font=(self._font_family, 9, "bold"),
                        )
                    elif evt.member_delta == 0:
                        self.lbl_group_delta.config(
                            text=(
                                f"So với phiên trước ({evt.prev_member_count} thành viên{at}): "
                                f"chưa có thêm thành viên mới chấp nhận vào nhóm{inv}."
                            ),
                            fg=T.TEXT_SECONDARY,
                            font=(self._font_family, 9),
                        )
                    else:
                        self.lbl_group_delta.config(
                            text=(
                                f"So với phiên trước ({evt.prev_member_count} thành viên{at}): "
                                f"thay đổi {evt.member_delta} thành viên ({evt.prev_member_count} → {evt.member_count}){inv}."
                            ),
                            fg=T.SEMANTIC_WARNING_FG,
                            font=(self._font_family, 9),
                        )
                else:
                    self.lbl_group_delta.config(text="")
                if (
                    self._expected_resume_group
                    and self._expected_resume_group != evt.group_name
                ):
                    self.lbl_recent_hint.config(
                        text=(
                            f"Lưu ý: Bạn đang xác nhận nhóm '{evt.group_name}', khác với nhóm cũ "
                            f"'{self._expected_resume_group}' nên tool sẽ tính như lượt chạy mới cho nhóm này."
                        ),
                        fg=T.SEMANTIC_WARNING_FG,
                    )
                elif self._expected_resume_group == evt.group_name:
                    self.lbl_recent_hint.config(
                        text=f"Đã khớp đúng nhóm '{evt.group_name}' — đã khôi phục tiến độ cũ!",
                        fg=T.SEMANTIC_SUCCESS_FG,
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

            self._is_recheck_phase = bool(evt.is_recheck_phase)
            if self._is_recheck_phase:
                self.lbl_phase_badge.config(
                    text=f"Quét lại số chưa có thông tin (còn {recheck})",
                    bg=T.SEMANTIC_WARNING_BG,
                    fg=T.SEMANTIC_WARNING_FG,
                    border=T.SEMANTIC_WARNING_BORDER,
                )
            else:
                self.lbl_phase_badge.config(
                    text=f"Danh sách chính (còn {pending + selected})",
                    bg=T.SEMANTIC_INFO_BG,
                    fg=T.SEMANTIC_INFO_FG,
                    border=T.SEMANTIC_INFO_BORDER,
                )

            self.lbl_stats_main.config(
                text=(
                    f"Đã xử lý: {processed}/{total_lookup} | Đã thêm: {added} | "
                    f"Đã trong nhóm: {already} | Không có TK: {no_acc} | "
                    f"Không xác định: {unknown} | Chờ quét lại: {recheck} | Lỗi: {err}"
                )
            )
            phase_prefix = "[Đang quét lại số chưa có thông tin / chưa xác định] " if self._is_recheck_phase else ""
            if evt.current_row is not None and evt.max_row is not None:
                stt_part = f" (STT: {evt.current_stt})" if evt.current_stt else ""
                self.lbl_row_progress.config(
                    text=f"{phase_prefix}Vị trí dữ liệu Excel: Dòng {evt.current_row}{stt_part} / Dòng cuối {evt.max_row}"
                )
            elif evt.max_row is not None:
                self.lbl_row_progress.config(
                    text=f"{phase_prefix}Vị trí dữ liệu Excel: Chưa quét / Dòng cuối {evt.max_row}"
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
                    text=f"Nghỉ sau đợt thêm: còn {evt.remaining_sec}s"
                )
                if not self.lbl_batch_countdown.winfo_manager():
                    self.lbl_batch_countdown.pack(side="left", padx=(0, 8), before=self.lbl_state)
            else:
                self.lbl_batch_countdown.config(text="")
                self.lbl_batch_countdown.pack_forget()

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
        avail = max(360, (self.root.winfo_width() or 920) - 260)
        wrap = max(320, avail - 110)

        if level == "red":
            bg, border, fg = T.SEMANTIC_ERROR_BG, T.SEMANTIC_ERROR_BORDER, T.SEMANTIC_ERROR_FG
        else:
            bg, border, fg = T.SEMANTIC_WARNING_BG, T.SEMANTIC_WARNING_BORDER, T.SEMANTIC_WARNING_FG

        self.banner_frame.config(bg=bg, highlightbackground=border, highlightcolor=border)
        self.banner_label.config(text=compact, bg=bg, fg=fg, wraplength=wrap)
        self.banner_frame.pack(fill="x", before=self.content_stack)
        if action_mode:
            self._banner_action_mode = action_mode
            self.banner_action_btn._parent_bg = bg
            self.banner_action_btn.config(text=action_text)
            self.banner_action_btn.pack(side="right", padx=(8, 0))
        else:
            self.banner_action_btn.pack_forget()

    def _append_log_line(self, line: str) -> None:
        self.txt_logs.config(state="normal")
        self.txt_logs.insert("end", line + "\n")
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

        self._set_button_enabled(self.btn_start, ready_to_start)
        self._set_button_enabled(self.btn_pause, running)
        self._set_button_enabled(self.btn_resume, paused)
        self._set_button_enabled(self.btn_stop, running or paused or throttled)
