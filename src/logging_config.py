"""Centralized stdlib logging configuration for L-FDIE."""

from __future__ import annotations
# MODULE LOG: src/logging_config.py — traced functions log ENTER/EXIT/ERROR via log_call(LOG).
from src.observability import get_logger, log_call

LOG = get_logger(__name__)


import logging
import os
from logging.handlers import RotatingFileHandler
from pathlib import Path

_CONFIGURED = False

LOG_FORMAT = "%(asctime)s | %(levelname)s | %(name)s | %(message)s"

# Rotating file logging defaults (logs/lfdie.log).
DEFAULT_LOG_DIR = "logs"
DEFAULT_LOG_FILENAME = "lfdie.log"
LOG_MAX_BYTES = 2_000_000
LOG_BACKUP_COUNT = 3


# TRACE: Internal helper: log file path — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _log_file_path() -> Path:
    """Resolve the log file path, creating the logs/ directory automatically."""
    log_dir = Path(os.getenv("LFDIE_LOG_DIR", DEFAULT_LOG_DIR))
    log_dir.mkdir(parents=True, exist_ok=True)
    return log_dir / DEFAULT_LOG_FILENAME


# TRACE: Configure logging — entry, exit, duration, and errors are logged.
@log_call(LOG)
def configure_logging(level: str | None = None) -> None:
    """Configure root stdlib logging using LFDIE_LOG_LEVEL (default INFO).

    Console logging (stderr) plus a rotating file handler writing to
    ``logs/lfdie.log`` (maxBytes=2_000_000, backupCount=3). The ``logs/``
    directory is created automatically. Set ``LFDIE_LOG_DIR`` to override
    the log directory (default ``logs``). Unknown level names fall back to
    INFO. Safe to call multiple times (re-applies; resets handlers).
    """
    raw_level = level or os.getenv("LFDIE_LOG_LEVEL", "INFO")
    resolved = raw_level.strip().upper() if isinstance(raw_level, str) else raw_level
    numeric_level = getattr(logging, resolved, None) if isinstance(resolved, str) else int(resolved)
    if not isinstance(numeric_level, int):
        numeric_level = logging.INFO

    file_handler = RotatingFileHandler(
        _log_file_path(),
        maxBytes=LOG_MAX_BYTES,
        backupCount=LOG_BACKUP_COUNT,
        encoding="utf-8",
    )
    file_handler.setFormatter(logging.Formatter(LOG_FORMAT))

    logging.basicConfig(
        level=numeric_level,
        format=LOG_FORMAT,
        handlers=[logging.StreamHandler(), file_handler],
        force=True,
    )
    logging.getLogger().setLevel(numeric_level)
