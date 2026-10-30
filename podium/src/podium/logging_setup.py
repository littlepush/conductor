"""podium logging facilities (design doc D4 / §8.1 convention P8).

- File: <home>/logs/podium.log, a single 5 MiB file with 3 backups (same
  policy as baton);
- Console: only human-readable startup and status info (print), never the
  log format;
- Access log: custom format logging method, path, status code, and duration
  only (the query string is never included) — `?token=` never lands in the
  log file.

Usage examples:
    config = load_config()
    path = configure_logging(config)   # returns the log file path
    logging.getLogger("podium").info("startup complete")
"""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from aiohttp.web_log import AbstractAccessLogger

from podium import __version__
from podium.config import Config

LOG_FILE_NAME = "podium.log"
LOG_MAX_BYTES = 5 * 1024 * 1024
LOG_BACKUP_COUNT = 3


def configure_logging(config: Config, level: int = logging.INFO) -> Path:
    """Attach a rotating file handler to the podium root logger; return the log file path.

    Idempotent: if a RotatingFileHandler for the same file is already attached
    it is returned as-is; when the path changes (for example via --home) the
    handler is re-attached. The access log uses podium.access, a child of
    podium, so it lands in the same file automatically.
    """
    path = config.log_file
    root = logging.getLogger("podium")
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


class AccessLogger(AbstractAccessLogger):
    """Access log without the query string (design doc §8.1 P8: `?token=` never logged).

    One line per request: `GET /api/health 200 3ms` — method, path, status
    code, duration. Only request.path is used (never request.query_string or
    raw_path).
    """

    def log(self, request, response, time: float) -> None:
        duration_ms = time * 1000
        self.logger.info(
            "%s %s %s %.0fms",
            request.method,
            request.path,  # path only; the query string (e.g. ?token=) is never logged
            response.status,
            duration_ms,
        )


def print_startup_info(config: Config, *, log_path: Path, baton_version: str | None) -> None:
    """Console startup info (human readable, design doc §2.4: never raw JSON)."""
    lines = [
        f"podium v{__version__} started",
        f"  Listen: http://{config.host}:{config.port}",
        f"  Storage: {config.db_path}",
        f"  Log: {log_path}",
        f"  Auth: {config.auth_summary()}",
    ]
    if baton_version:
        lines.append(f"  baton: {baton_version}")
    else:
        lines.append(
            "  baton: not detected (does not block startup; required to publish turns, "
            "set --baton-exec to specify a path)"
        )
    if config.effective_webroot.is_dir():
        lines.append(
            f"  Web UI: http://{config.host}:{config.port}/web/ (dir {config.effective_webroot})"
        )
    print("\n".join(lines), flush=True)


def print_shutdown_info() -> None:
    """Console shutdown info."""
    print("podium stopped", flush=True)


def print_stopping_info(in_flight_turns: int = 0) -> None:
    """Console stopping notice (printed before runner.cleanup starts; the in-flight count tells the user what the pause is for)."""
    lines = ["podium stopping"]
    if in_flight_turns:
        lines.append(f"  {in_flight_turns} in-flight turn(s); cancelling and saving data")
    print("\n".join(lines), flush=True)
