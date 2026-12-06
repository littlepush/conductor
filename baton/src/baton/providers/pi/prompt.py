"""Pi prompt rendering and live skill expansion."""

from __future__ import annotations

import re
from pathlib import Path

from baton.metadata.skill_md import read_skill_text
from baton.protocol.prompt import prompt_text

_TOKEN_SPLIT = re.compile(r"(\s+)")
_SKILL_TOKEN = re.compile(r"^/(\S+)$")


def command_inventory(commands: object) -> tuple[dict[str, Path], set[str]]:
    """Return confirmed skill files and non-skill command names."""
    skills: dict[str, Path] = {}
    native_commands: set[str] = set()
    if not isinstance(commands, list):
        return skills, native_commands
    for item in commands:
        if not isinstance(item, dict):
            continue
        name = item.get("name")
        source = item.get("source")
        if not isinstance(name, str) or not name:
            continue
        if source != "skill":
            native_commands.add(name.removeprefix("/"))
            continue
        if not name.startswith("skill:"):
            continue
        skill_name = name.removeprefix("skill:")
        source_info = item.get("sourceInfo")
        path = source_info.get("path") if isinstance(source_info, dict) else None
        if skill_name and isinstance(path, str) and path:
            skills.setdefault(skill_name, Path(path))
    return skills, native_commands


def render_prompt(
    blocks: list[dict], skills: dict[str, Path], native_commands: set[str]
) -> tuple[str, list[str]]:
    """Render accepted blocks after expanding confirmed skill tokens once."""
    expanded = False
    warnings: list[str] = []
    rendered_blocks: list[dict] = []
    for block in blocks:
        if not expanded and isinstance(block, dict) and block.get("type") == "text":
            text, block_warnings = _expand_text(str(block.get("text", "")), skills, native_commands)
            rendered_blocks.append({**block, "text": text})
            warnings.extend(block_warnings)
            expanded = True
        else:
            rendered_blocks.append(block)
    return prompt_text(rendered_blocks), warnings


def _expand_text(
    text: str, skills: dict[str, Path], native_commands: set[str]
) -> tuple[str, list[str]]:
    if text.startswith("/skill:"):
        return text, []
    seen: set[str] = set()
    output: list[str] = []
    warnings: list[str] = []
    for part in _TOKEN_SPLIT.split(text):
        match = None if part.isspace() else _SKILL_TOKEN.fullmatch(part)
        if match is None:
            output.append(part)
            continue
        name = match.group(1)
        path = skills.get(name)
        if path is None or name in native_commands:
            output.append(part)
            continue
        if name in seen:
            output.append(name)
            continue
        content = read_skill_text(path)
        if content is None:
            output.append(part)
            warnings.append(f"the Pi skill {name} could not be read; its token was unchanged")
            continue
        body = _without_frontmatter(content)
        output.append(
            f'<skill name="{name}" location="{path}">\n'
            f"References are relative to {path.parent}.\n\n"
            f"{body}\n</skill>"
        )
        seen.add(name)
    return "".join(output), warnings


def _without_frontmatter(content: str) -> str:
    if not content.startswith("---"):
        return content.strip()
    end = content.find("\n---", 3)
    if end < 0:
        return content.strip()
    return content[end + 4 :].lstrip("\r\n").rstrip()
