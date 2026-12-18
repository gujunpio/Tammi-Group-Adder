"""Edge WebView2 runtime detection and optional one-click auto-installer (Windows)."""

from __future__ import annotations

import logging
import subprocess
import sys
import webbrowser
from pathlib import Path
from typing import Any

from tammi_adder import theme_tammi as T
from tammi_adder.paths import get_asset_path

logger = logging.getLogger(__name__)

WEBVIEW2_DOWNLOAD_URL = "https://go.microsoft.com/fwlink/p/?LinkId=2124703"
WEBVIEW2_MIN_VERSION = (86, 0, 622, 0)
DOTNET_MIN_RELEASE = 394802  # .NET Framework 4.6.2 (required by pywebview EdgeChromium)

WEBVIEW2_CLIENT_GUIDS = (
    "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}",  # Evergreen WebView2 Runtime
    "{2CD8A007-E189-409D-A2C8-9AF4EF3C72AA}",  # Edge Beta
    "{0D50BFEC-CD6A-4F9A-964C-C7416E3ACB10}",  # Edge Dev
    "{65C35B14-6C1D-4122-AC46-7148CC9D6497}",  # Edge Canary
)


def parse_version_tuple(raw: str) -> tuple[int, ...]:
    parts: list[int] = []
    for chunk in str(raw or "").strip().split("."):
        try:
            parts.append(int(chunk))
        except ValueError:
            parts.append(0)
    return tuple(parts)


def is_version_at_least(found: str, minimum: tuple[int, ...] = WEBVIEW2_MIN_VERSION) -> bool:
    if not found or found == "0":
        return False
    parsed = parse_version_tuple(found)
    if not parsed:
        return False
    padded = parsed + (0,) * max(0, len(minimum) - len(parsed))
    return padded[: len(minimum)] >= minimum


def _read_registry_value(root_name: str, subkey: str, value_name: str) -> Any:
    if sys.platform != "win32":
        return None
    import winreg

    root = getattr(winreg, root_name, None)
    if root is None:
        return None
    try:
        with winreg.OpenKey(root, subkey) as key:
            val, _ = winreg.QueryValueEx(key, value_name)
            return val
    except OSError:
        return None


def is_webview2_available() -> tuple[bool, str]:
    """Return ``(True, version)`` if Edge WebView2 + .NET >= 4.6.2 are ready for pywebview."""
    if sys.platform != "win32":
        return False, "Chỉ kiểm tra Edge WebView2 trên Windows."

    release = _read_registry_value(
        "HKEY_LOCAL_MACHINE", r"SOFTWARE\Microsoft\NET Framework Setup\NDP\v4\Full", "Release"
    )
    try:
        if int(release or 0) < DOTNET_MIN_RELEASE:
            return False, "Thiếu .NET Framework 4.6.2 trở lên."
    except (TypeError, ValueError):
        return False, "Không xác định được phiên bản .NET Framework."

    for guid in WEBVIEW2_CLIENT_GUIDS:
        for root_name, subkey in (
            ("HKEY_CURRENT_USER", rf"SOFTWARE\Microsoft\EdgeUpdate\Clients\{guid}"),
            ("HKEY_LOCAL_MACHINE", rf"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{guid}"),
            ("HKEY_LOCAL_MACHINE", rf"SOFTWARE\Microsoft\EdgeUpdate\Clients\{guid}"),
        ):
            pv = _read_registry_value(root_name, subkey, "pv")
            if pv and is_version_at_least(str(pv)):
                return True, str(pv)

    return False, "Máy chưa cài Microsoft Edge WebView2 Runtime."


