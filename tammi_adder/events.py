"""Typed messages exchanged between the Tkinter GUI and Playwright worker thread."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


# --- GUI -> Worker commands ---


@dataclass(frozen=True)
class CmdLaunchBrowser:
    """Open Chrome/Edge with the persistent profile and navigate to Tammi."""


@dataclass(frozen=True)
class CmdCheckLogin:
    """Check whether the Tammi chat list is visible."""


@dataclass(frozen=True)
class CmdConfirmGroup:
    """Read the currently open group's name and member count from Tammi."""


@dataclass(frozen=True)
class CmdTestCanary:
    """Run a single canary lookup without affecting job stats."""

    canary_phone: str


@dataclass(frozen=True)
class CmdLoadJob:
    """Create/resume job in SQLite from prepared phone entries."""

    input_path: Path
    sheet: str
    start_row: int
    group_name: str
    entries: list[Any]
    results_path: Path


@dataclass(frozen=True)
class CmdStart:
    """Start or resume processing."""

    skip_initial_canary: bool = False


@dataclass(frozen=True)
class CmdPause:
    """Cooperatively pause after current lookup."""


@dataclass(frozen=True)
class CmdResume:
    """Resume from PAUSED_USER or PAUSED_ERROR."""


@dataclass(frozen=True)
class CmdRetryThrottle:
    """Manually trigger canary recovery test while PAUSED_THROTTLED."""


@dataclass(frozen=True)
class CmdStop:
    """Stop the job cleanly, closing the modal and keeping DB progress."""


@dataclass(frozen=True)
class CmdUpdateConfig:
    """Apply updated AppConfig to the running/idle worker."""

    config: Any


@dataclass(frozen=True)
class CmdShutdown:
    """Terminate the worker thread and close Playwright."""


# --- Worker -> GUI events ---


@dataclass(frozen=True)
class EvtStateChanged:
    state: str
    detail: str = ""


@dataclass(frozen=True)
class EvtLoginStatus:
    logged_in: bool
    message: str = ""


@dataclass(frozen=True)
class EvtGroupConfirmed:
    ok: bool
    group_name: str = ""
    member_count: int | None = None
    error: str = ""


@dataclass(frozen=True)
class EvtCanaryResult:
    ok: bool
    message: str = ""
    during_run: bool = False


@dataclass(frozen=True)
class EvtStatsUpdated:
    counts: dict[str, int]
    rolling_hit_rate: float | None
    lookups_since_throttle: int
    blocks: list[dict[str, int]] = field(default_factory=list)
    results_path: str = ""
    current_row: int | None = None
    current_stt: str = ""
    max_row: int | None = None


@dataclass(frozen=True)
class EvtBatchCountdown:
    remaining_sec: int | None = None


@dataclass(frozen=True)
class EvtBanner:
    level: str  # "none" | "amber" | "red"
    message: str = ""
    countdown_sec: int | None = None
    manual_retry: bool = False


@dataclass(frozen=True)
class EvtLogLine:
    line: str


@dataclass(frozen=True)
class EvtError:
    message: str
