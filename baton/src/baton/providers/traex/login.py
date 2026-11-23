"""TraeX login-state probe using its non-interactive status command."""

from __future__ import annotations

import subprocess


def probe_login(command: str) -> tuple[bool, str]:
    """Run ``traex login status`` without reading credential contents."""
    try:
        completed = subprocess.run(
            [command, "login", "status"],
            capture_output=True,
            check=False,
            errors="replace",
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f"login status command failed: {exc}"
    output = (completed.stdout or completed.stderr).strip()
    if completed.returncode == 0:
        return True, output or "login status succeeded"
    return False, output or f"login status exited with code {completed.returncode}"
