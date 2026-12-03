"""Playwright page driver for Tammi Web (must be called on the worker thread only)."""

from __future__ import annotations

import logging
import random
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from playwright.sync_api import Page

from tammi_adder import selectors
from tammi_adder.phones import digits_only

logger = logging.getLogger(__name__)


class TammiPageError(RuntimeError):
    """Raised on unexpected Tammi DOM or verification failures."""


class SessionExpiredError(TammiPageError):
    """Raised when Tammi no longer appears logged in."""


@dataclass(frozen=True)
class GroupInfo:
    name: str
    member_count: int


@dataclass(frozen=True)
class LookupOutcome:
    """Classification of a single phone search in the 'Thêm thành viên' modal."""

    status: str  # "TICKABLE" | "ALREADY_MEMBER" | "EMPTY" | "UNKNOWN" | "TIMEOUT"
    phone: str
    display_name: str = ""


def _parse_int(raw: str) -> int:
    cleaned = raw.replace(".", "").replace(",", "").strip()
    return int(cleaned)


def _strip_leading_tilde(name: str) -> str:
    text = name.strip()
    if text.startswith("~"):
        text = text[1:].strip()
    return text


def capture_failure_artifacts(page: Page, logs_dir: Path, label: str) -> tuple[Path | None, Path | None]:
    """Save a screenshot and dialog/page HTML snippet into logs/."""
    logs_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_label = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in label)
    png_path = logs_dir / f"err_{safe_label}_{ts}.png"
    html_path = logs_dir / f"err_{safe_label}_{ts}.html"

    saved_png: Path | None = None
    saved_html: Path | None = None
    try:
        page.screenshot(path=str(png_path), full_page=False)
        saved_png = png_path
    except Exception as exc:  # noqa: BLE001
        logger.warning("Failed to capture failure screenshot: %s", exc)

    try:
        dialog = selectors.add_member_dialog(page)
        if dialog.count() > 0:
            snippet = dialog.inner_html(timeout=2000)
        else:
            snippet = page.content()
        html_path.write_text(snippet, encoding="utf-8")
        saved_html = html_path
    except Exception as exc:  # noqa: BLE001
        logger.warning("Failed to capture failure HTML snippet: %s", exc)

    return saved_png, saved_html


