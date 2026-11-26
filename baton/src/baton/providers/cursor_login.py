"""Cursor login module."""

from __future__ import annotations

import subprocess
import sys

_KEYCHAIN_SERVICE = "cursor-access-token"


_PRESENCE_MARKER = "cursor-access-token"


def probe_login() -> tuple[bool, str]:
    """Probe login."""
    if sys.platform != "darwin":
        return True, (
            f"a non-macOS platform ({sys.platform}); no login probe is done, and the "
            "turn stage reports the login state as it is"
        )
    try:
        completed = subprocess.run(
            ["security", "find-generic-password", "-s", _KEYCHAIN_SERVICE],
            capture_output=True,
            text=True,
            timeout=5.0,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, f"the Keychain probe command failed ({exc})"
    if completed.returncode == 0 and _PRESENCE_MARKER in completed.stdout:
        return True, f"a Keychain login entry exists: {_KEYCHAIN_SERVICE}"
    return (
        False,
        f"no Keychain login entry found for {_KEYCHAIN_SERVICE} "
        f"(security exit code {completed.returncode})",
    )
