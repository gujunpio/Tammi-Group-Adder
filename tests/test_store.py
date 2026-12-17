"""Unit tests for SQLite JobStore persistence and crash-safe resume."""

from tammi_adder.phones import ProcessedPhoneEntry
from tammi_adder.store import JobStore


def test_store_resume_and_selected_reset(tmp_path):
    db_path = tmp_path / "job.db"
    store = JobStore(db_path)
    try:
        job, created = store.create_or_get_job(
            input_path="C:/data/leads.xlsx",
            sheet="Sheet1",
            start_row=2,
            group_name="Test Group",
        )
        assert created is True

        entries = [
            ProcessedPhoneEntry("Sheet1", 2, "1", "0900000001", "0900000001", "2026-01-01", "PENDING"),
            ProcessedPhoneEntry("Sheet1", 3, "2", "0900000002", "0900000002", "2026-01-01", "PENDING"),
            ProcessedPhoneEntry("Sheet1", 4, "3", "0900000003", "0900000003", "2026-01-01", "PENDING"),
            ProcessedPhoneEntry("Sheet1", 5, "4", "038483593", "038483593", "2026-01-01", "INVALID", "bad"),
        ]
        store.seed_entries(job.id, entries)

        store.update_phone_status(job.id, "0900000001", "ADDED", display_name="User 1", increment_attempts=True)
        store.update_phone_status(job.id, "0900000002", "SELECTED", display_name="User 2", increment_attempts=True)
        store.update_phone_status(job.id, "0900000003", "RECHECK", increment_attempts=True)
    finally:
        store.close()

    # Reopen store simulating app restart after crash
    store2 = JobStore(db_path)
    try:
        job2, created2 = store2.create_or_get_job(
            "C:/data/leads.xlsx", "Sheet1", 2, group_name="Test Group"
        )
        assert created2 is False
        assert job2.id == job.id

        reverted = store2.reset_selected_to_pending(job2.id)
        assert reverted == 1

        # Main queue order: UNVERIFIED / PENDING before RECHECK (RECHECK runs last)
        first_next = store2.next_phone(job2.id)
        assert first_next is not None
        assert first_next.phone == "0900000002"
        assert first_next.status == "PENDING"
        assert store2.has_non_recheck_work(job2.id) is True

        store2.update_phone_status(job2.id, "0900000002", "NO_ACCOUNT")
        assert store2.has_non_recheck_work(job2.id) is False
        second_next = store2.next_phone(job2.id)
        assert second_next is not None
        assert second_next.phone == "0900000003"
        assert second_next.status == "RECHECK"

        store2.update_phone_status(job2.id, "0900000003", "NO_ACCOUNT_UNCONFIRMED")
        assert store2.requeue_unconfirmed_misses(job2.id) == 1

        counts = store2.get_status_counts(job2.id)
        assert counts["ADDED"] == 1
        assert counts["NO_ACCOUNT"] == 1
        assert counts["RECHECK"] == 1
        assert counts["INVALID"] == 1
    finally:
        store2.close()


def test_store_unverified_precedence_and_blocks(tmp_path):
    store = JobStore(tmp_path / "job2.db")
    try:
        job, _ = store.create_or_get_job("a.xlsx", "S1", 2)
        entries = [
            ProcessedPhoneEntry("S1", i + 2, str(i + 1), f"0900000{i:03d}", f"0900000{i:03d}", "", "PENDING")
            for i in range(60)
        ]
        store.seed_entries(job.id, entries)
        store.update_phone_status(job.id, "0900000010", "UNVERIFIED")
        store.update_phone_status(job.id, "0900000000", "ADDED")

        nxt = store.next_phone(job.id)
        assert nxt is not None
        assert nxt.phone == "0900000010"

        blocks = store.get_block_stats(job.id, block_size=50)
        assert len(blocks) == 2
        assert blocks[0]["total"] == 50
        assert blocks[0]["found"] == 1
        assert blocks[1]["total"] == 10
    finally:
        store.close()


def test_store_isolates_same_excel_by_group_name(tmp_path):
    store = JobStore(tmp_path / "multi_group.db")
    try:
        entries = [
            ProcessedPhoneEntry("S1", 2, "1", "0900000001", "0900000001", "", "PENDING"),
            ProcessedPhoneEntry("S1", 3, "2", "0900000002", "0900000002", "", "PENDING"),
        ]
        job_a, created_a = store.create_or_get_job("a.xlsx", "S1", 2, group_name="Group A")
        assert created_a is True
        store.seed_entries(job_a.id, entries)
        store.update_phone_status(job_a.id, "0900000001", "ADDED")
        store.update_phone_status(job_a.id, "0900000002", "NO_ACCOUNT")

        # Loading the exact same file/sheet/start_row for a different group must start fresh.
        job_b, created_b = store.create_or_get_job("a.xlsx", "S1", 2, group_name="Group B")
        assert created_b is True
        assert job_b.id != job_a.id
        store.seed_entries(job_b.id, entries)

        counts_a = store.get_status_counts(job_a.id)
        counts_b = store.get_status_counts(job_b.id)
        assert counts_a.get("ADDED") == 1
        assert counts_b.get("PENDING") == 2
        assert counts_b.get("ADDED", 0) == 0
    finally:
        store.close()
