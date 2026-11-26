"""Login module."""

from __future__ import annotations

import os
from pathlib import Path

AUTH_FILE_NAME = "auth.json"
CODEX_HOME_ENV = "CODEX_HOME"
DEFAULT_CODEX_HOME = "~/.codex"


def codex_home() -> Path:
    """Codex home."""
    value = os.environ.get(CODEX_HOME_ENV, "").strip()
    if value:
        return Path(value).expanduser()
    return Path(DEFAULT_CODEX_HOME).expanduser()


def probe_login() -> tuple[bool, str]:
    """Probe login."""
    home = codex_home()
    auth_file = home / AUTH_FILE_NAME
    try:
        exists = auth_file.is_file()
    except OSError as exc:
        return False, f"login probe failed (cannot access {auth_file}: {exc})"
    if exists:
        return True, f"login credential file exists: {auth_file}"
    return False, f"no login credential file found at {auth_file} (CODEX_HOME={home})"
