"""Kimi title module."""

from __future__ import annotations

import json
from pathlib import Path

from baton.providers.kimi_telemetry import _find_session_dir, _resolve_kimi_home


def read_initial_title(
    agent_session_id: str, *, kimi_home: str | Path | None = None
) -> dict | None:
    """Read initial title."""
    if not agent_session_id:
        return None
    session_dir = _find_session_dir(_resolve_kimi_home(kimi_home), agent_session_id)
    if session_dir is None:
        return None
    state_path = session_dir / "state.json"
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(state, dict):
        return None
    title = state.get("title")
    if not isinstance(title, str) or not title.strip():
        return None
    title_kind = state.get("titleKind")
    if state.get("isCustomTitle") is True:
        return {"title": title, "source": "custom"}
    if title_kind == "generated":
        return {"title": title, "source": "generated"}

    return None
