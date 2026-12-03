"""Milestone 0 DOM discovery helper for Tammi (https://tammi.vn/chat).

Launches installed Google Chrome (or Edge fallback) with the dedicated persistent
profile, lets the operator log in, open a group, and open the "Thêm thành viên"
modal, then inspects candidate locators and verifies Playwright typing/clearing.
"""

from __future__ import annotations

import json
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from playwright.sync_api import BrowserContext, Page, sync_playwright

# Ensure repository root is importable when invoked as `python scripts/probe.py`.
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tammi_adder.config import load_config
from tammi_adder.paths import get_logs_dir, get_profile_dir

INSPECT_ELEMENTS_JS = r"""
(queries) => {
  const describe = (el) => {
    if (!el) return null;
    const rect = el.getBoundingClientRect();
    const attrs = {};
    for (const attr of el.attributes || []) {
      attrs[attr.name] = attr.value;
    }
    return {
      tag: el.tagName.toLowerCase(),
      role: el.getAttribute("role"),
      ariaLabel: el.getAttribute("aria-label"),
      ariaDisabled: el.getAttribute("aria-disabled"),
      ariaChecked: el.getAttribute("aria-checked"),
      type: el.getAttribute("type"),
      placeholder: el.getAttribute("placeholder"),
      disabled: Boolean(el.disabled),
      checked: Boolean(el.checked),
      id: el.id || null,
      classes: typeof el.className === "string" ? el.className : null,
      text: (el.innerText || el.textContent || "").trim().slice(0, 200),
      attrs,
      rect: {
        x: Math.round(rect.x),
        y: Math.round(rect.y),
        w: Math.round(rect.width),
        h: Math.round(rect.height),
      },
      outerHTML: el.outerHTML ? el.outerHTML.slice(0, 800) : "",
    };
  };

  const results = {};
  for (const text of queries) {
    const matches = [];
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_ELEMENT);
    let node;
    while ((node = walker.nextNode())) {
      const ownText = (node.innerText || "").trim();
      const placeholder = node.getAttribute("placeholder") || "";
      const aria = node.getAttribute("aria-label") || "";
      if (
        ownText.includes(text) ||
        placeholder.includes(text) ||
        aria.includes(text)
      ) {
        // Prefer leaf-ish or moderately sized nodes to keep output readable.
        if ((node.outerHTML || "").length <= 3000) {
          matches.push({
            element: describe(node),
            parent: describe(node.parentElement),
          });
        }
      }
    }
    results[text] = matches.slice(0, 12);
  }
  return results;
}
"""

INSPECT_MODAL_JS = r"""
() => {
  const describe = (el) => {
    if (!el) return null;
    const attrs = {};
    for (const attr of el.attributes || []) {
      attrs[attr.name] = attr.value;
    }
    return {
      tag: el.tagName.toLowerCase(),
      role: el.getAttribute("role"),
      ariaLabel: el.getAttribute("aria-label"),
      ariaDisabled: el.getAttribute("aria-disabled"),
      ariaChecked: el.getAttribute("aria-checked"),
      type: el.getAttribute("type"),
      placeholder: el.getAttribute("placeholder"),
      disabled: Boolean(el.disabled),
      checked: Boolean(el.checked),
      value: el.value !== undefined ? String(el.value) : null,
      text: (el.innerText || el.textContent || "").trim().slice(0, 200),
      attrs,
    };
  };

  const dialogs = Array.from(document.querySelectorAll('[role="dialog"], [aria-modal="true"]'));
  let root = dialogs.find((d) => (d.innerText || "").includes("Thêm thành viên")) || dialogs[0] || null;
  if (!root) {
    // Fallback: locate heading/title containing "Thêm thành viên" and walk up a few levels.
    const all = Array.from(document.querySelectorAll("*"));
    const titleEl = all.find((el) => (el.innerText || "").trim() === "Thêm thành viên");
    if (titleEl) {
      root = titleEl.closest('[role="dialog"]') || titleEl.parentElement?.parentElement?.parentElement || titleEl.parentElement;
    }
  }
  if (!root) {
    return { found: false };
  }
  const inputs = Array.from(root.querySelectorAll("input, textarea, [contenteditable='true']")).map(describe);
  const buttons = Array.from(root.querySelectorAll("button, [role='button']")).map(describe);
  const checkboxes = Array.from(root.querySelectorAll("input[type='checkbox'], [role='checkbox']")).map(describe);
  return {
    found: true,
    root: describe(root),
    inputs,
    buttons,
    checkboxes,
    innerHTML: root.innerHTML.slice(0, 25000),
  };
}
"""


def launch_browser(playwright_instance: Any, profile_dir: Path, preferred_channel: str) -> tuple[BrowserContext, str]:
    """Launch Chrome (or fallback to Edge) with the dedicated persistent profile."""
    channels = [preferred_channel]
    if "msedge" not in channels:
        channels.append("msedge")
    last_exc: Exception | None = None
    for channel in channels:
        try:
            ctx = playwright_instance.chromium.launch_persistent_context(
                user_data_dir=str(profile_dir),
                channel=channel,
                headless=False,
                viewport=None,
            )
            return ctx, channel
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            print(f"[probe] Could not launch channel={channel!r}: {exc}")
    raise RuntimeError(f"Failed to launch Chrome or Edge: {last_exc}")


