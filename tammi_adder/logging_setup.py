"""Rotating file logging + ring buffer for mirroring recent lines in the GUI."""

from __future__ import annotations

import logging
import queue
from collections import deque
from logging.handlers import RotatingFileHandler
from pathlib import Path

from tammi_adder.events import EvtLogLine
from tammi_adder.paths import get_logs_dir


class QueueRingLogHandler(logging.Handler):
    """Forwards formatted log lines to a ring buffer and optional GUI event queue."""

    def __init__(self, event_queue: queue.Queue | None = None, maxlen: int = 100) -> None:
        super().__init__()
        self.buffer: deque[str] = deque(maxlen=maxlen)
        self.event_queue = event_queue

    def emit(self, record: logging.LogRecord) -> None:
        try:
            msg = self.format(record)
            self.buffer.append(msg)
            if self.event_queue is not None:
                self.event_queue.put_nowait(EvtLogLine(line=msg))
        except Exception:  # noqa: BLE001
            self.handleError(record)


_LEVEL_VI = {
    "DEBUG": "CHI TIẾT",
    "INFO": "THÔNG BÁO",
    "WARNING": "CẢNH BÁO",
    "ERROR": "LỖI",
    "CRITICAL": "NGHIÊM TRỌNG",
}


class VietnameseLogFormatter(logging.Formatter):
    """Formats log records with Vietnamese severity labels."""

    def format(self, record: logging.LogRecord) -> str:
        orig = record.levelname
        record.levelname = _LEVEL_VI.get(orig, orig)
        try:
            return super().format(record)
        finally:
            record.levelname = orig


def setup_logging(
    event_queue: queue.Queue | None = None,
    logs_dir: Path | None = None,
    level: int = logging.INFO,
) -> tuple[logging.Logger, QueueRingLogHandler]:
    """Configure rotating file logging under %LOCALAPPDATA%\\TammiAdder\\logs."""
    target_dir = logs_dir or get_logs_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    log_file = target_dir / "tammi_adder.log"

    logger = logging.getLogger("tammi_adder")
    logger.setLevel(level)
    logger.handlers.clear()
    logger.propagate = False

    formatter = VietnameseLogFormatter(
        fmt="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    file_handler = RotatingFileHandler(
        log_file,
        maxBytes=2 * 1024 * 1024,
        backupCount=5,
        encoding="utf-8",
    )
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    gui_handler = QueueRingLogHandler(event_queue=event_queue, maxlen=100)
    gui_handler.setFormatter(formatter)
    logger.addHandler(gui_handler)

    return logger, gui_handler
