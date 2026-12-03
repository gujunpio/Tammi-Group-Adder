"""Pure logic for silent rate-limit detection via sliding window + miss streak."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field


@dataclass
class DetectorDecision:
    """Output of recording a lookup outcome."""

    suspect: bool
    reason: str = ""
    confirmed_no_account: list[str] = field(default_factory=list)


@dataclass
class CanaryResolution:
    """Outcome of running the canary check after suspicion or during recovery."""

    healthy: bool
    confirmed_no_account: list[str] = field(default_factory=list)
    recheck_phones: list[str] = field(default_factory=list)
    lookups_before_throttle: int = 0


class RateLimitDetector:
    """Tracks lookup outcomes and signals when a canary check is required.

    - A *hit* means Tammi returned a result row (including ALREADY_MEMBER).
    - A *miss* means Tammi returned "Không tìm thấy kết quả".
    - Canary lookups are NEVER fed into ``record_lookup``.
    """

    def __init__(
        self,
        window_size: int = 30,
        min_hit_rate: float = 0.10,
        miss_streak_trigger: int = 20,
        lookups_since_last_throttle: int = 0,
    ) -> None:
        if window_size <= 0:
            raise ValueError("window_size must be positive")
        if miss_streak_trigger <= 0:
            raise ValueError("miss_streak_trigger must be positive")
        if not 0.0 <= min_hit_rate <= 1.0:
            raise ValueError("min_hit_rate must be between 0.0 and 1.0")

        self.window_size = window_size
        self.min_hit_rate = min_hit_rate
        self.miss_streak_trigger = miss_streak_trigger

        # Evaluation window is cleared when a canary passes or throttle fires so
        # we don't re-trigger on every single subsequent miss.
        self._eval_window: deque[bool] = deque(maxlen=window_size)
        # Display window always holds the true last `window_size` outcomes for GUI.
        self._display_window: deque[bool] = deque(maxlen=window_size)

        self.miss_streak: int = 0
        self.lookups_since_last_throttle: int = lookups_since_last_throttle
        self.unconfirmed_misses: list[str] = []

    @property
    def eval_window_len(self) -> int:
        return len(self._eval_window)

    @property
    def display_window_len(self) -> int:
        return len(self._display_window)

    @property
    def rolling_hit_rate(self) -> float | None:
        """Return rolling hit rate over the last up to ``window_size`` lookups."""
        if not self._display_window:
            return None
        return sum(1 for hit in self._display_window if hit) / len(self._display_window)

    @property
    def eval_hit_rate(self) -> float | None:
        """Return hit rate of the current evaluation window."""
        if not self._eval_window:
            return None
        return sum(1 for hit in self._eval_window if hit) / len(self._eval_window)

    def record_lookup(self, phone: str, hit: bool) -> DetectorDecision:
        """Record a non-canary lookup result and check the suspicion rule."""
        self._eval_window.append(hit)
        self._display_window.append(hit)
        self.lookups_since_last_throttle += 1

        if hit:
            confirmed = list(self.unconfirmed_misses)
            self.unconfirmed_misses.clear()
            self.miss_streak = 0
            return DetectorDecision(suspect=False, confirmed_no_account=confirmed)

        self.miss_streak += 1
        self.unconfirmed_misses.append(phone)

        if self.miss_streak >= self.miss_streak_trigger:
            return DetectorDecision(
                suspect=True,
                reason=f"miss_streak={self.miss_streak}>={self.miss_streak_trigger}",
            )

        if len(self._eval_window) == self.window_size:
            rate = self.eval_hit_rate
            assert rate is not None
            if rate < self.min_hit_rate:
                return DetectorDecision(
                    suspect=True,
                    reason=f"hit_rate={rate:.2%}<{self.min_hit_rate:.2%}",
                )

        return DetectorDecision(suspect=False)

    def resolve_canary(self, canary_passed: bool) -> CanaryResolution:
        """Resolve unconfirmed misses and detector counters after a canary check."""
        if canary_passed:
            confirmed = list(self.unconfirmed_misses)
            self.unconfirmed_misses.clear()
            self.miss_streak = 0
            self._eval_window.clear()
            return CanaryResolution(healthy=True, confirmed_no_account=confirmed)

        recheck = list(self.unconfirmed_misses)
        self.unconfirmed_misses.clear()
        self.miss_streak = 0
        self._eval_window.clear()
        count = self.lookups_since_last_throttle
        self.lookups_since_last_throttle = 0
        return CanaryResolution(
            healthy=False,
            recheck_phones=recheck,
            lookups_before_throttle=count,
        )

    def flush_confirmed_misses(self) -> list[str]:
        """Return and clear unconfirmed misses when search is known healthy."""
        confirmed = list(self.unconfirmed_misses)
        self.unconfirmed_misses.clear()
        return confirmed
