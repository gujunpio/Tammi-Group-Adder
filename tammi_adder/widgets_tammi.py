"""Anti-aliased rounded Tammi widgets and vector icons for Tkinter using Pillow."""

from __future__ import annotations

import math
import tkinter as tk
import tkinter.font as tkfont
from typing import Any

from PIL import Image, ImageDraw, ImageTk

from tammi_adder import theme_tammi as T
from tammi_adder.paths import get_asset_path


def _hex_to_rgba(color: str, alpha: int = 255) -> tuple[int, int, int, int]:
    c = color.lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    return (int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16), alpha)


def _get_cache(widget: tk.Misc) -> dict[Any, ImageTk.PhotoImage]:
    """Attach image cache to the Tk root so destroyed test roots leak nothing."""
    root = widget.winfo_toplevel()
    cache = getattr(root, "_tammi_img_cache", None)
    if cache is None:
        cache = {}
        setattr(root, "_tammi_img_cache", cache)
    elif len(cache) > 512:
        cache.clear()
    return cache


def render_rounded_rect(
    widget: tk.Misc,
    width: int,
    height: int,
    *,
    radius: int,
    fill: str,
    border: str | None = None,
    border_width: int = 1,
    parent_bg: str = T.BG_CANVAS,
) -> ImageTk.PhotoImage:
    """Render a 4x-supersampled anti-aliased rounded rectangle PhotoImage."""
    w = max(2, int(width))
    h = max(2, int(height))
    r = max(0, min(int(radius), w // 2, h // 2))
    key = ("rrect", w, h, r, fill, border, border_width, parent_bg)
    cache = _get_cache(widget)
    cached = cache.get(key)
    if cached is not None:
        return cached

    scale = 4
    sw, sh, sr = w * scale, h * scale, r * scale
    bw = max(1, border_width) * scale if border else 0

    img = Image.new("RGBA", (sw, sh), _hex_to_rgba(parent_bg, 255))
    draw = ImageDraw.Draw(img)
    inset = scale // 2
    box = [inset, inset, sw - 1 - inset, sh - 1 - inset]
    draw.rounded_rectangle(
        box,
        radius=sr,
        fill=_hex_to_rgba(fill, 255),
        outline=_hex_to_rgba(border, 255) if border else None,
        width=bw,
    )
    out = img.resize((w, h), Image.Resampling.LANCZOS)
    photo = ImageTk.PhotoImage(out, master=widget)
    cache[key] = photo
    return photo


def render_vector_icon(
    widget: tk.Misc,
    name: str,
    *,
    color: str,
    size: int = 16,
) -> ImageTk.PhotoImage:
    """Render crisp 4x-supersampled minimalist outline/fill icons matching Tammi Web."""
    sz = max(10, int(size))
    key = ("icon", name, color, sz)
    cache = _get_cache(widget)
    cached = cache.get(key)
    if cached is not None:
        return cached

    scale = 4
    s = sz * scale
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    col = _hex_to_rgba(color, 255)
    stroke = max(4, int(s * 0.095))

    if name == "dashboard":
        # Clean 4-tile rounded grid icon (Tammi minimalist style)
        pad = int(s * 0.14)
        gap = int(s * 0.10)
        tile = (s - 2 * pad - gap) // 2
        rad = max(4, int(tile * 0.28))
        for gx in range(2):
            for gy in range(2):
                x0 = pad + gx * (tile + gap)
                y0 = pad + gy * (tile + gap)
                draw.rounded_rectangle(
                    [x0, y0, x0 + tile, y0 + tile],
                    radius=rad,
                    outline=col,
                    width=stroke,
                )
    elif name == "settings":
        # Crisp symmetric 8-tooth outline gear icon (zero Unicode distortion)
        cx = cy = s / 2.0
        r_outer = s * 0.36
        r_tooth = s * 0.44
        r_inner = s * 0.15
        tooth_w = max(5, int(s * 0.12))
        for i in range(8):
            ang = i * (math.pi / 4.0)
            x1 = cx + math.cos(ang) * (r_outer - stroke * 0.3)
            y1 = cy + math.sin(ang) * (r_outer - stroke * 0.3)
            x2 = cx + math.cos(ang) * r_tooth
            y2 = cy + math.sin(ang) * r_tooth
            draw.line([(x1, y1), (x2, y2)], fill=col, width=tooth_w)
            # Round cap on tooth tip
            cap_r = tooth_w / 2.0
            draw.ellipse([x2 - cap_r, y2 - cap_r, x2 + cap_r, y2 + cap_r], fill=col)
        draw.ellipse(
            [cx - r_outer, cy - r_outer, cx + r_outer, cy + r_outer],
            fill=(0, 0, 0, 0),
            outline=col,
            width=stroke,
        )
        draw.ellipse(
            [cx - r_inner, cy - r_inner, cx + r_inner, cy + r_inner],
            outline=col,
            width=stroke,
        )
    elif name == "play":
        # Crisp right-pointing play triangle
        p1 = (int(s * 0.28), int(s * 0.18))
        p2 = (int(s * 0.80), int(s * 0.50))
        p3 = (int(s * 0.28), int(s * 0.82))
        draw.polygon([p1, p2, p3], fill=col)
    else:
        r = int(s * 0.28)
        cx = cy = s // 2
        draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=col)

    out = img.resize((sz, sz), Image.Resampling.LANCZOS)
    photo = ImageTk.PhotoImage(out, master=widget)
    cache[key] = photo
    return photo


def load_brand_logo(widget: tk.Misc, size: int = 38) -> ImageTk.PhotoImage | None:
    """Load the crisp Tammi T+ rounded crimson PNG resized smoothly to ``size``."""
    sz = max(16, int(size))
    key = ("brand_logo", sz)
    cache = _get_cache(widget)
    cached = cache.get(key)
    if cached is not None:
        return cached
    png_path = get_asset_path("tammi_adder.png")
    if not png_path.exists():
        return None
    img = Image.open(png_path).convert("RGBA").resize((sz, sz), Image.Resampling.LANCZOS)
    photo = ImageTk.PhotoImage(img, master=widget)
    cache[key] = photo
    return photo


class RoundedButton(tk.Canvas):
    """Anti-aliased rounded pill/rect button with hover, disabled, and icon support."""

    def __init__(
        self,
        parent: tk.Misc,
        text: str,
        command: Any,
        *,
        palette: dict[str, str],
        font: tuple[Any, ...],
        parent_bg: str = T.BG_CARD,
        radius: int = 10,
        padx: int = 14,
        pady: int = 7,
        icon_name: str | None = None,
        icon_size: int = 13,
    ) -> None:
        self._text = text
        self._command = command
        self._palette = dict(palette)
        self._font_spec = font
        self._font_obj = tkfont.Font(root=parent.winfo_toplevel(), font=font)
        self._parent_bg = parent_bg
        self._radius = radius
        self._padx = padx
        self._pady = pady
        self._icon_name = icon_name
        self._icon_size = icon_size
        self._state = "normal"
        self._hovered = False
        self._pressed = False
        self._bg_photo: ImageTk.PhotoImage | None = None
        self._icon_photo: ImageTk.PhotoImage | None = None

        w, h = self._measure_size()
        super().__init__(
            parent,
            width=w,
            height=h,
            bg=parent_bg,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        self._redraw()

        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)

    def _measure_size(self) -> tuple[int, int]:
        text_w = self._font_obj.measure(self._text)
        line_h = self._font_obj.metrics("linespace")
        icon_w = (self._icon_size + 6) if self._icon_name else 0
        w = max(56, text_w + icon_w + self._padx * 2)
        h = max(28, max(line_h, self._icon_size) + self._pady * 2)
        return w, h

    def _current_colors(self) -> tuple[str, str, str]:
        p = self._palette
        if self._state == "disabled":
            return p["disabled_bg"], p["disabled_fg"], p["disabled_border"]
        bg = p["hover"] if (self._hovered or self._pressed) else p["bg"]
        return bg, p["fg"], p["border"]

    def _redraw(self) -> None:
        w, h = self._measure_size()
        super().configure(width=w, height=h, bg=self._parent_bg)
        bg, fg, border = self._current_colors()
        self.delete("all")
        self._bg_photo = render_rounded_rect(
            self,
            w,
            h,
            radius=self._radius,
            fill=bg,
            border=border,
            border_width=1,
            parent_bg=self._parent_bg,
        )
        self.create_image(0, 0, anchor="nw", image=self._bg_photo)

        cy = h // 2
        if self._icon_name:
            self._icon_photo = render_vector_icon(
                self, self._icon_name, color=fg, size=self._icon_size
            )
            text_w = self._font_obj.measure(self._text)
            total_w = self._icon_size + 6 + text_w
            start_x = (w - total_w) // 2
            self.create_image(start_x, cy, anchor="w", image=self._icon_photo)
            self.create_text(
                start_x + self._icon_size + 6,
                cy,
                text=self._text,
                fill=fg,
                font=self._font_spec,
                anchor="w",
            )
        else:
            self.create_text(
                w // 2,
                cy,
                text=self._text,
                fill=fg,
                font=self._font_spec,
                anchor="center",
            )

    def _on_enter(self, _e: Any) -> None:
        if self._state == "normal":
            self._hovered = True
            self._redraw()

    def _on_leave(self, _e: Any) -> None:
        self._hovered = False
        self._pressed = False
        if self._state == "normal":
            self._redraw()

    def _on_press(self, _e: Any) -> None:
        if self._state == "normal":
            self._pressed = True
            self._redraw()

    def _on_release(self, event: Any) -> None:
        was_pressed = self._pressed
        self._pressed = False
        if self._state == "normal":
            self._redraw()
            if was_pressed and 0 <= event.x <= self.winfo_width() and 0 <= event.y <= self.winfo_height():
                if callable(self._command):
                    self._command()

    def config(self, cnf: dict[str, Any] | None = None, **kw: Any) -> Any:  # type: ignore[override]
        return self.configure(cnf, **kw)

    def configure(self, cnf: dict[str, Any] | None = None, **kw: Any) -> Any:  # type: ignore[override]
        merged = dict(cnf or {}, **kw)
        changed = False
        if "text" in merged:
            self._text = str(merged.pop("text"))
            changed = True
        if "state" in merged:
            self._state = str(merged.pop("state"))
            if self._state == "disabled":
                self._hovered = False
                self._pressed = False
            super().configure(cursor="hand2" if self._state == "normal" else "arrow")
            changed = True
        if "palette" in merged:
            self._palette = dict(merged.pop("palette"))
            changed = True
        # Ignore raw tk.Button color keys passed by generic helpers
        for ignored in ("bg", "fg", "highlightbackground", "highlightcolor", "cursor"):
            merged.pop(ignored, None)
        if merged:
            super().configure(**merged)
        if changed:
            self._redraw()
        return None

    def cget(self, key: str) -> Any:  # type: ignore[override]
        if key == "text":
            return self._text
        if key == "state":
            return self._state
        return super().cget(key)


class RoundedNavButton(tk.Canvas):
    """Tammi Settings-style rounded sidebar navigation pill (#FDE8EE active + vector icon)."""

    def __init__(
        self,
        parent: tk.Misc,
        text: str,
        icon_name: str,
        command: Any,
        *,
        font_regular: tuple[Any, ...],
        font_bold: tuple[Any, ...],
        parent_bg: str = T.BG_SIDEBAR,
        height: int = 40,
        radius: int = 10,
    ) -> None:
        self._text = text
        self._icon_name = icon_name
        self._command = command
        self._font_regular = font_regular
        self._font_bold = font_bold
        self._parent_bg = parent_bg
        self._height = height
        self._radius = radius
        self._active = False
        self._hovered = False
        self._width = 188
        self._bg_photo: ImageTk.PhotoImage | None = None
        self._icon_photo: ImageTk.PhotoImage | None = None

        super().__init__(
            parent,
            width=self._width,
            height=self._height,
            bg=parent_bg,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        self.bind("<Configure>", self._on_resize)
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonRelease-1>", self._on_click)
        self._redraw()

    def set_active(self, active: bool) -> None:
        if self._active != active:
            self._active = active
            self._redraw()
        else:
            self._redraw()

    def _on_resize(self, event: Any) -> None:
        if event.width > 10 and event.width != self._width:
            self._width = event.width
            self._redraw()

    def _on_enter(self, _e: Any) -> None:
        self._hovered = True
        self._redraw()

    def _on_leave(self, _e: Any) -> None:
        self._hovered = False
        self._redraw()

    def _on_click(self, _e: Any) -> None:
        if callable(self._command):
            self._command()

    def _redraw(self) -> None:
        w = max(80, self._width)
        h = self._height
        if self._active:
            bg = T.BRAND_SOFT_HOVER if self._hovered else T.BRAND_SOFT_BG
            fg = T.BRAND_PRIMARY
            font = self._font_bold
        else:
            bg = T.BG_HOVER if self._hovered else self._parent_bg
            fg = T.TEXT_PRIMARY if self._hovered else T.TEXT_SECONDARY
            font = self._font_regular

        self.delete("all")
        if bg != self._parent_bg:
            self._bg_photo = render_rounded_rect(
                self,
                w,
                h,
                radius=self._radius,
                fill=bg,
                border=None,
                parent_bg=self._parent_bg,
            )
            self.create_image(0, 0, anchor="nw", image=self._bg_photo)

        icon_sz = 16
        self._icon_photo = render_vector_icon(self, self._icon_name, color=fg, size=icon_sz)
        cy = h // 2
        self.create_image(14, cy, anchor="w", image=self._icon_photo)
        self.create_text(
            14 + icon_sz + 10,
            cy,
            text=self._text,
            fill=fg,
            font=font,
            anchor="w",
        )


class RoundedPill(tk.Canvas):
    """Anti-aliased full-pill status badge matching Tammi Web pills."""

    def __init__(
        self,
        parent: tk.Misc,
        text: str = "",
        *,
        bg: str = T.BG_SUBTLE,
        fg: str = T.TEXT_SECONDARY,
        border: str | None = T.BORDER_CARD,
        parent_bg: str = T.BG_CARD,
        font: tuple[Any, ...] = ("Segoe UI", 9, "bold"),
        padx: int = 12,
        pady: int = 4,
        full_width: bool = False,
        radius: int | None = None,
    ) -> None:
        self._text = text
        self._fill = bg
        self._fg = fg
        self._border = border
        self._parent_bg = parent_bg
        self._font_spec = font
        self._font_obj = tkfont.Font(root=parent.winfo_toplevel(), font=font)
        self._padx = padx
        self._pady = pady
        self._full_width = full_width
        self._radius_override = radius
        self._cur_width = 0
        self._bg_photo: ImageTk.PhotoImage | None = None

        w, h = self._measure_size()
        super().__init__(
            parent,
            width=w,
            height=h,
            bg=parent_bg,
            highlightthickness=0,
            bd=0,
        )
        if full_width:
            self.bind("<Configure>", self._on_resize)
        self._redraw()

    def _measure_size(self) -> tuple[int, int]:
        text_w = self._font_obj.measure(self._text) if self._text else 0
        line_h = self._font_obj.metrics("linespace")
        w = max(24, text_w + self._padx * 2)
        h = max(24, line_h + self._pady * 2)
        return w, h

    def _on_resize(self, event: Any) -> None:
        if event.width > 10 and event.width != self._cur_width:
            self._cur_width = event.width
            self._redraw()

    def _redraw(self) -> None:
        w, h = self._measure_size()
        if self._full_width and self._cur_width > 10:
            w = self._cur_width

        self.delete("all")
        if not self._text:
            super().configure(width=w, height=h, bg=self._parent_bg)
            return

        if self._full_width and self._cur_width > 10:
            max_tw = max(40, w - self._padx * 2)
            # Measure actual wrapped height cleanly via temporary text item
            tid = self.create_text(
                self._padx,
                self._pady,
                text=self._text,
                fill=self._fg,
                font=self._font_spec,
                anchor="nw",
                width=max_tw,
            )
            bbox = self.bbox(tid)
            if bbox is not None:
                h = max(24, (bbox[3] - bbox[1]) + self._pady * 2)
            self.delete(tid)
            super().configure(height=h, bg=self._parent_bg)
        else:
            super().configure(width=w, height=h, bg=self._parent_bg)

        rad = self._radius_override if self._radius_override is not None else (h // 2)
        self._bg_photo = render_rounded_rect(
            self,
            w,
            h,
            radius=rad,
            fill=self._fill,
            border=self._border,
            border_width=1,
            parent_bg=self._parent_bg,
        )
        self.create_image(0, 0, anchor="nw", image=self._bg_photo)
        if self._full_width:
            self.create_text(
                self._padx,
                h // 2,
                text=self._text,
                fill=self._fg,
                font=self._font_spec,
                anchor="w",
                width=max(40, w - self._padx * 2),
            )
        else:
            self.create_text(
                w // 2,
                h // 2,
                text=self._text,
                fill=self._fg,
                font=self._font_spec,
                anchor="center",
            )

    def config(self, cnf: dict[str, Any] | None = None, **kw: Any) -> Any:  # type: ignore[override]
        return self.configure(cnf, **kw)

    def configure(self, cnf: dict[str, Any] | None = None, **kw: Any) -> Any:  # type: ignore[override]
        merged = dict(cnf or {}, **kw)
        changed = False
        if "text" in merged:
            self._text = str(merged.pop("text"))
            changed = True
        if "bg" in merged:
            self._fill = str(merged.pop("bg"))
            changed = True
        if "fg" in merged:
            self._fg = str(merged.pop("fg"))
            changed = True
        if "highlightbackground" in merged:
            self._border = str(merged.pop("highlightbackground"))
            changed = True
        if "border" in merged:
            self._border = merged.pop("border")
            changed = True
        for ignored in ("highlightcolor", "padx", "pady"):
            merged.pop(ignored, None)
        if merged:
            super().configure(**merged)
        if changed:
            self._redraw()
        return None

    def cget(self, key: str) -> Any:  # type: ignore[override]
        if key == "text":
            return self._text
        return super().cget(key)


class RoundedCard(tk.Frame):
    """White floating card with anti-aliased rounded corners on Tammi #F5F6F8 canvas."""

    def __init__(
        self,
        parent: tk.Misc,
        *,
        bg: str = T.BG_CARD,
        border: str = T.BORDER_CARD,
        parent_bg: str = T.BG_CANVAS,
        radius: int = 14,
        padx: int = 16,
        pady: int = 12,
    ) -> None:
        super().__init__(parent, bg=parent_bg, highlightthickness=0, bd=0)
        self._card_bg = bg
        self._border = border
        self._parent_bg = parent_bg
        self._radius = radius
        self._last_size: tuple[int, int] = (0, 0)
        self._bg_photo: ImageTk.PhotoImage | None = None

        self._bg_label = tk.Label(self, bg=parent_bg, bd=0, highlightthickness=0)
        self._bg_label.place(x=0, y=0, relwidth=1.0, relheight=1.0)

        self.inner = tk.Frame(self, bg=bg, highlightthickness=0, bd=0)
        self.inner.pack(fill="both", expand=True, padx=padx, pady=pady)
        self._bg_label.lower()

        self.bind("<Configure>", self._on_configure)

    def _on_configure(self, event: Any) -> None:
        w, h = event.width, event.height
        if w < 12 or h < 12 or (w, h) == self._last_size:
            return
        self._last_size = (w, h)
        self._bg_photo = render_rounded_rect(
            self,
            w,
            h,
            radius=self._radius,
            fill=self._card_bg,
            border=self._border,
            border_width=1,
            parent_bg=self._parent_bg,
        )
        self._bg_label.configure(image=self._bg_photo)
        self._bg_label.lower()
