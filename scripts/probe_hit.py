"""Follow-up Milestone 0 probe to capture a HIT result row, checkbox, badge, and 'Đã chọn (N)'.

Run:
    .\.venv\Scripts\python.exe scripts\probe_hit.py
"""

from __future__ import annotations

import json
import sys
import time
from datetime import datetime
from pathlib import Path

from playwright.sync_api import sync_playwright

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.probe import INSPECT_MODAL_JS, launch_browser
from tammi_adder.config import load_config
from tammi_adder.paths import get_logs_dir, get_profile_dir


def main() -> None:
    config = load_config()
    profile_dir = get_profile_dir()
    logs_dir = get_logs_dir()

    report: dict = {
        "timestamp": datetime.now().isoformat(),
        "url": config.tammi_url,
        "captures": [],
    }

    with sync_playwright() as p:
        ctx, used_channel = launch_browser(p, profile_dir, config.browser_channel)
        report["browser_channel"] = used_channel
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto(config.tammi_url, wait_until="domcontentloaded")

        print("=== Tammi Hit-Row Probe ===")
        print("1) Open your target group in Chrome and click 'Thêm người' to open 'Thêm thành viên'.")
        print("2) Search a phone number that DOES return a result row (e.g. a known member like 0977374629,")
        print("   or a real Tammi user from your list) and wait until the result row appears.")
        input("Press ENTER here when a result row ('Kết quả tìm kiếm') is visible in Chrome...")

        report["captures"].append({"label": "result_row_visible", "modal": page.evaluate(INSPECT_MODAL_JS)})
        print("[probe_hit] Captured result row state.")

        input(
            "\n3) Now if the checkbox is enabled, tick ONE checkbox (or search a non-member and tick them)\n"
            "   so 'Đã chọn (1)' and the enabled 'Thêm' button are visible (or press ENTER if none): "
        )
        report["captures"].append({"label": "after_tick", "modal": page.evaluate(INSPECT_MODAL_JS)})
        print("[probe_hit] Captured selected state.")

        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        out_path = logs_dir / f"probe_hit_{ts}.json"
        out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"\n=== Saved hit-row report to:\n{out_path}\n===")
        input("Press ENTER to close browser...")
        ctx.close()


if __name__ == "__main__":
    main()
