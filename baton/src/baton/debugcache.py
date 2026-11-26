"""Debugcache module."""

from __future__ import annotations

import json
import os
from pathlib import Path


def default_root() -> Path:
    """Default root."""
    home = os.environ.get("BATON_HOME")
    base = Path(home) if home else Path.home() / ".conductor"
    return base / "baton"


class DebugCache:
    """Debug Cache."""

    def __init__(self, root: Path | None = None) -> None:
        self._dir = (root or default_root()) / "debug"

    def _path(self, session_id: str) -> Path:
        return self._dir / f"{session_id}.json"

    def load(self, session_id: str) -> dict[str, str]:
        """Load."""
        path = self._path(session_id)
        if not path.is_file():
            return {}
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        if not isinstance(raw, dict):
            return {}
        return {str(k): str(v) for k, v in raw.items()}

    def store(self, session_id: str, provider: str, agent_session_id: str) -> None:
        """Store."""
        data = self.load(session_id)
        data[provider] = agent_session_id
        self._dir.mkdir(parents=True, exist_ok=True)
        self._path(session_id).write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )

    def clear(self, session_id: str) -> None:
        """Clear."""
        self._path(session_id).unlink(missing_ok=True)
