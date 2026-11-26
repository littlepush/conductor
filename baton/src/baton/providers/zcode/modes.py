"""Modes module."""

from __future__ import annotations

DEFAULT_MODE = "yolo"


MODE_VOCABULARY: tuple[str, ...] = ("plan", "build", "edit", "guarded", "yolo")

_MODE_DISPLAY = {
    "plan": "Plan",
    "build": "Build",
    "edit": "Edit",
    "guarded": "Guarded",
    "yolo": "Yolo",
}


def mode_display(mode: str) -> str:
    """Mode display."""
    return _MODE_DISPLAY.get(mode, mode)
