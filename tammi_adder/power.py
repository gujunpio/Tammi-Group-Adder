"""Windows execution-state guard to prevent system sleep while allowing display off."""

from __future__ import annotations

import ctypes
import logging
import sys
import threading
from typing import Callable

logger = logging.getLogger(__name__)

# Windows SetThreadExecutionState flags (kernel32.dll)
ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001


def _win32_set_execution_state(flags: int) -> int:
    """Invoke kernel32.SetThreadExecutionState on Windows; returns previous state or 0."""
    windll = getattr(ctypes, "windll", None)
    if windll is None:
        return 0
    kernel32 = getattr(windll, "kernel32", None)
    if kernel32 is None:
        return 0
    fn = kernel32.SetThreadExecutionState
    fn.argtypes = [ctypes.c_uint32]
    fn.restype = ctypes.c_uint32
    return int(fn(ctypes.c_uint32(flags)))


class SleepGuard:
    """Thread-safe, idempotent Windows anti-sleep guard (allows monitor turn-off).

    Note: Windows tracks execution state per thread, so ``acquire()`` and
    ``release()`` must be called from the same worker thread.
    """

    def __init__(self, setter: Callable[[int], int] | None = None) -> None:
        self._setter = setter
        self._active = False
        self._owner_thread_id: int | None = None

    @property
    def is_active(self) -> bool:
        return self._active

    def _resolve_setter(self) -> Callable[[int], int] | None:
        if self._setter is not None:
            return self._setter
        if sys.platform == "win32":
            return _win32_set_execution_state
        return None

    def acquire(self) -> bool:
        """Prevent Windows system sleep while still allowing display sleep."""
        if self._active:
            return True
        setter = self._resolve_setter()
        if setter is None:
            return False
        try:
            prev = setter(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to enable Windows anti-sleep state: %s", exc)
            return False
        if prev == 0:
            logger.warning("SetThreadExecutionState(ES_SYSTEM_REQUIRED) returned 0.")
            return False
        self._active = True
        self._owner_thread_id = threading.get_ident()
        logger.debug("Enabled Windows anti-sleep guard (thread=%s).", self._owner_thread_id)
        return True

    def release(self) -> bool:
        """Clear anti-sleep execution state so Windows can sleep normally again."""
        if not self._active:
            return True
        current_tid = threading.get_ident()
        if self._owner_thread_id is not None and current_tid != self._owner_thread_id:
            logger.warning(
                "SleepGuard.release() called from thread %s != owner %s; skipping OS reset.",
                current_tid,
                self._owner_thread_id,
            )
            self._active = False
            self._owner_thread_id = None
            return False

        setter = self._resolve_setter()
        try:
            if setter is not None:
                setter(ES_CONTINUOUS)
            logger.debug("Released Windows anti-sleep guard (thread=%s).", current_tid)
            return True
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to release Windows anti-sleep state: %s", exc)
            return False
        finally:
            self._active = False
            self._owner_thread_id = None
