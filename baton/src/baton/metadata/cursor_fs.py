"""Cursor fs module."""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path

from baton.metadata.model import ChannelResult, SkillEntry, normalize_text
from baton.metadata.skill_md import SkillCandidate, scan_skill_dir

CHANNEL_CURSOR_FS = "cursor-fs"


class CursorFsCollector:
    """Cursor Fs Collector."""

    channel = CHANNEL_CURSOR_FS

    def __init__(
        self,
        entry: object,
        home_resolver: Callable[[], str] | None = None,
        external_home_resolver: Callable[[], Path] | None = None,
    ) -> None:

        self._home_resolver = home_resolver if home_resolver is not None else _default_home

        self._external_home_resolver = (
            external_home_resolver if external_home_resolver is not None else Path.home
        )

    async def collect(self, cwd: str) -> ChannelResult:
        """Collect."""
        cursor_root = Path(self._home_resolver())
        external_home = self._external_home_resolver()
        warnings: list[str] = []

        sources = [
            cursor_root / "skills",
            external_home / ".claude" / "skills",
            external_home / ".codex" / "skills",
            external_home / ".grok" / "skills",
            external_home / ".agents" / "skills",
            cursor_root / "skills-cursor",
        ]
        existing = [path for path in sources if path.is_dir()]
        if not existing:
            warnings.append(
                f"none of the cursor skill source directories exist, skills not "
                f"collected: {', '.join(str(p) for p in sources)}"
            )
            return ChannelResult(channel=self.channel, skills=[], warnings=warnings)
        seen: set[str] = set()
        skills: list[SkillEntry] = []
        for source in existing:
            scan_skill_dir(source, include_flat=False, seen=seen, results=skills, accept=_accept)
        return ChannelResult(channel=self.channel, skills=skills, warnings=warnings)


def _default_home() -> str:
    """Default home."""
    return os.environ.get("CURSOR_CONFIG_DIR") or str(Path.home() / ".cursor")


def _accept(candidate: SkillCandidate) -> SkillEntry | None:
    """Accept."""
    if candidate.flat:
        return None
    name = candidate.frontmatter.get("name", "").strip()
    description = normalize_text(candidate.frontmatter.get("description", ""))
    if not name or not description:
        return None
    return SkillEntry(id=name, name=name, description=description)