def prompt_and_install_webview2(
    setup_exe: Path | None = None,
    parent_root: Any = None,
) -> tuple[bool, bool]:
    """Prompt the user in Vietnamese to auto-install WebView2 or use standard Tkinter UI.

    Returns ``(installed_and_ready, dont_ask_again)``.
    Passing ``parent_root`` avoids destroying and recreating a second ``tk.Tk()``
    interpreter on Windows Python 3.11 before falling back to the Tkinter UI.
    """
    import tkinter as tk
    from tkinter import ttk

    installer = setup_exe or get_asset_path("MicrosoftEdgeWebview2Setup.exe")
    result = {"installed": False, "dont_ask": False}
    proc_holder: dict[str, subprocess.Popen[bytes] | None] = {"proc": None}

    owns_root = parent_root is None
    root: tk.Misc = tk.Tk() if owns_root else tk.Toplevel(parent_root)
    root.title("Tammi Group Adder — Cài đặt thành phần giao diện")  # type: ignore[union-attr]
    root.configure(bg=T.BG_CARD)  # type: ignore[union-attr]
    root.resizable(False, False)  # type: ignore[union-attr]

    try:
        ico = get_asset_path("tammi_adder.ico")
        if ico.exists():
            root.iconbitmap(default=str(ico))
    except Exception:  # noqa: BLE001
        pass

    w, h = 470, 250
    sw = root.winfo_screenwidth()
    sh = root.winfo_screenheight()
    root.geometry(f"{w}x{h}+{max(40, (sw - w) // 2)}+{max(40, (sh - h) // 2)}")

    box = tk.Frame(root, bg=T.BG_CARD, padx=24, pady=20)
    box.pack(fill="both", expand=True)

    tk.Label(
        box,
        text="Máy chưa cài Microsoft Edge WebView2",
        bg=T.BG_CARD,
        fg=T.TEXT_PRIMARY,
        font=("Segoe UI", 12, "bold"),
        anchor="w",
    ).pack(fill="x", pady=(0, 8))

    msg_var = tk.StringVar(
        value=(
            "Giao diện Tammi Web mới cần thành phần chính hãng Edge WebView2 của Microsoft "
            "(chỉ cài 1 lần duy nhất, tự động khoảng 30–90 giây).\n\n"
            "Nếu đang vội hoặc không có mạng, bạn có thể dùng ngay giao diện tiêu chuẩn."
        )
    )
    tk.Label(
        box,
        textvariable=msg_var,
        bg=T.BG_CARD,
        fg=T.TEXT_SECONDARY,
        font=("Segoe UI", 9),
        wraplength=420,
        justify="left",
        anchor="w",
    ).pack(fill="x", pady=(0, 12))

    pbar = ttk.Progressbar(box, mode="indeterminate")

    var_dont_ask = tk.BooleanVar(value=False)
    chk = tk.Checkbutton(
        box,
        text="Không hỏi lại trên máy này (luôn dùng giao diện tiêu chuẩn)",
        variable=var_dont_ask,
        bg=T.BG_CARD,
        activebackground=T.BG_CARD,
        fg=T.TEXT_TERTIARY,
        font=("Segoe UI", 8),
        anchor="w",
    )
    chk.pack(fill="x", pady=(0, 14))

    btn_row = tk.Frame(box, bg=T.BG_CARD)
    btn_row.pack(fill="x", side="bottom")

    def _finish_skip() -> None:
        proc = proc_holder.get("proc")
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except OSError:
                pass
        result["dont_ask"] = bool(var_dont_ask.get())
        root.destroy()

    def _poll_install() -> None:
        proc = proc_holder.get("proc")
        if proc is None:
            return
        code = proc.poll()
        if code is None:
            root.after(300, _poll_install)
            return
        pbar.stop()
        ok, info = is_webview2_available()
        if ok:
            logger.info("Đã cài đặt thành công Microsoft Edge WebView2 (%s).", info)
            result["installed"] = True
            root.destroy()
            return
        logger.warning(
            "Cài đặt Edge WebView2 chưa hoàn tất (mã=%s, chi tiết=%s); chuyển sang giao diện tiêu chuẩn.",
            code,
            info,
        )
        msg_var.set(
            "Không thể cài tự động Edge WebView2 (có thể do mất mạng hoặc bị chặn quyền).\n"
            "Phần mềm sẽ tự mở giao diện tiêu chuẩn ngay bây giờ."
        )
        root.after(1200, root.destroy)

    def _start_install() -> None:
        if not installer.exists():
            logger.warning("Không tìm thấy file cài đặt %s; mở trang tải Microsoft.", installer)
            webbrowser.open(WEBVIEW2_DOWNLOAD_URL)
            result["dont_ask"] = bool(var_dont_ask.get())
            root.destroy()
            return

        btn_install.config(state="disabled", text="Đang cài đặt...")
        btn_skip.config(text="Hủy & dùng bản tiêu chuẩn")
        chk.config(state="disabled")
        msg_var.set(
            "Đang tải và cài đặt Microsoft Edge WebView2 tự động...\n"
            "Vui lòng giữ kết nối mạng và chờ khoảng 30–90 giây."
        )
        pbar.pack(fill="x", pady=(0, 10), before=chk)
        pbar.start(12)
        try:
            proc_holder["proc"] = subprocess.Popen(
                [str(installer), "/silent", "/install"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError as exc:
            logger.warning("Không thể khởi chạy bộ cài Edge WebView2: %s", exc)
            pbar.stop()
            root.destroy()
            return
        root.after(300, _poll_install)

    btn_install = tk.Button(
        btn_row,
        text="Cài đặt tự động (~1 phút)",
        command=_start_install,
        bg=T.BRAND_PRIMARY,
        fg=T.TEXT_ON_BRAND,
        activebackground=T.BRAND_PRIMARY_HOVER,
        activeforeground=T.TEXT_ON_BRAND,
        relief="flat",
        bd=0,
        font=("Segoe UI", 9, "bold"),
        padx=14,
        pady=7,
        cursor="hand2",
    )
    btn_install.pack(side="left", padx=(0, 10))

    btn_skip = tk.Button(
        btn_row,
        text="Dùng giao diện tiêu chuẩn",
        command=_finish_skip,
        bg=T.BG_INPUT,
        fg=T.TEXT_PRIMARY,
        activebackground=T.BG_ACTIVE,
        relief="flat",
        bd=0,
        font=("Segoe UI", 9),
        padx=14,
        pady=7,
        cursor="hand2",
    )
    btn_skip.pack(side="left")

    root.protocol("WM_DELETE_WINDOW", _finish_skip)  # type: ignore[union-attr]
    if owns_root:
        root.mainloop()
    else:
        parent_root.wait_window(root)
    return result["installed"], result["dont_ask"]
