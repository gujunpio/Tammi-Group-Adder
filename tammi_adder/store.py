"""SQLite persistence (WAL mode) for jobs, phones, events, and throttle history."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from tammi_adder.phones import ProcessedPhoneEntry

VALID_STATUSES = frozenset(
    {
        "PENDING",
        "SELECTED",
        "ADDED",
        "NO_ACCOUNT",
        "NO_ACCOUNT_UNCONFIRMED",
        "ALREADY_MEMBER",
        "RECHECK",
        "INVALID",
        "DUPLICATE",
        "UNKNOWN",
        "ERROR",
        "UNVERIFIED",
    }
)


def utc_now_iso() -> str:
    """Return an ISO-8601 UTC timestamp string."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def local_now_iso() -> str:
    """Return an ISO-8601 timestamp string in the computer's local timezone."""
    return datetime.now().astimezone().isoformat(timespec="seconds")


@dataclass(frozen=True)
class JobRecord:
    id: int
    created_at: str
    input_path: str
    sheet: str
    group_name: str
    start_row: int
    config_json: str


@dataclass(frozen=True)
class PhoneRecord:
    job_id: int
    phone: str
    source_sheet: str
    source_row: int
    stt: str
    assigned_date: str
    status: str
    display_name: str
    attempts: int
    updated_at: str
    note: str


@dataclass(frozen=True)
class WorkbookRowRecord:
    """Every row produced from the input sheet (for Results Excel export)."""

    id: int
    job_id: int
    source_sheet: str
    source_row: int
    stt: str
    raw_phone: str
    normalized_phone: str
    assigned_date: str
    status: str
    note: str


