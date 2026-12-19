"""Tests for recent_sessions.json persistence and Vietnamese logging formatter."""

from __future__ import annotations

import logging
import queue

from tammi_adder.logging_setup import setup_logging
from tammi_adder.sessions import (
    MAX_RECENT_SESSIONS,
    RecentSession,
    get_group_snapshot,
    load_group_snapshots,
    load_recent_sessions,
    record_group_snapshot,
    record_recent_session,
)


def test_recent_sessions_upsert_order_limit_and_corrupt_recovery(tmp_path):
    p = tmp_path / "recent_sessions.json"
    assert load_recent_sessions(p) == []

    # Corrupt file falls back cleanly
    p.write_text("{bad json", encoding="utf-8")
    assert load_recent_sessions(p) == []

    for i in range(1, MAX_RECENT_SESSIONS + 3):
        record_recent_session(
            RecentSession(
                input_path=f"C:/data/file_{i}.xlsx",
                sheet="Sheet1",
                start_row=2,
                group_name=f"Group {i}",
                last_row=10 + i,
                max_row=100,
                processed=i,
                total_lookup=50,
            ),
            path=p,
        )

    loaded = load_recent_sessions(p)
    assert len(loaded) == MAX_RECENT_SESSIONS
    assert loaded[0].group_name == f"Group {MAX_RECENT_SESSIONS + 2}"

    # Updating an older session floats it back to index 0 without duplicating
    record_recent_session(
        RecentSession(
            input_path="C:/data/file_5.xlsx",
            sheet="Sheet1",
            start_row=2,
            group_name="Group 5",
            last_row=99,
            max_row=100,
            processed=49,
            total_lookup=50,
        ),
        path=p,
    )
    loaded2 = load_recent_sessions(p)
    assert len(loaded2) == MAX_RECENT_SESSIONS
    assert loaded2[0].group_name == "Group 5"
    assert loaded2[0].last_row == 99


def test_logging_setup_uses_vietnamese_severity_labels(tmp_path):
    q: queue.Queue = queue.Queue()
    logger, handler = setup_logging(event_queue=q, logs_dir=tmp_path / "logs", level=logging.INFO)
    logger.info("Khởi chạy thử")
    logger.warning("Cảnh báo thử")
    logger.error("Lỗi thử")

    lines = list(handler.buffer)
    assert any("[THÔNG BÁO] Khởi chạy thử" in line for line in lines)
    assert any("[CẢNH BÁO] Cảnh báo thử" in line for line in lines)
    assert any("[LỖI] Lỗi thử" in line for line in lines)


def test_group_member_snapshots_persist_and_accumulate_invited(tmp_path):
    p = tmp_path / "group_snapshots.json"
    assert load_group_snapshots(p) == {}
    assert get_group_snapshot("Nhóm A", path=p) is None

    # Corrupt file falls back cleanly
    p.write_text("{corrupt", encoding="utf-8")
    assert load_group_snapshots(p) == {}

    s1 = record_group_snapshot("Nhóm A", 1632, invited_delta=0, reset_invited=True, path=p)
    assert s1.last_member_count == 1632
    assert s1.invited_since_last_check == 0

    s2 = record_group_snapshot("Nhóm A", 1632, invited_delta=10, path=p)
    assert s2.invited_since_last_check == 10
    s3 = record_group_snapshot("Nhóm A", 1635, invited_delta=10, path=p)
    assert s3.last_member_count == 1635
    assert s3.invited_since_last_check == 20

    loaded = get_group_snapshot("Nhóm A", path=p)
    assert loaded is not None
    assert loaded.last_member_count == 1635
    assert loaded.invited_since_last_check == 20
    assert loaded.updated_at != ""

    # Reset invited on new session confirm
    s4 = record_group_snapshot("Nhóm A", 1660, invited_delta=0, reset_invited=True, path=p)
    assert s4.last_member_count == 1660
    assert s4.invited_since_last_check == 0
