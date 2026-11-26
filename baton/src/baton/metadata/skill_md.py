"""Skill md module."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from baton.metadata.model import SkillEntry

FLAT_DESCRIPTION_MAX_CHARS = 240


_BLOCK_MARKER = re.compile(r"[|>][+-]?")


def read_skill_text(path: Path) -> str | None:
    """Read skill text."""
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, ValueError):
        return None


def parse_frontmatter_text(content: str) -> dict[str, str] | None:
    """Parse frontmatter text."""
    if not content.startswith("---"):
        return None
    end = content.find("\n---", 3)
    if end < 0:
        return None
    block = content[3:end]
    fields: dict[str, str] = {}
    lines = block.splitlines()
    index = 0
    while index < len(lines):
        line = lines[index]
        index += 1
        colon = line.find(":")
        if colon <= 0:
            continue
        key = line[:colon].strip()
        if not key:
            continue
        raw_value = line[colon + 1 :].strip()
        if _BLOCK_MARKER.fullmatch(raw_value):
            block_lines = _collect_block_lines(lines, index)
            fields[key] = "\n".join(block_lines)

            index += len(block_lines)
        else:
            fields[key] = raw_value.strip('"').strip("'")
    return fields


def _collect_block_lines(lines: list[str], start: int) -> list[str]:
    """Collect block lines."""
    collected: list[str] = []
    for line in lines[start:]:
        if not line.strip():
            collected.append("")
            continue
        if not line[:1].isspace():
            break
        collected.append(line.strip())
    return collected


def parse_frontmatter(path: Path) -> dict[str, str] | None:
    """Parse frontmatter."""
    content = read_skill_text(path)
    if content is None:
        return None
    return parse_frontmatter_text(content)


def body_first_line(content: str) -> str:
    """Body first line."""
    lines: list[str]
    if content.startswith("---"):
        end = content.find("\n---", 3)
        if end < 0:
            return ""
        lines = content[end:].splitlines()

        for position, line in enumerate(lines):
            if line.startswith("---"):
                lines = lines[position + 1 :]
                break
        else:
            return ""
    else:
        lines = content.splitlines()
    for line in lines:
        if line.strip():
            return line
    return ""


@dataclass
class SkillCandidate:
    """Skill Candidate."""

    path: Path
    """Path of the SKILL.md (directory form) or flat .md file, for path rules in the caller."""

    frontmatter: dict[str, str]
    """Parsed key-value pairs (single-line values and block scalar text); an empty dict when the flat form has no frontmatter."""

    fallback_name: str
    """Fallback for name: the directory name in directory form, the file name without .md in flat form."""

    flat: bool = False
    """Whether this is the flat form (a single .md file placed directly in the directory)."""

    body_first_line: str = ""
    """First non-empty body line (flat form only, raw text; used as description fallback material)."""

    @property
    def name(self) -> str:
        """Name."""
        name = self.frontmatter.get("name", "").strip()
        return name or self.fallback_name


def scan_skill_dir(
    directory: Path,
    *,
    include_flat: bool,
    seen: set[str],
    results: list[SkillEntry],
    accept: Callable[[SkillCandidate], SkillEntry | None],
) -> None:
    """Scan skill dir."""
    if not directory.is_dir():
        return
    try:
        entries = sorted(directory.iterdir())
    except OSError:
        return

    for skill_dir in entries:
        if not skill_dir.is_dir():
            continue
        skill_md = skill_dir / "SKILL.md"
        if not skill_md.is_file():
            continue
        frontmatter = parse_frontmatter(skill_md)
        if frontmatter is None:
            continue
        candidate = SkillCandidate(
            path=skill_md, frontmatter=frontmatter, fallback_name=skill_dir.name
        )
        if candidate.name in seen:
            continue
        entry = accept(candidate)
        if entry is None:
            continue
        seen.add(candidate.name)
        results.append(entry)

    if not include_flat:
        return
    for md_file in entries:
        if not md_file.is_file() or md_file.suffix != ".md":
            continue
        if md_file.name == "SKILL.md":
            continue
        content = read_skill_text(md_file)
        if content is None:
            continue
        frontmatter = parse_frontmatter_text(content) or {}
        candidate = SkillCandidate(
            path=md_file,
            frontmatter=frontmatter,
            fallback_name=md_file.stem,
            flat=True,
            body_first_line=body_first_line(content),
        )
        if candidate.name in seen:
            continue
        entry = accept(candidate)
        if entry is None:
            continue
        seen.add(candidate.name)
        results.append(entry)
