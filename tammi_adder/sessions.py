"""Recent working session history persistence (%LOCALAPPDATA%\\TammiAdder\\recent_sessions.json)."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from tammi_adder.paths import get_recent_sessions_path

MAX_RECENT_SESSIONS = 8


@dataclass
class RecentSession:
    """Snapshot of a saved Excel + Tammi group job for one-click reminder & resume."""

    input_path: str
    sheet: str
    start_row: int
    group_name: str
    phone_col_idx: int | None = None
    results_path: str = ""
    last_row: int | None = None
    last_stt: str = ""
    max_row: int | None = None
    processed: int = 0
    total_lookup: int = 0
    added: int = 0
    recheck: int = 0
    pending: int = 0
    state: str = "READY"
    updated_at: str = ""

    @property
    def identity(self) -> tuple[str, str, int, str]:
        """Match JobStore uniqueness key (input_path, sheet, start_row, group_name)."""
        return (self.input_path, self.sheet, int(self.start_row), self.group_name)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> RecentSession | None:
        input_path = str(raw.get("input_path") or "").strip()
        sheet = str(raw.get("sheet") or "").strip()
        group_name = str(raw.get("group_name") or "").strip()
        if not input_path or not sheet or not group_name:
            return None
        try:
            start_row = int(raw.get("start_row", 2))
        except (TypeError, ValueError):
            start_row = 2

        def _opt_int(val: Any) -> int | None:
            if val is None or val == "":
                return None
            try:
                return int(val)
            except (TypeError, ValueError):
                return None

        def _int_val(val: Any, default: int = 0) -> int:
            try:
                return int(val)
            except (TypeError, ValueError):
                return default

        return cls(
            input_path=input_path,
            sheet=sheet,
            start_row=start_row,
            group_name=group_name,
            phone_col_idx=_opt_int(raw.get("phone_col_idx")),
            results_path=str(raw.get("results_path") or ""),
            last_row=_opt_int(raw.get("last_row")),
            last_stt=str(raw.get("last_stt") or ""),
            max_row=_opt_int(raw.get("max_row")),
            processed=_int_val(raw.get("processed"), 0),
            total_lookup=_int_val(raw.get("total_lookup"), 0),
            added=_int_val(raw.get("added"), 0),
            recheck=_int_val(raw.get("recheck"), 0),
            pending=_int_val(raw.get("pending"), 0),
            state=str(raw.get("state") or "READY"),
            updated_at=str(raw.get("updated_at") or ""),
        )


def _local_now_str() -> str:
    return datetime.now().astimezone().strftime("%d/%m/%Y %H:%M:%S")


def load_recent_sessions(path: Path | None = None) -> list[RecentSession]:
    """Load saved recent sessions (newest first), ignoring missing/corrupt files."""
    target = path or get_recent_sessions_path()
    if not target.exists():
        return []
    try:
        raw = json.loads(target.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return []
    if not isinstance(raw, list):
        return []

    items: list[RecentSession] = []
    seen_keys: set[tuple[str, str, int, str]] = set()
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        sess = RecentSession.from_dict(entry)
        if sess is None or sess.identity in seen_keys:
            continue
        seen_keys.add(sess.identity)
        items.append(sess)
    return items[:MAX_RECENT_SESSIONS]


def save_recent_sessions(sessions: list[RecentSession], path: Path | None = None) -> Path:
    """Persist recent sessions atomically."""
    target = path or get_recent_sessions_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = [s.to_dict() for s in sessions[:MAX_RECENT_SESSIONS]]
    tmp = target.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(target)
    return target


def record_recent_session(
    session: RecentSession,
    path: Path | None = None,
) -> list[RecentSession]:
    """Upsert ``session`` at the top of recent_sessions.json and return updated list."""
    if not session.updated_at:
        session.updated_at = _local_now_str()
    existing = load_recent_sessions(path=path)
    filtered = [s for s in existing if s.identity != session.identity]
    updated = [session, *filtered][:MAX_RECENT_SESSIONS]
    save_recent_sessions(updated, path=path)
    return updated


def format_session_option(sess: RecentSession) -> str:
    """Format compact single-line dropdown option for a saved session."""
    filename = Path(sess.input_path).name
    return f"{filename} • {sess.sheet} (từ dòng {sess.start_row}) — {sess.group_name}"
