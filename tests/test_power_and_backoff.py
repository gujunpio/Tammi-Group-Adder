"""Unit tests for Windows anti-sleep guard and adaptive throttle recovery backoff."""

from __future__ import annotations

import threading

from tammi_adder.power import ES_CONTINUOUS, ES_SYSTEM_REQUIRED, SleepGuard
from tammi_adder.worker import next_recovery_delay_minutes


def test_sleep_guard_acquire_and_release_idempotent():
    calls: list[int] = []

    def fake_setter(flags: int) -> int:
        calls.append(flags)
        return ES_CONTINUOUS

    guard = SleepGuard(setter=fake_setter)
    assert guard.is_active is False

    assert guard.acquire() is True
    assert guard.is_active is True
    # Duplicate acquire does not invoke OS call again
    assert guard.acquire() is True
    assert calls == [ES_CONTINUOUS | ES_SYSTEM_REQUIRED]

    assert guard.release() is True
    assert guard.is_active is False
    # Duplicate release is safe no-op
    assert guard.release() is True
    assert calls == [ES_CONTINUOUS | ES_SYSTEM_REQUIRED, ES_CONTINUOUS]


def test_sleep_guard_handles_failure_and_exception_safely():
    guard_fail = SleepGuard(setter=lambda _flags: 0)
    assert guard_fail.acquire() is False
    assert guard_fail.is_active is False

    def boom(_flags: int) -> int:
        raise OSError("blocked")

    guard_exc = SleepGuard(setter=boom)
    assert guard_exc.acquire() is False
    assert guard_exc.is_active is False


def test_sleep_guard_cross_thread_release_skips_mismatched_reset():
    calls: list[int] = []
    guard = SleepGuard(setter=lambda flags: calls.append(flags) or ES_CONTINUOUS)
    assert guard.acquire() is True

    result: list[bool] = []
    t = threading.Thread(target=lambda: result.append(guard.release()))
    t.start()
    t.join()

    assert result == [False]
    assert guard.is_active is False
    assert calls == [ES_CONTINUOUS | ES_SYSTEM_REQUIRED]


def test_next_recovery_delay_minutes_backoff_schedule():
    assert next_recovery_delay_minutes(0, 1) == 0
    assert next_recovery_delay_minutes(0, 5) == 0

    schedule_15 = [next_recovery_delay_minutes(15, a) for a in range(1, 7)]
    assert schedule_15 == [15, 15, 30, 30, 60, 60]

    schedule_20 = [next_recovery_delay_minutes(20, a) for a in range(1, 7)]
    assert schedule_20 == [20, 20, 40, 40, 60, 60]

    schedule_70 = [next_recovery_delay_minutes(70, a) for a in range(1, 6)]
    assert schedule_70 == [70, 70, 70, 70, 70]