def save_report(report: dict[str, Any], logs_dir: Path) -> Path:
    """Write the JSON inspection report into logs/."""
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = logs_dir / f"probe_report_{ts}.json"
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return out_path


def find_search_input_in_page(page: Page):
    """Best-effort locator for the search input inside the open modal."""
    dialog = page.locator('[role="dialog"]').filter(has_text="Thêm thành viên").first
    if dialog.count() > 0:
        inp = dialog.locator("input:not([type='checkbox']), textarea").first
        if inp.count() > 0:
            return inp
    return page.locator("input:not([type='checkbox'])").last


def main() -> None:
    config = load_config()
    profile_dir = get_profile_dir()
    logs_dir = get_logs_dir()

    print("=== Tammi DOM Probe (Milestone 0) ===")
    print(f"Profile dir : {profile_dir}")
    print(f"Target URL  : {config.tammi_url}")
    print()

    report: dict[str, Any] = {
        "timestamp": datetime.now().isoformat(),
        "url": config.tammi_url,
        "steps": {},
    }

    with sync_playwright() as p:
        ctx, used_channel = launch_browser(p, profile_dir, config.browser_channel)
        report["browser_channel"] = used_channel
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto(config.tammi_url, wait_until="domcontentloaded")

        print(f"Browser launched ({used_channel}).")
        print("1) Log in to Tammi in the browser window (if not already logged in).")
        print("2) Open a target group chat so the right panel ('Thông tin chung') is visible.")
        input("Press ENTER here when the group page is open...")

        report["steps"]["group_page"] = {
            "url": page.url,
            "title": page.title(),
            "queries": page.evaluate(
                INSPECT_ELEMENTS_JS,
                [
                    "Trò chuyện",
                    "Thông tin chung",
                    "Thêm người",
                    "Thành viên trong nhóm",
                    "thành viên",
                ],
            ),
        }
        print("[probe] Captured group page DOM.")

        print("\n3) Now click 'Thêm người' in Tammi so the 'Thêm thành viên' modal is open.")
        input("Press ENTER here when the modal is open...")

        report["steps"]["modal_empty"] = page.evaluate(INSPECT_MODAL_JS)
        print(f"[probe] Captured empty modal (found={report['steps']['modal_empty'].get('found')}).")

        test_phone = input(
            f"\n4) Enter a phone number to test typing via Playwright "
            f"(default canary {config.canary_phone}): "
        ).strip() or config.canary_phone

        search_input = find_search_input_in_page(page)
        print(f"[probe] Typing {test_phone!r} with press_sequentially(delay=60ms)...")
        search_input.click()
        search_input.press_sequentially(test_phone, delay=60)
        time.sleep(2.5)

        report["steps"]["after_search_hit_or_member"] = {
            "queried_phone": test_phone,
            "modal": page.evaluate(INSPECT_MODAL_JS),
            "queries": page.evaluate(
                INSPECT_ELEMENTS_JS,
                ["Kết quả tìm kiếm", "Thành viên", "Không tìm thấy kết quả", "Đã chọn", test_phone[:4]],
            ),
        }
        print("[probe] Captured search result state.")

        ans_tick = input(
            "\n5) If the searched number has an enabled checkbox, tick ONE checkbox manually in the browser "
            "(or press ENTER to skip) to capture 'Đã chọn (N)' and enabled 'Thêm' button: "
        )
        _ = ans_tick
        report["steps"]["after_selection"] = {
            "modal": page.evaluate(INSPECT_MODAL_JS),
            "queries": page.evaluate(INSPECT_ELEMENTS_JS, ["Đã chọn", "Thêm"]),
        }

        print("\n6) Testing clear of search input via Playwright (Ctrl+A + Backspace)...")
        search_input.click()
        search_input.press("Control+A")
        search_input.press("Backspace")
        time.sleep(1.0)
        val_after_clear = search_input.input_value() if search_input.count() > 0 else None
        print(f"[probe] Input value after Ctrl+A + Backspace: {val_after_clear!r}")

        miss_phone = input(
            "\n7) Enter a non-existent phone number to capture 'Không tìm thấy kết quả' "
            "(default 0900000001, or 'skip'): "
        ).strip()
        if miss_phone.lower() != "skip":
            miss_phone = miss_phone or "0900000001"
            search_input.click()
            search_input.press_sequentially(miss_phone, delay=60)
            time.sleep(2.5)
            report["steps"]["after_search_empty"] = {
                "queried_phone": miss_phone,
                "value_after_clear_before_miss": val_after_clear,
                "modal": page.evaluate(INSPECT_MODAL_JS),
                "queries": page.evaluate(
                    INSPECT_ELEMENTS_JS,
                    ["Không tìm thấy kết quả", "Kết quả tìm kiếm"],
                ),
            }
            print("[probe] Captured empty-result state.")

        out_path = save_report(report, logs_dir)
        print(f"\n=== Probe complete! Report saved to:\n{out_path}\n===")
        input("Press ENTER to close the probe browser...")
        ctx.close()


if __name__ == "__main__":
    main()
