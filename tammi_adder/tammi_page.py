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
from tammi_adder.phones import canonical_vn_digits, digits_only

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
        logger.warning("Không thể chụp ảnh màn hình lỗi: %s", exc)

    try:
        dialog = selectors.add_member_dialog(page)
        if dialog.count() > 0:
            snippet = dialog.inner_html(timeout=2000)
        else:
            snippet = page.content()
        html_path.write_text(snippet, encoding="utf-8")
        saved_html = html_path
    except Exception as exc:  # noqa: BLE001
        logger.warning("Không thể lưu HTML đoạn lỗi: %s", exc)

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
                    "Số thành viên ở header (%d) khác bảng bên phải (%d); ưu tiên dùng số ở header.",
                    header_val,
                    panel_val,
                )
            return header_val
        if header_val is not None:
            return header_val
        if panel_val is not None:
            return panel_val
        raise TammiPageError("Không đọc được số lượng thành viên nhóm trên tiêu đề hoặc bảng bên phải")

    def read_group_info(self) -> GroupInfo:
        """Read the open group's title and member count."""
        title_loc = selectors.group_title(self.page)
        if title_loc.count() == 0 or not title_loc.is_visible():
            raise TammiPageError("Không thấy tiêu đề tên nhóm trên giao diện")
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
                logger.info("Đang mở lại nhóm mục tiêu %r từ danh sách trò chuyện bên trái.", self.target_group_name)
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
                logger.info("Đang mở bảng 'Thông tin chung' bên phải qua nút (i) ở header.")
                info_btn.click()
                try:
                    tile.wait_for(state="visible", timeout=3000)
                    self.page.wait_for_timeout(150)
                except Exception:  # noqa: BLE001
                    pass

    def _dismiss_confirm_cancel_dialog(self, click_timeout: int = 1500) -> bool:
        """Click 'Xác nhận' if Tammi's 'Bạn muốn huỷ thêm thành viên?' popup is visible."""
        confirms = selectors.confirm_cancel_dialogs(self.page)
        if confirms.count() == 0:
            return False
        dlg = confirms.last
        if not dlg.is_visible():
            return False
        btn = selectors.dialog_confirm_button(dlg)
        if btn.count() > 0 and btn.is_visible():
            try:
                btn.click(timeout=click_timeout)
                logger.info("Đã bấm 'Xác nhận' để đóng hộp thoại hủy thêm thành viên.")
                deadline = time.monotonic() + 1.0
                while time.monotonic() < deadline:
                    if confirms.count() == 0 or not confirms.last.is_visible():
                        break
                    self.page.wait_for_timeout(40)
                return True
            except Exception as exc:  # noqa: BLE001
                logger.debug("Bấm nút 'Xác nhận' đóng modal thất bại: %s", exc)
        return False

    def open_modal(self, timeout_ms: int = 8000) -> None:
        """Ensure the 'Thêm thành viên' modal is open without double-opening stacked overlays."""
        self._dismiss_confirm_cancel_dialog()
        if self.is_modal_open():
            return
        if not self.is_logged_in(timeout_ms=2000):
            raise SessionExpiredError("Tài khoản Tammi chưa đăng nhập")

        self._ensure_group_and_panel_open()
        tile = selectors.add_people_tile(self.page)
        if tile.count() == 0 or not tile.is_visible():
            raise TammiPageError("Không thấy nút 'Thêm người' ở bảng bên phải")

        dialogs = selectors.add_member_dialogs(self.page)
        per_try_ms = max(6000, timeout_ms)
        for attempt in range(2):
            if self.is_modal_open():
                break
            # Only click 'Thêm người' if no modal is already mounting in DOM.
            if attempt == 0 or dialogs.count() == 0:
                tile.scroll_into_view_if_needed()
                tile.click()
            dialog = selectors.add_member_dialog(self.page)
            try:
                dialog.wait_for(state="visible", timeout=per_try_ms)
                selectors.search_input(dialog).wait_for(state="visible", timeout=timeout_ms)
                self._ensure_modal_layout_usable(dialog)
                return
            except Exception:  # noqa: BLE001
                if attempt == 0:
                    logger.warning("Hộp thoại 'Thêm thành viên' chưa mở sau khi bấm 'Thêm người'; đang thử lại.")
                    continue
                raise

    def close_modal(self, timeout_ms: int = 5000) -> None:
        """Close all open 'Thêm thành viên' modals cleanly (auto-confirming discard popup)."""
        click_timeout = min(2500, max(1000, timeout_ms))
        self._dismiss_confirm_cancel_dialog(click_timeout=click_timeout)
        dialogs = selectors.add_member_dialogs(self.page)
        step_sec = max(1.0, timeout_ms / 1000.0)
        for _ in range(5):
            self._dismiss_confirm_cancel_dialog(click_timeout=click_timeout)
            prev_count = dialogs.count()
            if prev_count == 0:
                return
            dialog = dialogs.last
            if not dialog.is_visible():
                return

            cancel_btn = selectors.dialog_cancel_button(dialog)
            close_btn = selectors.dialog_close_button(dialog)

            def _wait_dismissed() -> bool:
                deadline = time.monotonic() + step_sec
                while time.monotonic() < deadline:
                    self._dismiss_confirm_cancel_dialog(click_timeout=click_timeout)
                    cur = dialogs.count()
                    if cur < prev_count:
                        return True
                    if cur == 0 or not dialogs.last.is_visible():
                        return True
                    self.page.wait_for_timeout(50)
                return False

            dismissed = False
            if cancel_btn.count() > 0 and cancel_btn.is_visible():
                try:
                    cancel_btn.click(timeout=click_timeout)
                    dismissed = _wait_dismissed()
                except Exception as exc:  # noqa: BLE001
                    logger.debug("Bấm nút 'Hủy' modal thất bại (%s); thử bấm nút đóng (X).", exc)

            if not dismissed and close_btn.count() > 0 and close_btn.is_visible():
                try:
                    close_btn.click(timeout=click_timeout)
                    dismissed = _wait_dismissed()
                except Exception as exc:  # noqa: BLE001
                    logger.debug("Bấm nút đóng (X) modal thất bại (%s); thử bấm phím Escape.", exc)

            if not dismissed:
                self.page.keyboard.press("Escape")
                if not _wait_dismissed():
                    raise TammiPageError("Hết thời gian chờ đóng hộp thoại 'Thêm thành viên'")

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

    def _ensure_modal_layout_usable(self, dialog) -> None:
        """Keep search box in viewport if a large contact list stretches the modal vertically."""
        try:
            dialog.evaluate(
                r"""(el, placeholder) => {
                    const inp = el.querySelector(`input[placeholder="${placeholder}"]`);
                    if (!inp) return;
                    const content = el.querySelector(".ant-modal-content");
                    const rect = inp.getBoundingClientRect();
                    const contentRect = content ? content.getBoundingClientRect() : null;
                    const overflows =
                        rect.top < 8 ||
                        rect.bottom > window.innerHeight - 8 ||
                        (contentRect && (contentRect.top < 0 || contentRect.height > window.innerHeight * 0.92));
                    if (!overflows) return;

                    if (content) {
                        content.style.maxHeight = "90vh";
                        content.style.overflowY = "auto";
                    }
                    const picker = el.querySelector("app-picker-checkbox-ui");
                    if (picker) {
                        picker.style.width = "100%";
                        picker.style.maxHeight = "65vh";
                        picker.style.display = "flex";
                        picker.style.flexDirection = "column";
                        picker.style.minHeight = "0";
                    }
                    const vs = el.querySelector("app-virtual-scroll");
                    if (vs && vs.parentElement) {
                        vs.parentElement.style.overflowY = "auto";
                        vs.parentElement.style.maxHeight = "48vh";
                        vs.parentElement.style.minHeight = "120px";
                    }
                    if (content) content.scrollTop = 0;
                    el.scrollTop = 0;
                }""",
                selectors.TXT_SEARCH_PLACEHOLDER,
            )
        except Exception:  # noqa: BLE001
            pass

    def _clear_search_input(self, dialog) -> None:
        self._ensure_modal_layout_usable(dialog)
        inp = selectors.search_input(dialog)
        inp.scroll_into_view_if_needed()
        inp.click(timeout=5000)
        if inp.input_value():
            inp.press("Control+A")
            inp.press("Backspace")
        if inp.input_value():
            clear_btn = selectors.clear_search_button(dialog)
            if clear_btn.count() > 0 and clear_btn.is_visible():
                try:
                    clear_btn.click(timeout=2000)
                except Exception:  # noqa: BLE001
                    pass
            inp.click(timeout=5000)
            if inp.input_value():
                inp.press("Control+A")
                inp.press("Backspace")

    def _type_search_phone(
        self, dialog, phone: str, target_digits: str, typing_delay_ms: tuple[int, int]
    ) -> float:
        """Clear and type ``phone``, verifying the input matches ``target_digits``."""
        inp = selectors.search_input(dialog)
        for attempt in range(2):
            self._clear_search_input(dialog)
            per_key_delay = random.randint(typing_delay_ms[0], typing_delay_ms[1])
            inp.press_sequentially(phone, delay=per_key_delay)
            last_keystroke_at = time.monotonic()
            if digits_only(inp.input_value()) == target_digits:
                return last_keystroke_at
            logger.debug(
                "Ô tìm kiếm bị lệch sau khi gõ %s (nhận được=%r, lần=%d); đang thử gõ lại.",
                phone,
                inp.input_value(),
                attempt + 1,
            )
            self.page.wait_for_timeout(80)
        return time.monotonic()

    def _inspect_dialog_state(self, dialog, target_digits: str) -> dict[str, Any]:
        """Inspect modal cards, section headings, and empty state in a single fast DOM call."""
        return dialog.evaluate(
            r"""(el, params) => {
                const targetDigits = params.targetDigits;
                const searchHeadingText = params.searchHeadingText;
                const recentHeadingText = params.recentHeadingText;
                const contactsHeadingText = params.contactsHeadingText;
                const emptyText = params.emptyText;
                const memberBadge = params.memberBadge;

                const isVisible = (node) => {
                    if (!node) return false;
                    const style = window.getComputedStyle(node);
                    if (style.display === "none" || style.visibility === "hidden") return false;
                    const rect = node.getBoundingClientRect();
                    return rect.width > 0 || rect.height > 0;
                };

                let emptyVisible = false;
                for (const h1 of el.querySelectorAll("h1")) {
                    if ((h1.innerText || "").includes(emptyText) && isVisible(h1)) {
                        emptyVisible = true;
                        break;
                    }
                }

                const normalizeVnDigits = (raw) => {
                    const d = (raw || "").replace(/\D/g, "");
                    if (d.startsWith("84") && d.length === 11) {
                        return "0" + d.slice(2);
                    }
                    if (d.startsWith("840") && d.length === 12) {
                        return "0" + d.slice(3);
                    }
                    return d;
                };
                const canonicalTarget = normalizeVnDigits(targetDigits);

                let currentSection = "none";
                let hasSearchHeading = false;
                let hasInitialHeading = false;
                const cards = [];

                const vsRows = el.querySelectorAll(".app-virtual-scroll-row");
                const inspectCardNode = (cardNode, cardIndex, section) => {
                    const ownerEl = cardNode.querySelector("p.owner-name, .owner-name");
                    const rawOwner = ownerEl ? (ownerEl.innerText || "").trim() : "";
                    const ownerDigits = normalizeVnDigits(rawOwner);
                    const secEl = cardNode.querySelector("span.text-text-secondary");
                    let rawSecondary = secEl ? (secEl.innerText || "").trim() : "";
                    if (rawSecondary.startsWith("~")) {
                        rawSecondary = rawSecondary.slice(1).trim();
                    }
                    const cbInput = cardNode.querySelector('input[type="checkbox"]');
                    const cbWrapper = cardNode.querySelector("[nz-checkbox]");
                    const cbBox = cardNode.querySelector(".ant-checkbox");
                    const headerRow = ownerEl ? ownerEl.parentElement : null;
                    const isMember = Boolean(
                        (cbInput && cbInput.disabled) ||
                        (cbWrapper && (cbWrapper.className || "").includes("ant-checkbox-wrapper-disabled")) ||
                        (cbBox && (cbBox.className || "").includes("ant-checkbox-disabled")) ||
                        (headerRow && (headerRow.innerText || "").includes(memberBadge))
                    );
                    const isBlank = rawOwner === "" && rawSecondary === "";
                    cards.push({
                        index: cardIndex,
                        section,
                        ownerDigits,
                        rawSecondary,
                        isMember,
                        isBlank,
                    });
                };

                if (vsRows.length > 0) {
                    let cardIdx = 0;
                    for (const row of vsRows) {
                        const h3 = row.querySelector("h3");
                        if (h3) {
                            const ht = (h3.innerText || "").trim();
                            if (ht.includes(searchHeadingText)) {
                                currentSection = "search";
                                hasSearchHeading = true;
                            } else if (ht.includes(recentHeadingText)) {
                                currentSection = "recent";
                                hasInitialHeading = true;
                            } else if (ht.includes(contactsHeadingText)) {
                                currentSection = "contacts";
                                hasInitialHeading = true;
                            }
                        }
                        const hasCheckbox = Boolean(row.querySelector('input[type="checkbox"]'));
                        const cardInside = row.querySelector(".app-card");
                        if (hasCheckbox || cardInside) {
                            inspectCardNode(cardInside || row, cardIdx++, currentSection);
                        }
                    }
                } else {
                    const directCards = el.querySelectorAll(".app-card");
                    let cardIdx = 0;
                    for (const cardNode of directCards) {
                        inspectCardNode(cardNode, cardIdx++, "none");
                    }
                }

                // Ignore pre-search recent/contacts rows while waiting for search results to load.
                const waitingForSearchTransition = hasInitialHeading && !hasSearchHeading;
                const activeCards = hasSearchHeading
                    ? cards.filter((c) => c.section === "search")
                    : (waitingForSearchTransition ? [] : cards);

                let match = null;
                let hasBlank = false;
                for (const c of activeCards) {
                    if (c.ownerDigits === canonicalTarget && match === null) {
                        match = c;
                    }
                    if (c.isBlank) {
                        hasBlank = true;
                    }
                }

                return {
                    emptyVisible,
                    waitingForSearchTransition,
                    hasSearchHeading,
                    hasInitialHeading,
                    match,
                    hasBlank,
                };
            }""",
            {
                "targetDigits": target_digits,
                "searchHeadingText": selectors.TXT_SEARCH_RESULTS_HEADING,
                "recentHeadingText": selectors.TXT_RECENT_CHATS_HEADING,
                "contactsHeadingText": selectors.TXT_CONTACTS_HEADING,
                "emptyText": selectors.TXT_EMPTY_RESULTS,
                "memberBadge": selectors.TXT_MEMBER_BADGE,
            },
        )

    def _find_matching_card(self, dialog, target_digits: str):
        """Return matching card Locator inside search results (ignoring initial contacts lists)."""
        norm_target = canonical_vn_digits(target_digits)
        state = self._inspect_dialog_state(dialog, norm_target)
        match = state.get("match")
        if match is not None:
            idx = int(match["index"])
            cards = selectors.result_cards(dialog)
            count = cards.count()
            if idx < count:
                candidate = cards.nth(idx)
                phone_loc = selectors.card_phone_text(candidate)
                if phone_loc.count() > 0 and canonical_vn_digits(phone_loc.inner_text()) == norm_target:
                    return candidate
            for i in range(count):
                candidate = cards.nth(i)
                phone_loc = selectors.card_phone_text(candidate)
                if phone_loc.count() > 0 and canonical_vn_digits(phone_loc.inner_text()) == norm_target:
                    return candidate
        return None

    def _has_blank_unknown_card(self, dialog) -> bool:
        """Return True when an active search result card has neither name nor phone."""
        state = self._inspect_dialog_state(dialog, "__no_match__")
        return bool(state.get("hasBlank"))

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
        target_digits = canonical_vn_digits(phone)

        last_keystroke_at = self._type_search_phone(dialog, phone, digits_only(phone), typing_delay_ms)

        empty_first_seen_at: float | None = None
        unknown_first_seen_at: float | None = None
        deadline = last_keystroke_at + timeout_sec
        empty_confirm_sec = empty_confirm_ms / 1000.0

        while time.monotonic() < deadline:
            if not self.is_modal_open():
                raise TammiPageError("Hộp thoại 'Thêm thành viên' bất ngờ bị đóng trong lúc tìm kiếm")

            state = self._inspect_dialog_state(dialog, target_digits)
            match = state.get("match")
            if match is not None:
                display_name = str(match.get("rawSecondary") or "")
                if match.get("isMember"):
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

            if state.get("emptyVisible"):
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
                if state.get("hasBlank"):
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
        target_digits = canonical_vn_digits(phone)
        card = self._find_matching_card(dialog, target_digits)
        if card is None:
            raise TammiPageError(f"Thẻ kết quả của số {phone} biến mất trước khi tick chọn")
        if self._is_card_already_member(card):
            raise TammiPageError(f"Từ chối tick vì {phone} đã là thành viên nhóm")
        if self._is_card_checked(card):
            raise TammiPageError(f"Ô chọn của {phone} đã được tick sẵn; từ chối bỏ chọn")

        before = self.selected_count()
        wrapper = selectors.card_checkbox_wrapper(card)
        if wrapper.count() > 0 and wrapper.is_visible():
            wrapper.scroll_into_view_if_needed()
            wrapper.click()
        else:
            cb_in = selectors.card_checkbox_input(card)
            cb_in.scroll_into_view_if_needed()
            cb_in.check()

        deadline = time.monotonic() + timeout_sec
        while time.monotonic() < deadline:
            current = self.selected_count()
            if current == before + 1:
                return current
            self.page.wait_for_timeout(80)

        raise TammiPageError(
            f"Số lượng đã chọn không tăng thêm 1 sau khi tick {phone} "
            f"(trước={before}, sau={self.selected_count()})"
        )

    def commit_batch(
        self,
        expected_selected: int,
        *,
        close_timeout_sec: float = 15.0,
        count_timeout_sec: float = 1.0,
    ) -> tuple[bool, int, int | None]:
        """Click dialog 'Thêm' and wait for modal close.

        Tammi now sends group invitations requiring recipient confirmation for many
        accounts, so the group's member count often does not increase immediately.
        Confirming that the enabled 'Thêm' button was clicked and the dialog closed
        cleanly is treated as a successful send; member count is read best-effort
        after closing for logging and cross-session comparison.
        """
        dialog = selectors.add_member_dialog(self.page)
        actual_selected = self.selected_count()
        if actual_selected <= 0 or actual_selected != expected_selected:
            raise TammiPageError(
                f"Số lượng đã chọn trước khi bấm Thêm bị lệch: dự kiến={expected_selected}, thực tế={actual_selected}"
            )

        before_count = self.read_member_count()
        add_btn = selectors.dialog_add_button(dialog)
        add_btn.wait_for(state="visible", timeout=5000)
        if add_btn.is_disabled():
            raise TammiPageError("Nút 'Thêm' trong hộp thoại bất ngờ bị vô hiệu hóa")

        add_btn.click()
        dialog.wait_for(state="hidden", timeout=int(close_timeout_sec * 1000))

        # Brief settle read of current member count (informational only; never fails on invite delay).
        if count_timeout_sec > 0:
            self.page.wait_for_timeout(min(500, int(count_timeout_sec * 1000)))
        last_seen: int | None = None
        try:
            last_seen = self.read_member_count()
        except TammiPageError:
            last_seen = None

        return True, before_count, last_seen

    def recover_ui(self, max_attempts: int = 3) -> bool:
        """Reset modal state cleanly by closing any open modal before reopening."""
        if not self.is_logged_in(timeout_ms=2000):
            raise SessionExpiredError("Phiên đăng nhập Tammi đã hết hạn")

        for attempt in range(1, max_attempts + 1):
            try:
                if self.is_modal_open():
                    self.close_modal(timeout_ms=4000)
                self.page.wait_for_timeout(400 * attempt)
                self.open_modal(timeout_ms=6000)
                if self.selected_count() == 0:
                    return True
                logger.warning("Modal mở lại vẫn còn %d người đang chọn; đang thử đóng lại.", self.selected_count())
            except SessionExpiredError:
                raise
            except Exception as exc:  # noqa: BLE001
                logger.warning("Khôi phục giao diện lần %d/%d thất bại: %s", attempt, max_attempts, exc)

        capture_failure_artifacts(self.page, self.logs_dir, "ui_recovery_failed")
        return False
