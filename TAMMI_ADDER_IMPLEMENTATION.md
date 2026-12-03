# Tammi Group Adder — Implementation Guide for AI Coding Agent

> Audience: an AI coding agent (and the human reviewing its work).
> Goal: build a small Windows desktop tool that automates adding phone numbers from an Excel file to a Viettel Tammi group chat (https://tammi.vn/chat), with a simple GUI and automatic detection of silent rate-limiting.
> Language policy: **code, comments, identifiers, logs, docs = English. End-user UI text = Vietnamese** (centralised in one strings file).

---

## 0. How to use this document

- Treat sections marked **MUST / MUST NOT** as hard requirements. "SHOULD" = default unless there is a good reason.
- **Do not guess DOM selectors.** Tammi's markup is not documented here. Build a probe script first (Milestone 0), inspect the real page with Playwright, and if you cannot determine something, ask the user for an HTML snippet or screenshot. All selectors live in ONE file (section 9).
- Build in the milestone order in section 15. Pure-logic modules (phones, detector, store) MUST have unit tests before the browser layer is written.
- Keep the tool small and boring: no cleverness, no unnecessary dependencies.

---

## 1. Product summary

**Users:** non-technical team members on Windows 10/11, each with their own Tammi account and own machine. Installation MUST be trivial.

**Core task (repeated thousands of times):**
1. Open a Tammi group → right panel → **"Thêm người"** → modal **"Thêm thành viên"**.
2. Type a phone number into the search box.
3. If a result row appears and the person is not yet a member → tick the checkbox.
4. After ticking several people → click **"Thêm"** to add them in one batch.
5. Repeat with the next numbers.

**Input:** an Excel file with thousands of phone numbers (see section 8 for the real file structure).
**Output:** a results Excel file + persistent progress so the tool can resume.

**Key problem:** Tammi silently rate-limits search. There is **no error message**. Symptom: after roughly 50 lookups, searches return "no result" even for real accounts; about 1 hour later it works again. The tool must detect this and pause (section 6).

**Non-goals:** reverse-engineering Tammi's private API; storing passwords; sending chat messages; bypassing Tammi's limits or detection; multi-account rotation.

---

## 2. Observed Tammi UI behaviour (confirmed from screenshots/user)

UI language is Vietnamese. Strings below are literal.

| Situation | What the UI shows | Tool status |
|---|---|---|
| Group page | Header shows group name and member count text like `599 thành viên`. Right panel "Thông tin chung" has buttons incl. **"Thêm người"** and a row `Thành viên trong nhóm (599)`. | — |
| Modal open | Dialog titled **"Thêm thành viên"**, a search input, buttons **"Hủy"** and **"Thêm"** (disabled until something is selected), close "X". | — |
| Number has no account (or cannot be found) | Illustration + text **"Không tìm thấy kết quả"**. "Thêm" stays disabled if nothing selected. | `NO_ACCOUNT` |
| Number has an account, not in group | Section **"Kết quả tìm kiếm"** with one row: phone formatted like `0336 689 440` (spaces), display name like `~ trịnh thị sinh`, and an enabled checkbox. | tickable |
| Number already a member | Row is shown with a small **"Thành viên"** badge next to the phone; **the checkbox cannot be ticked (disabled).** | `ALREADY_MEMBER` |
| After ticking | A section **"Đã chọn (N)"** appears with round avatars (each with an "x" to deselect). **Selections persist when the search text is changed.** | selection count = N |
| Batch added | Modal closes. Chat shows a system line like `Bạn đã thêm A, B, C vào nhóm`. Header member count and panel count increase **by exactly the number of people added** (confirmed by user: e.g. 599 → 603 after 4). | `ADDED` |
| Group limit | **None.** Do not implement a max-members check. | — |
| Rate-limited | **No visible message.** Search just returns "Không tìm thấy kết quả" for numbers that do have accounts. Recovers after about 1 hour. | see section 6 |

Important: a rate-limited search looks **identical** to a genuinely non-existent account. A single lookup cannot tell them apart; that is why section 6 uses a canary number.

---

## 3. Technology decisions (fixed)

- **Python 3.11+**.
- **Playwright for Python, sync API**, driving the user's installed **Google Chrome** (`channel="chrome"`). Fallback to Microsoft Edge (`channel="msedge"`) if Chrome is not found. Do NOT download Playwright's bundled Chromium.
- Browser launched with `launch_persistent_context(user_data_dir=<own profile dir>, channel=..., headless=False)`.
  - Profile dir: `%LOCALAPPDATA%\TammiAdder\profile`. **MUST NOT** use the user's real Chrome profile.
  - The user logs in to Tammi manually once in this window (QR/OTP); the session persists. The tool MUST NOT read, ask for, or store credentials.
- **GUI: Tkinter** (stdlib; optionally `customtkinter` if it stays simple). GUI runs on the main thread.
- **Threading:** Playwright sync objects MUST be created and used in a single worker thread. GUI ↔ worker communication ONLY via two `queue.Queue`s (commands GUI→worker, events worker→GUI). The GUI never calls Playwright.
- **Excel in:** `openpyxl` (read-only mode) or `pandas`. **Excel out:** `openpyxl`.
- **State:** SQLite (`sqlite3` stdlib), one DB file per job.
- **Packaging:** PyInstaller `--onedir` (section 12).
- Dependencies (keep minimal): `playwright`, `openpyxl`, `pytest`, `pyinstaller` (dev). Optional: `customtkinter`.

---

## 4. Repository layout

```
tammi_adder/
  app.py                 # entry point: creates GUI + worker, wires queues
  gui.py                 # Tkinter window (no Playwright imports)
  strings_vi.py          # ALL Vietnamese UI strings
  worker.py              # worker thread: owns Playwright, runs the state machine
  tammi_page.py          # page driver: all DOM interaction (uses selectors.py)
  selectors.py           # ALL locators / literal UI strings used to find elements
  detector.py            # pure logic: hit-rate window, miss streak, throttle decision
  phones.py              # pure logic: parsing, normalisation, validation, dedupe
  excel_io.py            # read input workbook, write results workbook
  store.py               # SQLite persistence (jobs, phones, events)
  config.py              # defaults, presets, load/save settings.json
  events.py              # dataclasses for GUI<->worker messages
  paths.py               # %LOCALAPPDATA% paths, log dir, screenshots dir
  logging_setup.py
tests/
  test_phones.py
  test_detector.py
  test_store.py
  test_excel_io.py
  mock_tammi/            # local fake Tammi modal (HTML+JS) for integration tests
  test_integration_mock.py
scripts/
  probe.py               # Milestone 0 DOM discovery helper
build.bat
requirements.txt
README_USER_vi.md        # 1-page Vietnamese user guide
```

---

## 5. Application flow and worker state machine

### 5.1 GUI wizard (Vietnamese labels via `strings_vi.py`)

1. **Step 1 – Open Tammi:** button launches Chrome (persistent profile) at `https://tammi.vn/chat`. Worker considers the user logged in when the chat list ("Trò chuyện") is visible. Show status "Đã đăng nhập" / "Chưa đăng nhập".
2. **Step 2 – Choose Excel:** file dialog → choose **sheet** (dropdown) → auto-detect the phone column by header (`SĐT`, case/diacritic-insensitive; fallback: let the user pick). Show counts: total rows, valid unique numbers, invalid, duplicates, multi-number cells split. Show **"Start from row"** (integer, default = row after the last non-empty cell in the "Đã quét" column if present, else first data row).
3. **Step 3 – Confirm group:** the user opens the target group in Chrome and presses "Xác nhận nhóm". Worker reads group name + member count from the header and displays them for the user to verify.
4. **Controls:** **Bắt đầu / Tạm dừng / Tiếp tục / Dừng**.
5. **Dashboard:** processed/total; Added; Already member; No account; Rechecking; Errors; **rolling hit rate (last N lookups)**; lookups since last rate-limit event; current state; countdown timer when paused; **per-block-of-50 stats** (e.g. "Block 7: 14/50 found") because the team tracks results that way by hand; last ~100 log lines; buttons **Open results file**, **Open logs folder**.
6. **Warning banner** (inside the window only, no sound, no Telegram/Zalo): red for throttled/error pause, amber for "low hit rate but search works". Optionally flash the taskbar icon.
7. **Settings tab:** presets *An toàn / Cân bằng / Nhanh* plus an "Advanced" collapsible section for every config value (section 7). Canary phone field with a **"Test canary"** button.

### 5.2 States

```
IDLE → LOGGED_IN → READY → RUNNING ⇄ PAUSED_USER
                              │
                              ├→ PAUSED_THROTTLED → (cooldown elapsed + canary OK) → RUNNING
                              ├→ PAUSED_ERROR     (unrecoverable UI/verification error; user must press Resume)
                              └→ DONE
```

- **Pause** is cooperative: finish the current lookup, flush/close cleanly, then stop. Resume continues exactly there.
- **Stop** = pause + close modal + mark job idle (progress is kept).

### 5.3 Main loop (RUNNING)

```
ensure_canary_ok_once_at_start()
while pending numbers exist and state == RUNNING:
    ensure modal "Thêm thành viên" is open (open via "Thêm người" if not)
    phone = next phone (RECHECK first, then PENDING by source order)
    result = lookup(phone)                       # section 5.4
    record result in DB + detector
    if detector says "suspect": run canary check  # section 6
    if selected_count >= add_batch_size or no pending left:
        commit_batch()                           # section 5.5
        sleep random batch_rest_sec
    sleep random lookup_delay_sec
    enforce daily cap / proactive quota if enabled
```

### 5.4 `lookup(phone)` — must avoid stale reads

1. Clear the search box (use the clear control or select-all + delete).
2. Type the number with small per-key delay (e.g. 40–120 ms) so real input events fire. Do not paste instantly.
3. Wait up to `lookup_timeout_sec` (default 8) for ONE of:
   - **HIT:** a result row whose digits (all non-digits stripped) equal the queried phone. **Compare digits** — the UI shows `0336 689 440` with spaces. This guards against reading the previous lookup's row.
   - **EMPTY:** the text **"Không tìm thấy kết quả"** is visible AND has stayed visible, unchanged, for `empty_confirm_ms` (default 1200 ms) after the last keystroke. This guards against reading the empty state before results have loaded.
4. On HIT:
   - If the row has the **"Thành viên"** badge OR its checkbox is **disabled** → `ALREADY_MEMBER` (counts as a *hit* for the detector). Never click it.
   - Else tick the checkbox, then verify the **"Đã chọn (N)"** counter increased by exactly 1; store `SELECTED` and the display name (strip the leading `~ `).
5. On EMPTY → `NO_ACCOUNT_UNCONFIRMED` (becomes `NO_ACCOUNT` once the detector/canary confirms search is healthy, else `RECHECK`; see section 6).
6. On timeout (neither state) → retry the lookup once; still failing → `ERROR` for that number and go through UI recovery (5.6).

### 5.5 `commit_batch()` — add and verify

1. Read member count **before** (header text `N thành viên` and/or panel `Thành viên trong nhóm (N)`; parse digits; both should agree).
2. Read `Đã chọn (K)`.
3. Click the dialog's **"Thêm"** button (NOT the right-panel "Thêm người", and NOT "Thêm vào Yêu thích").
4. Wait for the modal to close (timeout 15 s).
5. Poll the member count up to ~10 s. **Expected: after = before + K** (confirmed behaviour).
6. If it matches → mark those K numbers `ADDED`. If not → mark them `UNVERIFIED`, take a screenshot, go to `PAUSED_ERROR`. **Never auto-retry the add.** On resume, `UNVERIFIED` numbers are re-looked-up: a person who was in fact added will show as "Thành viên" (`ALREADY_MEMBER`), which reconciles state safely.
7. Re-open the modal for the next batch.

### 5.6 UI recovery

If the modal disappears or an unexpected dialog/popup appears: press `Escape`, re-open the modal, retry (max 3 attempts, with backoff). If the Tammi session shows a login screen → `PAUSED_ERROR` with message "Session expired, please log in again" (no auto-login). After 3 failed recoveries → `PAUSED_ERROR`, screenshot + save page HTML snippet to `logs/`.

On app crash/restart: numbers in `SELECTED` that were never committed revert to `PENDING` (the modal's selection is gone with a fresh modal).

---

## 6. Rate-limit detection (most important module)

### 6.1 Definitions

- **hit** = a result row was shown for the lookup (including `ALREADY_MEMBER`). **miss** = "Không tìm thấy kết quả".
- Real-world baseline from the team's manual notes: about **17%–40%** of numbers give results (typical 25–30%, e.g. `15/50`, `10/50`, `20/50`, `14/50`, `39/100`, `14/83`).

### 6.2 Canary number

A **canary** is a phone number that is guaranteed to have a Tammi account (default: the user's already-added test account `0977374629`, which shows the "Thành viên" badge — searching it must always produce a result row). Searching the canary tells us whether search itself is currently working.

- Canary lookups are **not** counted in hit-rate statistics and are **not** added to any group.
- Run a canary test: (a) once at app start / on pressing Start, (b) whenever the suspicion rule fires, (c) periodically while in cooldown.
- If the canary fails at app start, show an amber warning: "Canary may be wrong, or search is currently limited" and do NOT start bulk lookups until the user either fixes the canary or confirms.

### 6.3 Suspicion rule (pure logic in `detector.py`)

Maintain a sliding window of the last `window_size` lookup outcomes (hit/miss) and a consecutive-miss counter. Fire "suspect" when:

```
miss_streak >= miss_streak_trigger          # default 20
OR (len(window) == window_size AND hit_rate(window) < min_hit_rate)   # defaults 30 / 0.10
```

### 6.4 Decision

Run the canary (retry once after ~5 s if it fails):

- **Canary hit** → search is healthy; the list is simply low-yield. Confirm the recent misses as `NO_ACCOUNT`, reset the miss streak, show an **amber** notice ("Low hit rate – search still works"), continue.
- **Canary miss** → **rate-limited**. Transition to `PAUSED_THROTTLED`:
  1. Best effort: if there are `SELECTED` numbers, try `commit_batch()` first (verify as usual), then close the modal.
  2. Mark as **`RECHECK`** every number that was recorded as a miss since the last confirmed-healthy point (last canary success, or last hit). These may be false negatives. They are re-looked-up first after recovery.
  3. Show a **red banner** in the window: "Possible search limit detected. Pausing for N minutes." with a live countdown. (Vietnamese text in `strings_vi.py`.)
  4. Log the number of lookups performed since the previous throttle event (`lookups_since_last_throttle`) — this is how the team learns the real limit.
- **Recovery:** after `cooldown_minutes` (default 60), if `auto_resume` is on, run the canary every `recovery_check_minutes` (default 10) until it passes, then resume automatically (RECHECK numbers first). If `auto_resume` is off, enable a **"Thử lại"** button instead.

### 6.4b Secondary signal

If `commit_batch()` verification fails (member count did not increase as expected), treat it as an error pause (5.5), not as throttling.

### 6.5 Optional proactive quota (default OFF)

`proactive_quota: {enabled, max_lookups, per_minutes}` — when enabled, pause **before** hitting the limit (e.g. 40 lookups per 60 minutes). Also support `daily_cap_lookups`. These exist so the team can pace conservatively once the true limit is known from the logs.

---

## 7. Configuration (`config.py`, persisted to `%LOCALAPPDATA%\TammiAdder\settings.json`)

```yaml
browser_channel: chrome            # fallback: msedge
tammi_url: https://tammi.vn/chat

lookup_delay_sec: [2.0, 4.5]       # random uniform between lookups
typing_delay_ms: [40, 120]         # per key
empty_confirm_ms: 1200
lookup_timeout_sec: 8
add_batch_size: 10                 # ticked people before clicking "Thêm"
batch_rest_sec: [20, 60]

window_size: 30
min_hit_rate: 0.10
miss_streak_trigger: 20
cooldown_minutes: 60
recovery_check_minutes: 10
auto_resume: true
canary_phone: "0977374629"

proactive_quota: {enabled: false, max_lookups: 40, per_minutes: 60}
daily_cap_lookups: 800
```

**Presets** (override the pacing values only):

| Preset | lookup_delay_sec | add_batch_size | batch_rest_sec | daily_cap_lookups |
|---|---|---|---|---|
| An toàn | [3.5, 7.0] | 8 | [40, 120] | 400 |
| Cân bằng (default) | [2.0, 4.5] | 10 | [20, 60] | 800 |
| Nhanh | [1.2, 2.5] | 15 | [10, 30] | 1500 |

All numbers are tunable because Tammi publishes no limits. Start conservative.

---

## 8. Input data rules (based on the real workbook)

The team's real file has **two sheets**, ~1,500 and ~1,450 rows. Columns: `STT`, `SĐT`, `Thời gian chia data` (date the data was assigned), `Đã quét` (manual progress notes). **The `Đã quét` column is in a different position on each sheet** → always locate columns by header text, never by index.

### 8.1 Reading

- Let the user choose the sheet. Read the phone column **as text** (never as numbers — Excel drops leading zeros).
- Keep for each row: source sheet, source row number, STT, phone raw, assigned date.
- **Do not modify the user's workbook.** Write results to a separate file.

### 8.2 Normalisation (`phones.py`, pure + unit-tested)

For each raw cell: split on `,` `;` `/` whitespace/newlines → **one cell may contain several numbers** (real example: `0352510866,0352410866`, ~19 such cells). For each token:

1. Strip everything except digits (and a leading `+`).
2. `+84xxxxxxxxx` / `84xxxxxxxxx` (11 digits starting with 84) → `0` + remaining 9 digits.
3. 9 digits **not** starting with `0` (leading zero lost by Excel, e.g. `348279972`) → prepend `0`.
4. 10 digits starting with `0` → valid.
5. Anything else (e.g. `038483593` = 9 digits starting with 0, a digit is missing) → status `INVALID`, never looked up, still written to the results file.

### 8.3 Duplicates

Dedupe across the selected sheet (the real data has dozens of duplicates; sheets also overlap a little). Keep the first occurrence; record later occurrences as `DUPLICATE` rows in the results file with a pointer to the first.

### 8.4 "Start from row"

The `Đã quét` column holds manual notes at the end of each block (e.g. at STT 50, 100, … like `15/50` = 15 found out of 50). Detect the last row with a non-empty value in that column and suggest starting at the next row; the user can override. Numbers above the start row are simply skipped (not marked).

### 8.5 Results workbook

`Results_<inputname>_<sheet>_<YYYYMMDD_HHMM>.xlsx` with columns: source sheet, source row, STT, phone (text), assigned date, status (Vietnamese label + code), display name, timestamp, note. Rewrite/refresh periodically (every ~50 numbers) and on pause/stop/done. If the file is open in Excel and locked, write to a `_2` suffixed file and warn in the log.

---

## 9. Selector strategy (`selectors.py`)

- **All** locators and literal UI strings live in this one module so a Tammi UI change is a one-file fix.
- Prefer, in order: role + accessible name, visible text, label/placeholder, stable attributes. **Never** use pixel coordinates or generated CSS class names (hashed classes will break).
- Literal strings to anchor on (Vietnamese): `Thêm người`, `Thêm thành viên`, `Kết quả tìm kiếm`, `Không tìm thấy kết quả`, `Thành viên` (badge), `Đã chọn (`, dialog buttons `Hủy` / `Thêm`, header regex `(\d[\d.,]*)\s*thành viên`, panel regex `Thành viên trong nhóm \((\d+)\)`.
- Scope the "Thêm" button locator **inside the dialog** — there are other elements containing "Thêm" (`Thêm người`, `Thêm vào Yêu thích`, `Thêm mô tả nhóm`).
- The layout shifts when the "Đã chọn" avatar area appears; locators must not depend on position.
- Every page-driver function MUST wait for state via Playwright auto-waiting/`expect`-style polling, not fixed `sleep`s (except the intentional human-like delays).
- On any failure: save a screenshot and the dialog's `inner_html` to `%LOCALAPPDATA%\TammiAdder\logs\`.

---

## 10. Persistence (`store.py`)

SQLite, WAL mode. Every status change is committed immediately (crash-safe resume).

```sql
jobs(id, created_at, input_path, sheet, group_name, start_row, config_json)
phones(job_id, phone, source_sheet, source_row, stt, assigned_date,
       status, display_name, attempts, updated_at, note,
       PRIMARY KEY(job_id, phone))
events(id, job_id, ts, level, kind, message)          -- throttle events, errors, pauses
throttle_events(id, job_id, ts, lookups_since_prev, canary_ok_after_minutes)
```

Status values: `PENDING, SELECTED, ADDED, NO_ACCOUNT, NO_ACCOUNT_UNCONFIRMED, ALREADY_MEMBER, RECHECK, INVALID, DUPLICATE, ERROR, UNVERIFIED`.

Idempotency rule: never mark `ADDED` without the member-count verification (5.5). Re-running the same Excel on the same job must not re-process finished numbers.

---

## 11. Logging, errors, observability

- Rotating file log in `%LOCALAPPDATA%\TammiAdder\logs\`, mirrored (last ~100 lines) in the GUI. Log level INFO by default; no personal data beyond phone numbers already in the job.
- Every state transition and every detector decision is logged with the numbers that triggered it.
- Errors shown to the user are short Vietnamese sentences with a suggested action; technical detail goes to the log.

---

## 12. Packaging and installation (must be trivial for non-technical users)

- Build with **PyInstaller `--onedir`** (use `--collect-all playwright` if required) via `build.bat`. Output: `TammiAdder\TammiAdder.exe` + support files, distributed as **one zip**: unzip anywhere → double-click `TammiAdder.exe`.
- **No Python install, no browser download.** Requires Google Chrome (Edge as fallback; show a clear Vietnamese message if neither is found).
- All user data under `%LOCALAPPDATA%\TammiAdder` (profile, settings, DBs, logs) — separate from the program folder so updating = replace the program folder.
- Show the app version in the window title. Optionally add a "check for update" that only opens a URL from a config value.
- Expect Windows SmartScreen to warn about the unsigned exe on first run; document "More info → Run anyway" in `README_USER_vi.md` (one page, with screenshots placeholders). Do not attempt to evade AV/SmartScreen.
- Only one instance at a time (file lock) because the Chrome profile cannot be shared.

---

## 13. Testing

1. **Unit tests (pytest), no browser:** `phones.py` (all cases in 8.2 incl. `0352510866,0352410866`, `348279972`, `038483593`, `+84…`, `84…`, whitespace/dots), `detector.py` (streak and window rules, canary pass/fail decisions, RECHECK marking boundaries, hit-rate edge cases), `store.py` (resume, SELECTED→PENDING on restart), `excel_io.py` (header detection when "Đã quét" is column D vs E, text-typed phones, start-row suggestion).
2. **Mock Tammi:** `tests/mock_tammi/` — a static HTML+JS page imitating the modal: search by phone (digit-insensitive display with spaces), result row, "Thành viên" badge + disabled checkbox, "Không tìm thấy kết quả", "Đã chọn (N)" with persistent selection, "Thêm" that closes the modal and bumps a header counter and appends a system line. Add a **configurable throttle mode** (e.g. after N lookups, return "no result" for everything for T seconds) and a **delayed-results mode** (results load after random 200–1500 ms) to prove the stale-read and empty-confirm logic. Run Playwright against it in `test_integration_mock.py`.
3. **Manual real-site smoke test** (human-run, small): 5–10 numbers including one known member, one non-existent number, one fresh account.

---

## 14. Acceptance criteria

1. Login persists across app restarts; the tool never handles credentials.
2. Real workbook loads: correct sheet/column detection on both sheets; multi-number cells split; invalid/9-digit numbers handled per 8.2; duplicates removed; "start from row" suggested correctly.
3. Lookup classification is correct for: account exists, no account, already member (badge/disabled checkbox).
4. Stale-result protection works under the mock's delayed-results mode (no false misses, no wrong-number ticks).
5. Batch add: after "Thêm", member count increases by exactly the number selected; only then `ADDED`. A forced mismatch ends in `PAUSED_ERROR` with `UNVERIFIED` numbers and no re-add.
6. Killing the app mid-run and restarting resumes correctly without reprocessing finished numbers.
7. Throttle mock: canary fails → state `PAUSED_THROTTLED`, red banner with countdown, correct numbers marked `RECHECK`, auto-resume after cooldown when canary passes, RECHECK numbers processed first.
8. Low-yield mock (canary OK, few hits): no pause, amber notice only.
9. Pause/Resume/Stop buttons behave as in 5.2 and never leave a half-ticked, uncommitted modal in an inconsistent DB state.
10. Runs from the zip on a clean Windows 10/11 machine with only Chrome installed.
11. On any UI failure a screenshot + HTML snippet is written to `logs/` and the GUI stays responsive.

---

## 15. Milestones (build in this order)

- **M0 – Probe (`scripts/probe.py`):** launch Chrome with the persistent profile, let the human log in and open the group and modal, then print candidate locators for: "Thêm người" button, modal, search input, result row, phone text, name text, member badge, checkbox (and its disabled state), "Đã chọn (N)", dialog "Thêm" button, header member count, panel member count. **Report findings to the human before continuing.** Verify: typing into the search input via Playwright triggers results (real key events), and clearing works.
- **M1 – Pure logic + tests:** `phones.py`, `detector.py`, `store.py`, `excel_io.py`, `config.py`.
- **M2 – Mock Tammi + test harness.**
- **M3 – `tammi_page.py` + `selectors.py`:** page driver with `open_modal`, `lookup`, `tick_current`, `selected_count`, `commit_batch`, `read_member_count`, `recover_ui`. Pass integration tests on the mock.
- **M4 – `worker.py` state machine:** pacing, canary, throttle pause/resume, batch verify, error pause.
- **M5 – `gui.py`:** wizard, dashboard, banners, settings, thread-safe queue polling via `root.after`.
- **M6 – Real-site smoke test with the human, then tune selectors/pacing.**
- **M7 – Packaging (`build.bat`) + `README_USER_vi.md`.**

---

## 16. Constraints and cautions for the agent

- MUST NOT hard-code or log credentials; MUST NOT touch the user's real Chrome profile.
- MUST NOT modify the user's source Excel file.
- MUST NOT retry the "Thêm" action automatically after an unverified result.
- MUST NOT implement evasion of Tammi's limits or bot detection; the design goal is conservative, human-paced operation plus honest detection of the limit.
- Keep all timing/threshold values configurable; never bury magic numbers in logic.
- Keep Playwright calls inside the single worker thread; keep the GUI free of blocking calls.
- Operational note for the human owner: adding people to a group by phone number without their consent may violate Tammi's terms or personal-data rules, and can get the account restricted. Use the tool only for contact lists the team is entitled to use.