class TammiPageDriver:
    """Encapsulates all Playwright DOM interactions with Tammi Web."""

    def __init__(self, page: Page, logs_dir: Path) -> None:
        self.page = page
        self.logs_dir = logs_dir
        self.target_group_name: str = ""

    def is_logged_in(self, timeout_ms: int = 2000) -> bool:
        """Return True when the 'Trò chuyện' chat list is visible."""
        try:
            selectors.chat_list_heading(self.page).wait_for(state="visible", timeout=timeout_ms)
            return True
        except Exception:  # noqa: BLE001
            return False

    def read_member_count(self) -> int:
        """Read current group member count from header and/or right panel."""
        header_val: int | None = None
        panel_val: int | None = None

        hdr = selectors.header_member_count(self.page)
        if hdr.count() > 0 and hdr.is_visible():
            m = selectors.HEADER_MEMBER_COUNT_RE.search(hdr.inner_text())
            if m:
                header_val = _parse_int(m.group(1))

        pnl = selectors.panel_member_count(self.page)
        if pnl.count() > 0 and pnl.is_visible():
            m = selectors.PANEL_MEMBER_COUNT_RE.search(pnl.inner_text())
            if m:
                panel_val = _parse_int(m.group(1))

        if header_val is not None and panel_val is not None:
            if header_val != panel_val:
                logger.warning(
                    "Header member count (%d) differs from panel count (%d); using header.",
                    header_val,
                    panel_val,
                )
            return header_val
        if header_val is not None:
            return header_val
        if panel_val is not None:
            return panel_val
        raise TammiPageError("Could not read group member count from header or panel")

    def read_group_info(self) -> GroupInfo:
        """Read the open group's title and member count."""
        title_loc = selectors.group_title(self.page)
        if title_loc.count() == 0 or not title_loc.is_visible():
            raise TammiPageError("Group header title is not visible")
        name = title_loc.inner_text().strip()
        self.target_group_name = name
        count = self.read_member_count()
        return GroupInfo(name=name, member_count=count)

    def is_modal_open(self) -> bool:
        dialog = selectors.add_member_dialog(self.page)
        return dialog.count() > 0 and dialog.is_visible()

    def _ensure_group_and_panel_open(self) -> None:
        """Ensure the target group chat and right 'Thông tin chung' panel are visible."""
        tile = selectors.add_people_tile(self.page)
        if tile.count() > 0 and tile.is_visible():
            return

        title_loc = selectors.group_title(self.page)
        if (title_loc.count() == 0 or not title_loc.is_visible()) and self.target_group_name:
            chat_item = selectors.left_chat_item_by_name(self.page, self.target_group_name)
            if chat_item.count() > 0 and chat_item.is_visible():
                logger.info("Re-opening target group %r from left chat list.", self.target_group_name)
                chat_item.click()
                try:
                    title_loc.wait_for(state="visible", timeout=4000)
                except Exception:  # noqa: BLE001
                    pass

        if tile.count() > 0 and tile.is_visible():
            return

        if title_loc.count() > 0 and title_loc.is_visible():
            info_btn = selectors.header_info_button(self.page)
            if info_btn.count() > 0 and info_btn.is_visible():
                logger.info("Expanding right 'Thông tin chung' panel via header info button.")
                info_btn.click()
                try:
                    tile.wait_for(state="visible", timeout=3000)
                except Exception:  # noqa: BLE001
                    pass

    def open_modal(self, timeout_ms: int = 8000) -> None:
        """Ensure the 'Thêm thành viên' modal is open."""
        if self.is_modal_open():
            return
        if not self.is_logged_in(timeout_ms=2000):
            raise SessionExpiredError("Tammi session is not logged in")

        self._ensure_group_and_panel_open()
        tile = selectors.add_people_tile(self.page)
        if tile.count() == 0 or not tile.is_visible():
            raise TammiPageError("'Thêm người' button is not visible on the right panel")

        dialog = selectors.add_member_dialog(self.page)
        per_try_ms = max(2000, timeout_ms // 2)
        for attempt in range(2):
            tile.click()
            try:
                dialog.wait_for(state="visible", timeout=per_try_ms)
                selectors.search_input(dialog).wait_for(state="visible", timeout=timeout_ms)
                return
            except Exception:  # noqa: BLE001
                if attempt == 0:
                    logger.warning("Modal did not open after clicking 'Thêm người'; retrying click.")
                    continue
                raise

    def close_modal(self, timeout_ms: int = 5000) -> None:
        """Close the 'Thêm thành viên' modal if it is currently open."""
        dialog = selectors.add_member_dialog(self.page)
        if dialog.count() == 0 or not dialog.is_visible():
            return
        cancel_btn = selectors.dialog_cancel_button(dialog)
        close_btn = selectors.dialog_close_button(dialog)
        if cancel_btn.count() > 0 and cancel_btn.is_visible():
            cancel_btn.click()
        elif close_btn.count() > 0 and close_btn.is_visible():
            close_btn.click()
        else:
            self.page.keyboard.press("Escape")
        try:
            dialog.wait_for(state="hidden", timeout=timeout_ms)
        except Exception:  # noqa: BLE001
            # Fallback to Close button / Escape if first attempt did not dismiss.
            if close_btn.count() > 0 and close_btn.is_visible():
                close_btn.click()
            else:
                self.page.keyboard.press("Escape")
            dialog.wait_for(state="hidden", timeout=timeout_ms)

    def selected_count(self) -> int:
        """Return the N in 'Đã chọn (N)' inside the open modal (0 if hidden)."""
        dialog = selectors.add_member_dialog(self.page)
        if dialog.count() == 0 or not dialog.is_visible():
            return 0
        counter = selectors.selected_counter(dialog)
        if counter.count() == 0 or not counter.is_visible():
            return 0
        m = selectors.SELECTED_COUNT_RE.search(counter.inner_text())
        return int(m.group(1)) if m else 0

    def _clear_search_input(self, dialog) -> None:
        inp = selectors.search_input(dialog)
        clear_btn = selectors.clear_search_button(dialog)
        if clear_btn.count() > 0 and clear_btn.is_visible():
            try:
                clear_btn.click()
            except Exception:  # noqa: BLE001
                pass
        inp.click()
        if inp.input_value():
            inp.press("Control+A")
            inp.press("Backspace")

    def _find_matching_card(self, dialog, target_digits: str):
        cards = selectors.result_cards(dialog)
        count = cards.count()
        for idx in range(count):
            card = cards.nth(idx)
            phone_loc = selectors.card_phone_text(card)
            if phone_loc.count() == 0:
                continue
            card_digits = digits_only(phone_loc.inner_text())
            if card_digits == target_digits:
                return card
        return None

    def _has_blank_unknown_card(self, dialog) -> bool:
        """Return True when a result card is rendered with neither phone nor name."""
        cards = selectors.result_cards(dialog)
        count = cards.count()
        for idx in range(count):
            card = cards.nth(idx)
            phone_loc = selectors.card_phone_text(card)
            name_loc = selectors.card_display_name(card)
            card_digits = digits_only(phone_loc.inner_text()) if phone_loc.count() > 0 else ""
            display_name = (
                _strip_leading_tilde(name_loc.inner_text()) if name_loc.count() > 0 else ""
            )
            if not card_digits and not display_name:
                return True
        return False

    def _is_card_already_member(self, card) -> bool:
        cb_input = selectors.card_checkbox_input(card)
        if cb_input.count() > 0 and cb_input.is_disabled():
            return True
        wrapper = selectors.card_checkbox_wrapper(card)
        if wrapper.count() > 0:
            cls = wrapper.get_attribute("class") or ""
            if "ant-checkbox-wrapper-disabled" in cls:
                return True
        box = card.locator(".ant-checkbox").first
        if box.count() > 0:
            cls = box.get_attribute("class") or ""
            if "ant-checkbox-disabled" in cls:
                return True
        header_row = selectors.card_phone_header_row(card)
        if header_row.count() > 0 and selectors.TXT_MEMBER_BADGE in header_row.inner_text():
            return True
        return False

    def lookup(
        self,
        phone: str,
        *,
        typing_delay_ms: tuple[int, int] = (40, 120),
        empty_confirm_ms: int = 1200,
        timeout_sec: float = 8.0,
    ) -> LookupOutcome:
        """Type ``phone`` into the modal search box and wait for HIT or confirmed EMPTY."""
        self.open_modal()
        dialog = selectors.add_member_dialog(self.page)
        target_digits = digits_only(phone)

        self._clear_search_input(dialog)
        inp = selectors.search_input(dialog)
        per_key_delay = random.randint(typing_delay_ms[0], typing_delay_ms[1])
        inp.press_sequentially(phone, delay=per_key_delay)
        last_keystroke_at = time.monotonic()

        empty_first_seen_at: float | None = None
        unknown_first_seen_at: float | None = None
        deadline = last_keystroke_at + timeout_sec
        empty_confirm_sec = empty_confirm_ms / 1000.0

        while time.monotonic() < deadline:
            if not self.is_modal_open():
                raise TammiPageError("Modal closed unexpectedly during lookup")

            card = self._find_matching_card(dialog, target_digits)
            if card is not None:
                name_loc = selectors.card_display_name(card)
                display_name = (
                    _strip_leading_tilde(name_loc.inner_text())
                    if name_loc.count() > 0
                    else ""
                )
                if self._is_card_already_member(card):
                    return LookupOutcome(
                        status="ALREADY_MEMBER",
                        phone=phone,
                        display_name=display_name,
                    )
                return LookupOutcome(
                    status="TICKABLE",
                    phone=phone,
                    display_name=display_name,
                )

            empty_loc = selectors.empty_state_heading(dialog)
            if empty_loc.count() > 0 and empty_loc.is_visible():
                unknown_first_seen_at = None
                now = time.monotonic()
                if empty_first_seen_at is None:
                    empty_first_seen_at = now
                if (now - last_keystroke_at) >= empty_confirm_sec and (
                    now - empty_first_seen_at
                ) >= empty_confirm_sec:
                    return LookupOutcome(status="EMPTY", phone=phone)
            else:
                empty_first_seen_at = None
                if self._has_blank_unknown_card(dialog):
                    now = time.monotonic()
                    if unknown_first_seen_at is None:
                        unknown_first_seen_at = now
                    if (now - last_keystroke_at) >= empty_confirm_sec and (
                        now - unknown_first_seen_at
                    ) >= empty_confirm_sec:
                        return LookupOutcome(status="UNKNOWN", phone=phone)
                else:
                    unknown_first_seen_at = None

            self.page.wait_for_timeout(100)

        return LookupOutcome(status="TIMEOUT", phone=phone)

    def _is_card_checked(self, card) -> bool:
        cb_input = selectors.card_checkbox_input(card)
        if cb_input.count() > 0 and cb_input.is_checked():
            return True
        wrapper = selectors.card_checkbox_wrapper(card)
        if wrapper.count() > 0 and "ant-checkbox-wrapper-checked" in (
            wrapper.get_attribute("class") or ""
        ):
            return True
        return False

    def tick_current(self, phone: str, timeout_sec: float = 5.0) -> int:
        """Tick the enabled checkbox for ``phone`` and verify 'Đã chọn (N)' increases by 1."""
        dialog = selectors.add_member_dialog(self.page)
        target_digits = digits_only(phone)
        card = self._find_matching_card(dialog, target_digits)
        if card is None:
            raise TammiPageError(f"Result card for {phone} disappeared before ticking")
        if self._is_card_already_member(card):
            raise TammiPageError(f"Refusing to tick already-member row for {phone}")
        if self._is_card_checked(card):
            raise TammiPageError(f"Checkbox for {phone} is already checked; refusing to uncheck")

        before = self.selected_count()
        wrapper = selectors.card_checkbox_wrapper(card)
        if wrapper.count() > 0 and wrapper.is_visible():
            wrapper.click()
        else:
            selectors.card_checkbox_input(card).check()

        deadline = time.monotonic() + timeout_sec
        while time.monotonic() < deadline:
            current = self.selected_count()
            if current == before + 1:
                return current
            self.page.wait_for_timeout(80)

        raise TammiPageError(
            f"Selection count did not increase by 1 after ticking {phone} "
            f"(before={before}, after={self.selected_count()})"
        )

    def commit_batch(
        self,
        expected_selected: int,
        *,
        close_timeout_sec: float = 15.0,
        count_timeout_sec: float = 10.0,
    ) -> tuple[bool, int, int | None]:
        """Click dialog 'Thêm', wait for modal close, and verify member count increased by K.

        Never retries automatically if verification fails.
        """
        dialog = selectors.add_member_dialog(self.page)
        actual_selected = self.selected_count()
        if actual_selected <= 0 or actual_selected != expected_selected:
            raise TammiPageError(
                f"Selection count mismatch before commit: expected={expected_selected}, actual={actual_selected}"
            )

        before_count = self.read_member_count()
        add_btn = selectors.dialog_add_button(dialog)
        add_btn.wait_for(state="visible", timeout=5000)
        if add_btn.is_disabled():
            raise TammiPageError("Dialog 'Thêm' button is unexpectedly disabled")

        add_btn.click()
        dialog.wait_for(state="hidden", timeout=int(close_timeout_sec * 1000))

        expected_after = before_count + actual_selected
        deadline = time.monotonic() + count_timeout_sec
        last_seen: int | None = None
        while time.monotonic() < deadline:
            try:
                last_seen = self.read_member_count()
                if last_seen == expected_after:
                    return True, before_count, last_seen
            except TammiPageError:
                pass
            self.page.wait_for_timeout(250)

        capture_failure_artifacts(self.page, self.logs_dir, "commit_verify_mismatch")
        return False, before_count, last_seen

    def recover_ui(self, max_attempts: int = 3) -> bool:
        """Reset modal state cleanly by closing any open modal before reopening."""
        if not self.is_logged_in(timeout_ms=2000):
            raise SessionExpiredError("Tammi session expired")

        for attempt in range(1, max_attempts + 1):
            try:
                if self.is_modal_open():
                    self.close_modal(timeout_ms=4000)
                self.page.wait_for_timeout(400 * attempt)
                self.open_modal(timeout_ms=6000)
                if self.selected_count() == 0:
                    return True
                logger.warning("Modal reopened with non-zero selections (%d); retrying close.", self.selected_count())
            except SessionExpiredError:
                raise
            except Exception as exc:  # noqa: BLE001
                logger.warning("UI recovery attempt %d/%d failed: %s", attempt, max_attempts, exc)

        capture_failure_artifacts(self.page, self.logs_dir, "ui_recovery_failed")
        return False