class JobStore:
    """Thread-affine SQLite store for a Tammi Adder job database."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.db_path), timeout=30.0, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def close(self) -> None:
        self._conn.close()

    def _init_schema(self) -> None:
        with self._conn:
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute("PRAGMA synchronous=NORMAL;")
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    input_path TEXT NOT NULL,
                    sheet TEXT NOT NULL,
                    group_name TEXT NOT NULL DEFAULT '',
                    start_row INTEGER NOT NULL DEFAULT 1,
                    config_json TEXT NOT NULL DEFAULT '{}'
                );

                CREATE TABLE IF NOT EXISTS phones (
                    job_id INTEGER NOT NULL,
                    phone TEXT NOT NULL,
                    source_sheet TEXT NOT NULL,
                    source_row INTEGER NOT NULL,
                    stt TEXT NOT NULL DEFAULT '',
                    assigned_date TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL,
                    display_name TEXT NOT NULL DEFAULT '',
                    attempts INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL,
                    note TEXT NOT NULL DEFAULT '',
                    PRIMARY KEY (job_id, phone)
                );

                CREATE INDEX IF NOT EXISTS idx_phones_status_row
                    ON phones (job_id, status, source_row);

                CREATE TABLE IF NOT EXISTS non_lookup_rows (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_id INTEGER NOT NULL,
                    source_sheet TEXT NOT NULL,
                    source_row INTEGER NOT NULL,
                    stt TEXT NOT NULL DEFAULT '',
                    raw_phone TEXT NOT NULL DEFAULT '',
                    normalized_phone TEXT NOT NULL DEFAULT '',
                    assigned_date TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL,
                    note TEXT NOT NULL DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_id INTEGER NOT NULL,
                    ts TEXT NOT NULL,
                    level TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    message TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS throttle_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    job_id INTEGER NOT NULL,
                    ts TEXT NOT NULL,
                    lookups_since_prev INTEGER NOT NULL,
                    canary_ok_after_minutes REAL
                );
                """
            )

    def create_or_get_job(
        self,
        input_path: str,
        sheet: str,
        start_row: int,
        group_name: str = "",
        config_dict: dict | None = None,
    ) -> tuple[JobRecord, bool]:
        """Return existing job for (input_path, sheet, start_row, group_name) or create one.

        Scoping by ``group_name`` ensures running the same Excel range for a different
        Tammi group creates an isolated job instead of reusing another group's progress.
        Returns ``(job, created)``.
        """
        normalized_group = group_name.strip()
        row = self._conn.execute(
            """
            SELECT * FROM jobs
            WHERE input_path = ? AND sheet = ? AND start_row = ? AND group_name = ?
            ORDER BY id DESC LIMIT 1
            """,
            (input_path, sheet, start_row, normalized_group),
        ).fetchone()
        if row is not None:
            return self._row_to_job(row), False

        now = local_now_iso()
        cfg_json = json.dumps(config_dict or {}, ensure_ascii=False)
        with self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO jobs (created_at, input_path, sheet, group_name, start_row, config_json)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (now, input_path, sheet, normalized_group, start_row, cfg_json),
            )
            job_id = int(cur.lastrowid)
        return self.get_job(job_id), True

    def get_job(self, job_id: int) -> JobRecord:
        row = self._conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if row is None:
            raise KeyError(f"Job {job_id} not found")
        return self._row_to_job(row)

    def update_job_group(self, job_id: int, group_name: str) -> None:
        with self._conn:
            self._conn.execute(
                "UPDATE jobs SET group_name = ? WHERE id = ?",
                (group_name, job_id),
            )

    def seed_entries(self, job_id: int, entries: Iterable[ProcessedPhoneEntry]) -> None:
        """Insert initial phone entries for a newly created job (idempotent)."""
        now = local_now_iso()
        phone_rows = []
        non_lookup_rows = []
        for entry in entries:
            if entry.status == "PENDING":
                phone_rows.append(
                    (
                        job_id,
                        entry.normalized_phone,
                        entry.source_sheet,
                        entry.source_row,
                        entry.stt,
                        entry.assigned_date,
                        "PENDING",
                        "",
                        0,
                        now,
                        entry.note,
                    )
                )
            else:
                non_lookup_rows.append(
                    (
                        job_id,
                        entry.source_sheet,
                        entry.source_row,
                        entry.stt,
                        entry.raw_phone,
                        entry.normalized_phone,
                        entry.assigned_date,
                        entry.status,
                        entry.note,
                    )
                )

        with self._conn:
            if phone_rows:
                self._conn.executemany(
                    """
                    INSERT OR IGNORE INTO phones (
                        job_id, phone, source_sheet, source_row, stt, assigned_date,
                        status, display_name, attempts, updated_at, note
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    phone_rows,
                )
            if non_lookup_rows:
                existing = self._conn.execute(
                    "SELECT COUNT(*) FROM non_lookup_rows WHERE job_id = ?",
                    (job_id,),
                ).fetchone()[0]
                if existing == 0:
                    self._conn.executemany(
                        """
                        INSERT INTO non_lookup_rows (
                            job_id, source_sheet, source_row, stt, raw_phone,
                            normalized_phone, assigned_date, status, note
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        non_lookup_rows,
                    )

    def reset_selected_to_pending(self, job_id: int) -> int:
        """Revert uncommitted SELECTED numbers back to PENDING after crash/restart."""
        now = local_now_iso()
        with self._conn:
            cur = self._conn.execute(
                """
                UPDATE phones
                SET status = 'PENDING', updated_at = ?
                WHERE job_id = ? AND status = 'SELECTED'
                """,
                (now, job_id),
            )
            return cur.rowcount

    def next_phone(self, job_id: int) -> PhoneRecord | None:
        """Return next phone: UNVERIFIED -> PENDING by row order -> RECHECK last."""
        row = self._conn.execute(
            """
            SELECT * FROM phones
            WHERE job_id = ? AND status IN ('UNVERIFIED', 'PENDING', 'RECHECK')
            ORDER BY
                CASE status
                    WHEN 'UNVERIFIED' THEN 0
                    WHEN 'PENDING' THEN 1
                    ELSE 2
                END,
                source_row ASC
            LIMIT 1
            """,
            (job_id,),
        ).fetchone()
        return self._row_to_phone(row) if row else None

    def has_pending_work(self, job_id: int) -> bool:
        row = self._conn.execute(
            """
            SELECT 1 FROM phones
            WHERE job_id = ? AND status IN ('RECHECK', 'UNVERIFIED', 'PENDING')
            LIMIT 1
            """,
            (job_id,),
        ).fetchone()
        return row is not None

    def has_non_recheck_work(self, job_id: int) -> bool:
        """Return True if any UNVERIFIED or PENDING rows remain before final RECHECK phase."""
        row = self._conn.execute(
            """
            SELECT 1 FROM phones
            WHERE job_id = ? AND status IN ('UNVERIFIED', 'PENDING')
            LIMIT 1
            """,
            (job_id,),
        ).fetchone()
        return row is not None

    def requeue_unconfirmed_misses(self, job_id: int) -> int:
        """Move stranded NO_ACCOUNT_UNCONFIRMED phones to RECHECK so end-of-run cleans them."""
        now = local_now_iso()
        with self._conn:
            cur = self._conn.execute(
                """
                UPDATE phones
                SET status = 'RECHECK',
                    updated_at = ?,
                    note = CASE
                        WHEN note = '' THEN 'Tạm dừng giữa chừng — dời xuống quét lại ở cuối đợt'
                        ELSE note
                    END
                WHERE job_id = ? AND status = 'NO_ACCOUNT_UNCONFIRMED'
                """,
                (now, job_id),
            )
            return cur.rowcount

    def update_phone_status(
        self,
        job_id: int,
        phone: str,
        status: str,
        *,
        display_name: str | None = None,
        note: str | None = None,
        increment_attempts: bool = False,
    ) -> None:
        if status not in VALID_STATUSES:
            raise ValueError(f"Invalid status: {status}")
        now = local_now_iso()
        fields = ["status = ?", "updated_at = ?"]
        params: list[object] = [status, now]
        if display_name is not None:
            fields.append("display_name = ?")
            params.append(display_name)
        if note is not None:
            fields.append("note = ?")
            params.append(note)
        if increment_attempts:
            fields.append("attempts = attempts + 1")

        params.extend([job_id, phone])
        with self._conn:
            self._conn.execute(
                f"UPDATE phones SET {', '.join(fields)} WHERE job_id = ? AND phone = ?",
                params,
            )

    def bulk_update_status(
        self,
        job_id: int,
        phones: Iterable[str],
        status: str,
        note: str | None = None,
    ) -> int:
        if status not in VALID_STATUSES:
            raise ValueError(f"Invalid status: {status}")
        phone_list = list(phones)
        if not phone_list:
            return 0
        now = local_now_iso()
        with self._conn:
            if note is not None:
                self._conn.executemany(
                    """
                    UPDATE phones SET status = ?, updated_at = ?, note = ?
                    WHERE job_id = ? AND phone = ?
                    """,
                    [(status, now, note, job_id, p) for p in phone_list],
                )
            else:
                self._conn.executemany(
                    """
                    UPDATE phones SET status = ?, updated_at = ?
                    WHERE job_id = ? AND phone = ?
                    """,
                    [(status, now, job_id, p) for p in phone_list],
                )
        return len(phone_list)

    def get_selected_phones(self, job_id: int) -> list[PhoneRecord]:
        rows = self._conn.execute(
            "SELECT * FROM phones WHERE job_id = ? AND status = 'SELECTED' ORDER BY source_row ASC",
            (job_id,),
        ).fetchall()
        return [self._row_to_phone(r) for r in rows]

    def get_phone_attempts(self, job_id: int, phones: Iterable[str]) -> dict[str, int]:
        """Return stored lookup attempt counts for the given phones in ``job_id``."""
        phone_list = list(dict.fromkeys(phones))
        if not phone_list:
            return {}
        placeholders = ",".join("?" for _ in phone_list)
        rows = self._conn.execute(
            f"SELECT phone, attempts FROM phones WHERE job_id = ? AND phone IN ({placeholders})",
            [job_id, *phone_list],
        ).fetchall()
        return {str(r["phone"]): int(r["attempts"]) for r in rows}

    def get_status_counts(self, job_id: int) -> dict[str, int]:
        counts: dict[str, int] = {}
        for row in self._conn.execute(
            "SELECT status, COUNT(*) AS cnt FROM phones WHERE job_id = ? GROUP BY status",
            (job_id,),
        ).fetchall():
            counts[row["status"]] = int(row["cnt"])
        for row in self._conn.execute(
            "SELECT status, COUNT(*) AS cnt FROM non_lookup_rows WHERE job_id = ? GROUP BY status",
            (job_id,),
        ).fetchall():
            counts[row["status"]] = counts.get(row["status"], 0) + int(row["cnt"])
        return counts

    def get_block_stats(self, job_id: int, block_size: int = 50) -> list[dict[str, int]]:
        """Return per-block-of-50 stats based on source_row order."""
        rows = self._conn.execute(
            "SELECT source_row, status FROM phones WHERE job_id = ? ORDER BY source_row ASC",
            (job_id,),
        ).fetchall()
        blocks: dict[int, dict[str, int]] = {}
        for idx, row in enumerate(rows):
            block_num = (idx // block_size) + 1
            if block_num not in blocks:
                blocks[block_num] = {"block": block_num, "processed": 0, "found": 0, "total": 0}
            blocks[block_num]["total"] += 1
            status = row["status"]
            if status not in ("PENDING", "RECHECK", "UNVERIFIED"):
                blocks[block_num]["processed"] += 1
            if status in ("ADDED", "SELECTED", "ALREADY_MEMBER"):
                blocks[block_num]["found"] += 1
        return [blocks[k] for k in sorted(blocks)]

    def get_row_bounds(self, job_id: int) -> tuple[int | None, str, int | None]:
        """Return (last_processed_row, last_processed_stt, max_source_row)."""
        last = self._conn.execute(
            """
            SELECT source_row, stt FROM phones
            WHERE job_id = ? AND status NOT IN ('PENDING', 'RECHECK', 'UNVERIFIED')
            ORDER BY updated_at DESC, source_row DESC
            LIMIT 1
            """,
            (job_id,),
        ).fetchone()
        mx = self._conn.execute(
            "SELECT MAX(source_row) AS m FROM phones WHERE job_id = ?",
            (job_id,),
        ).fetchone()
        last_row = int(last["source_row"]) if last is not None else None
        last_stt = str(last["stt"]) if last is not None else ""
        max_row = int(mx["m"]) if (mx is not None and mx["m"] is not None) else None
        return last_row, last_stt, max_row

    def list_all_for_export(self, job_id: int) -> list[dict[str, object]]:
        """Return all lookup and non-lookup rows sorted by source_row for Excel export."""
        lookup_rows = self._conn.execute(
            "SELECT * FROM phones WHERE job_id = ?",
            (job_id,),
        ).fetchall()
        extra_rows = self._conn.execute(
            "SELECT * FROM non_lookup_rows WHERE job_id = ?",
            (job_id,),
        ).fetchall()

        combined: list[dict[str, object]] = []
        for r in lookup_rows:
            combined.append(
                {
                    "source_sheet": r["source_sheet"],
                    "source_row": r["source_row"],
                    "stt": r["stt"],
                    "phone": r["phone"],
                    "assigned_date": r["assigned_date"],
                    "status": r["status"],
                    "display_name": r["display_name"],
                    "updated_at": r["updated_at"],
                    "note": r["note"],
                }
            )
        for r in extra_rows:
            combined.append(
                {
                    "source_sheet": r["source_sheet"],
                    "source_row": r["source_row"],
                    "stt": r["stt"],
                    "phone": r["normalized_phone"] or r["raw_phone"],
                    "assigned_date": r["assigned_date"],
                    "status": r["status"],
                    "display_name": "",
                    "updated_at": "",
                    "note": r["note"],
                }
            )
        combined.sort(key=lambda item: (int(item["source_row"]), str(item["phone"])))
        return combined

    def log_event(self, job_id: int, level: str, kind: str, message: str) -> None:
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO events (job_id, ts, level, kind, message)
                VALUES (?, ?, ?, ?, ?)
                """,
                (job_id, local_now_iso(), level, kind, message),
            )

    def record_throttle_event(
        self,
        job_id: int,
        lookups_since_prev: int,
        canary_ok_after_minutes: float | None = None,
    ) -> int:
        with self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO throttle_events (job_id, ts, lookups_since_prev, canary_ok_after_minutes)
                VALUES (?, ?, ?, ?)
                """,
                (job_id, local_now_iso(), lookups_since_prev, canary_ok_after_minutes),
            )
            return int(cur.lastrowid)

    def update_throttle_recovery(self, throttle_id: int, canary_ok_after_minutes: float) -> None:
        with self._conn:
            self._conn.execute(
                "UPDATE throttle_events SET canary_ok_after_minutes = ? WHERE id = ?",
                (canary_ok_after_minutes, throttle_id),
            )

    @staticmethod
    def _row_to_job(row: sqlite3.Row) -> JobRecord:
        return JobRecord(
            id=int(row["id"]),
            created_at=row["created_at"],
            input_path=row["input_path"],
            sheet=row["sheet"],
            group_name=row["group_name"],
            start_row=int(row["start_row"]),
            config_json=row["config_json"],
        )

    @staticmethod
    def _row_to_phone(row: sqlite3.Row) -> PhoneRecord:
        return PhoneRecord(
            job_id=int(row["job_id"]),
            phone=row["phone"],
            source_sheet=row["source_sheet"],
            source_row=int(row["source_row"]),
            stt=row["stt"],
            assigned_date=row["assigned_date"],
            status=row["status"],
            display_name=row["display_name"],
            attempts=int(row["attempts"]),
            updated_at=row["updated_at"],
            note=row["note"],
        )
