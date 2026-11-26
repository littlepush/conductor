"""Logging setup module."""

from __future__ import annotations

import logging
import uuid
from logging.handlers import RotatingFileHandler
from pathlib import Path

from baton.debugcache import default_root

LOG_FILE_NAME = "baton.log"
LOG_MAX_BYTES = 5 * 1024 * 1024
LOG_BACKUP_COUNT = 3


def log_dir() -> Path:
    """Log dir."""
    return default_root() / "logs"


def log_file() -> Path:
    """Log file."""
    return log_dir() / LOG_FILE_NAME


def configure_logging(level: int = logging.INFO) -> Path:
    """Configure logging."""
    path = log_file()
    root = logging.getLogger("baton")
    for handler in root.handlers:
        if isinstance(handler, RotatingFileHandler) and Path(handler.baseFilename) == path:
            return path
    for handler in list(root.handlers):
        root.removeHandler(handler)
    path.parent.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(
        path, maxBytes=LOG_MAX_BYTES, backupCount=LOG_BACKUP_COUNT, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    root.setLevel(level)
    root.addHandler(handler)
    root.propagate = False
    return path


def log_dir_writable() -> tuple[bool, str]:
    """Log dir writable."""
    directory = log_dir()
    try:
        directory.mkdir(parents=True, exist_ok=True)
        probe = directory / f".doctor-probe-{uuid.uuid4().hex}"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return True, str(directory)
    except OSError as exc:
        return False, f"{directory} (not writable: {exc})"
