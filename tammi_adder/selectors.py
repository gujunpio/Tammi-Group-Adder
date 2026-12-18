"""All Playwright locators and literal Vietnamese UI strings for Tammi Web.

Verified against real Tammi Web DOM (Angular + NG-ZORRO) via Milestone 0 probe.
If Tammi changes its UI markup, update only this module.
"""

from __future__ import annotations

import re
from playwright.sync_api import Locator, Page

# Literal Vietnamese UI strings
TXT_CHAT_LIST_HEADING = "Trò chuyện"
TXT_ADD_PEOPLE_TILE = "Thêm người"
TXT_MODAL_TITLE = "Thêm thành viên"
TXT_SEARCH_PLACEHOLDER = "Tìm kiếm tên, số điện thoại"
TXT_SEARCH_RESULTS_HEADING = "Kết quả tìm kiếm"
TXT_RECENT_CHATS_HEADING = "Trò chuyện gần đây"
TXT_CONTACTS_HEADING = "Danh sách liên hệ"
TXT_EMPTY_RESULTS = "Không tìm thấy kết quả"
TXT_MEMBER_BADGE = "Thành viên"
TXT_BTN_ADD = "Thêm"
TXT_BTN_CANCEL = "Hủy"
TXT_BTN_CONFIRM = "Xác nhận"

# Regex patterns
HEADER_MEMBER_COUNT_RE = re.compile(r"(\d[\d.,]*)\s*thành\s*viên", re.IGNORECASE)
PANEL_MEMBER_COUNT_RE = re.compile(r"Thành\s*viên\s*trong\s*nhóm\s*\((\d[\d.,]*)\)", re.IGNORECASE)
SELECTED_COUNT_RE = re.compile(r"Đã\s*chọn\s*\((\d+)\)", re.IGNORECASE)
CONFIRM_CANCEL_MODAL_RE = re.compile(r"hu[yỷ]\s*thêm\s*thành\s*viên", re.IGNORECASE)


def chat_list_heading(page: Page) -> Locator:
    """Chat list heading confirming the user is logged in."""
    return page.locator(".list-chat-left h2", has_text=TXT_CHAT_LIST_HEADING).first


def chat_header(page: Page) -> Locator:
    """Conversation header component."""
    return page.locator("app-chat-header").first


def group_title(page: Page) -> Locator:
    """Group name heading inside the conversation header."""
    return chat_header(page).locator("h2.chat-header-title").first


def header_member_count(page: Page) -> Locator:
    """Header subtitle containing '<N> thành viên'."""
    return chat_header(page).locator("div", has_text=HEADER_MEMBER_COUNT_RE).last


def panel_member_count(page: Page) -> Locator:
    """Right-panel row containing 'Thành viên trong nhóm (N)'."""
    return page.locator("p", has_text=PANEL_MEMBER_COUNT_RE).first


def add_people_tile(page: Page) -> Locator:
    """Right-panel 'Thêm người' clickable icon circle inside the action tile."""
    return page.locator(
        f'div:has(> h6:has-text("{TXT_ADD_PEOPLE_TILE}")) > div.cursor-pointer'
    ).first


def header_info_button(page: Page) -> Locator:
    """Conversation header info toggle button (expands/collapses 'Thông tin chung')."""
    return chat_header(page).locator('button:has(app-icon[name^="info"])').first


def left_chat_item_by_name(page: Page, group_name: str) -> Locator:
    """Left sidebar conversation item matching ``group_name``."""
    return page.locator(".list-chat-left span.owner-name", has_text=group_name).first


def add_member_dialogs(page: Page) -> Locator:
    """All open 'Thêm thành viên' modal dialog containers in DOM order."""
    return page.locator('[role="dialog"]', has_text=TXT_MODAL_TITLE)


def add_member_dialog(page: Page) -> Locator:
    """Topmost 'Thêm thành viên' modal dialog container."""
    return add_member_dialogs(page).last


def search_input(dialog: Locator) -> Locator:
    """Search input inside the 'Thêm thành viên' dialog."""
    return dialog.locator(f'input[placeholder="{TXT_SEARCH_PLACEHOLDER}"]').first


def clear_search_button(dialog: Locator) -> Locator:
    """Suffix clear icon inside the search input."""
    return dialog.locator('app-icon[name="meeting/clear-input-icon"]').first


def selected_counter(dialog: Locator) -> Locator:
    """'Đã chọn (N)' header inside the dialog."""
    return dialog.locator("div", has_text=SELECTED_COUNT_RE).last


def empty_state_heading(dialog: Locator) -> Locator:
    """'Không tìm thấy kết quả' heading inside the dialog."""
    return dialog.locator("h1", has_text=TXT_EMPTY_RESULTS).first


def result_cards(dialog: Locator) -> Locator:
    """Search result card rows inside the dialog."""
    return dialog.locator(
        ".app-virtual-scroll-row:has(.app-card, input[type='checkbox']), "
        ".app-card:not(.app-virtual-scroll-row .app-card)"
    )


def card_phone_text(card: Locator) -> Locator:
    """Phone number element inside a result card."""
    return card.locator("p.owner-name, .owner-name").first


def card_phone_header_row(card: Locator) -> Locator:
    """Flex row holding the phone number and optional 'Thành viên' badge."""
    return card.locator("div:has(> p.owner-name)").first


def card_display_name(card: Locator) -> Locator:
    """Display name span (e.g. '~ ĐỖ THANH NGÂN') inside a result card."""
    return card.locator("span.text-text-secondary").first


def card_checkbox_wrapper(card: Locator) -> Locator:
    """NG-ZORRO checkbox wrapper inside a result card."""
    return card.locator("[nz-checkbox]").first


def card_checkbox_input(card: Locator) -> Locator:
    """Underlying <input type='checkbox'> inside a result card."""
    return card.locator('input[type="checkbox"]').first


def dialog_add_button(dialog: Locator) -> Locator:
    """Primary 'Thêm' button scoped inside the dialog."""
    return dialog.get_by_role("button", name=TXT_BTN_ADD, exact=True)


def dialog_cancel_button(dialog: Locator) -> Locator:
    """'Hủy' button scoped inside the dialog."""
    return dialog.get_by_role("button", name=TXT_BTN_CANCEL, exact=True)


def dialog_close_button(dialog: Locator) -> Locator:
    """Top-right Close button inside the dialog."""
    return dialog.locator('button[aria-label="Close"]').first


def confirm_cancel_dialogs(page: Page) -> Locator:
    """Confirmation dialog 'Bạn muốn huỷ thêm thành viên?' shown when discarding modal edits."""
    return page.locator('[role="dialog"]', has_text=CONFIRM_CANCEL_MODAL_RE)


def dialog_confirm_button(dialog: Locator) -> Locator:
    """'Xác nhận' button inside Tammi's cancel-confirmation modal."""
    return dialog.get_by_role("button", name=TXT_BTN_CONFIRM, exact=True).first
