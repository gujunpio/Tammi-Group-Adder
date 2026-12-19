"""Recent working session history persistence (%LOCALAPPDATA%\\TammiAdder\\recent_sessions.json)."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from tammi_adder.paths import get_group_snapshots_path, get_recent_sessions_path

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


@dataclass
class GroupMemberSnapshot:
    """Persisted member count snapshot for a Tammi group across sessions."""

    group_name: str
    last_member_count: int
    invited_since_last_check: int = 0
    updated_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> GroupMemberSnapshot | None:
        name = str(raw.get("group_name") or "").strip()
        if not name:
            return None
        try:
            count = int(raw.get("last_member_count"))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return None
        try:
            invited = max(0, int(raw.get("invited_since_last_check") or 0))
        except (TypeError, ValueError):
            invited = 0
        return cls(
            group_name=name,
            last_member_count=count,
            invited_since_last_check=invited,
            updated_at=str(raw.get("updated_at") or ""),
        )


def load_group_snapshots(path: Path | None = None) -> dict[str, GroupMemberSnapshot]:
    """Load saved per-group member snapshots keyed by group name."""
    target = path or get_group_snapshots_path()
    if not target.exists():
        return {}
    try:
        raw = json.loads(target.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}

    out: dict[str, GroupMemberSnapshot] = {}
    for key, val in raw.items():
        if not isinstance(val, dict):
            continue
        snap = GroupMemberSnapshot.from_dict(val)
        if snap is not None:
            out[snap.group_name] = snap
        elif isinstance(key, str) and key.strip():
            merged = dict(val)
            merged.setdefault("group_name", key.strip())
            snap = GroupMemberSnapshot.from_dict(merged)
            if snap is not None:
                out[snap.group_name] = snap
    return out


def save_group_snapshots(
    snapshots: dict[str, GroupMemberSnapshot],
    path: Path | None = None,
) -> Path:
    """Persist per-group member snapshots atomically."""
    target = path or get_group_snapshots_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {name: snap.to_dict() for name, snap in snapshots.items()}
    tmp = target.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(target)
    return target


def get_group_snapshot(
    group_name: str,
    path: Path | None = None,
) -> GroupMemberSnapshot | None:
    """Return the saved snapshot for ``group_name`` if present."""
    clean = (group_name or "").strip()
    if not clean:
        return None
    return load_group_snapshots(path=path).get(clean)


def record_group_snapshot(
    group_name: str,
    member_count: int,
    *,
    invited_delta: int = 0,
    reset_invited: bool = False,
    path: Path | None = None,
) -> GroupMemberSnapshot:
    """Upsert member count (and optional invited counter) for ``group_name``."""
    clean = (group_name or "").strip()
    snapshots = load_group_snapshots(path=path)
    prev = snapshots.get(clean)
    if reset_invited or prev is None:
        invited = max(0, int(invited_delta))
    else:
        invited = max(0, prev.invited_since_last_check + int(invited_delta))
    snap = GroupMemberSnapshot(
        group_name=clean,
        last_member_count=int(member_count),
        invited_since_last_check=invited,
        updated_at=_local_now_str(),
    )
    snapshots[clean] = snap
    save_group_snapshots(snapshots, path=path)
    return snap
