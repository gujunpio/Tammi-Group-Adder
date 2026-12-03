"""Unit tests for RateLimitDetector suspicion, canary resolution, and stats."""

from tammi_adder.detector import RateLimitDetector


def test_miss_streak_triggers_suspect_and_canary_fail_marks_recheck():
    det = RateLimitDetector(window_size=30, min_hit_rate=0.10, miss_streak_trigger=5)

    # First a hit, then 4 misses -> not yet suspect
    d0 = det.record_lookup("0900000000", hit=True)
    assert d0.suspect is False

    for i in range(4):
        d = det.record_lookup(f"090000000{i+1}", hit=False)
        assert d.suspect is False

    # 5th consecutive miss triggers suspicion
    d5 = det.record_lookup("0900000005", hit=False)
    assert d5.suspect is True
    assert "miss_streak" in d5.reason
    assert det.lookups_since_last_throttle == 6

    # Canary fails -> throttled; all 5 misses since last hit become RECHECK
    res = det.resolve_canary(canary_passed=False)
    assert res.healthy is False
    assert res.recheck_phones == [
        "0900000001",
        "0900000002",
        "0900000003",
        "0900000004",
        "0900000005",
    ]
    assert res.lookups_before_throttle == 6
    assert det.lookups_since_last_throttle == 0
    assert det.miss_streak == 0
    assert det.unconfirmed_misses == []


def test_window_hit_rate_triggers_and_canary_pass_confirms_no_account():
    det = RateLimitDetector(window_size=10, min_hit_rate=0.20, miss_streak_trigger=20)

    # 1 hit at index 0, then 9 misses -> 1/10 = 0.10 < 0.20
    det.record_lookup("0911111110", hit=True)
    for i in range(8):
        d = det.record_lookup(f"091111111{i+1}", hit=False)
        assert d.suspect is False

    d_last = det.record_lookup("0911111119", hit=False)
    assert d_last.suspect is True
    assert "hit_rate" in d_last.reason

    # Canary passes -> low yield only; recent 9 misses confirmed NO_ACCOUNT
    res = det.resolve_canary(canary_passed=True)
    assert res.healthy is True
    assert len(res.confirmed_no_account) == 9
    assert res.recheck_phones == []
    assert det.miss_streak == 0
    # Eval window cleared so next single miss won't immediately fire again
    assert det.eval_window_len == 0
    # Display window still reflects real rolling hit rate
    assert det.rolling_hit_rate == 0.10


def test_hit_confirms_previous_unconfirmed_misses():
    det = RateLimitDetector(window_size=30, min_hit_rate=0.10, miss_streak_trigger=20)
    det.record_lookup("0900000001", hit=False)
    det.record_lookup("0900000002", hit=False)
    assert det.unconfirmed_misses == ["0900000001", "0900000002"]

    d_hit = det.record_lookup("0900000003", hit=True)
    assert d_hit.suspect is False
    assert d_hit.confirmed_no_account == ["0900000001", "0900000002"]
    assert det.unconfirmed_misses == []
    assert det.miss_streak == 0
