"""Kimi fs module."""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from pathlib import Path

from baton.metadata.model import ChannelResult, SkillEntry, normalize_text
from baton.metadata.skill_md import (
    FLAT_DESCRIPTION_MAX_CHARS,
    SkillCandidate,
    parse_frontmatter,
    scan_skill_dir,
)

CHANNEL_KIMI_FS = "kimi-fs"


_ALLOWED_TYPES = frozenset({"prompt", "inline", "flow"})


class KimiFsCollector:
    """Kimi Fs Collector."""

    channel = CHANNEL_KIMI_FS

    def __init__(
        self,
        entry: object,
        home_resolver: Callable[[], str] | None = None,
        shared_agents_dir: Path | None = None,
    ) -> None:

        self._home_resolver = home_resolver if home_resolver is not None else _default_home

        self._shared_agents_dir = (
            shared_agents_dir
            if shared_agents_dir is not None
            else Path.home() / ".agents" / "skills"
        )

    async def collect(self, cwd: str) -> ChannelResult:
        """Collect."""
        home = Path(self._home_resolver())
        warnings: list[str] = []
        seen: set[str] = set()
        skills: list[SkillEntry] = []

        scan_skill_dir(
            home / "skills", include_flat=True, seen=seen, results=skills, accept=_user_accept
        )
        scan_skill_dir(
            self._shared_agents_dir,
            include_flat=True,
            seen=seen,
            results=skills,
            accept=_user_accept,
        )
        _collect_plugin_skills(home, skills, warnings)

        return ChannelResult(channel=self.channel, skills=skills, warnings=warnings)


def _default_home() -> str:
    """Default home."""
    return os.environ.get("KIMI_CODE_HOME") or str(Path.home() / ".kimi-code")


def _read_json(path: Path) -> object:
    """Read json."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _type_allowed(frontmatter: dict[str, str]) -> bool:
    """Type allowed."""
    return frontmatter.get("type", "prompt").strip() in _ALLOWED_TYPES


def _user_accept(candidate: SkillCandidate) -> SkillEntry | None:
    """User accept."""
    if not _type_allowed(candidate.frontmatter):
        return None
    description = normalize_text(candidate.frontmatter.get("description", ""))
    if candidate.flat:
        if not description:
            description = normalize_text(candidate.body_first_line)[:FLAT_DESCRIPTION_MAX_CHARS]
    else:
        if not candidate.frontmatter.get("name", "").strip() or not description:
            return None
    if not description:
        return None
    name = candidate.name
    return SkillEntry(id=name, name=name, description=description)


def _collect_plugin_skills(home: Path, skills: list[SkillEntry], warnings: list[str]) -> None:
    """Collect plugin skills."""
    installed_path = home / "plugins" / "installed.json"
    installed = _read_json(installed_path)
    plugins = installed.get("plugins") if isinstance(installed, dict) else None
    if not isinstance(plugins, list):
        warnings.append(
            f"kimi plugin list missing or broken, plugin skills not collected: {installed_path}"
        )
        return
    for item in plugins:
        if not isinstance(item, dict):
            continue
        plugin_id = item.get("id")
        root_value = item.get("root")
        if not isinstance(plugin_id, str) or not plugin_id:
            continue
        if not isinstance(root_value, str) or not root_value:
            continue
        if item.get("enabled") is not True:
            continue

        _collect_one_plugin(plugin_id, Path(root_value), skills, warnings)


def _collect_one_plugin(
    plugin_id: str,
    root: Path,
    skills: list[SkillEntry],
    warnings: list[str],
) -> None:
    """Collect one plugin."""
    manifest = _read_manifest(root)
    if manifest is None:
        return
    accept = _make_plugin_accept(plugin_id)

    seen: set[str] = set()
    for skill_dir in _plugin_skill_dirs(plugin_id, root, manifest, warnings):
        skill_md = skill_dir / "SKILL.md"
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
        skills.append(entry)


def _read_manifest(root: Path) -> dict | None:
    """Read manifest."""
    for candidate in (root / "kimi.plugin.json", root / ".kimi-plugin" / "plugin.json"):
        data = _read_json(candidate)
        if isinstance(data, dict):
            return data
    return None


def _plugin_skill_dirs(
    plugin_id: str,
    root: Path,
    manifest: dict,
    warnings: list[str],
) -> list[Path]:
    """Plugin skill dirs."""
    paths_field = manifest.get("skills")
    if paths_field is None:
        if (root / "SKILL.md").is_file():
            return [root]
        warnings.append(
            f"kimi plugin {plugin_id} has no skill root ({root}/SKILL.md does not exist)"
        )
        return []
    if isinstance(paths_field, str):
        rel_paths = [paths_field]
    elif isinstance(paths_field, list):
        rel_paths = [item for item in paths_field if isinstance(item, str)]
    else:
        warnings.append(
            f"kimi plugin {plugin_id} has an unexpected skills field type, "
            f"not collected: {type(paths_field).__name__}"
        )
        return []
    return _resolve_skill_dirs(plugin_id, root, rel_paths, warnings)


def _resolve_skill_dirs(
    plugin_id: str,
    root: Path,
    rel_paths: list[str],
    warnings: list[str],
) -> list[Path]:
    """Resolve skill dirs."""
    skill_dirs: list[Path] = []
    for rel in rel_paths:
        base = root / rel
        if not base.is_dir():
            warnings.append(
                f"kimi plugin {plugin_id} skills path is invalid (directory does not exist): {base}"
            )
            continue
        if (base / "SKILL.md").is_file():
            skill_dirs.append(base)
            continue
        children = _skill_children(base)
        if not children:
            warnings.append(
                f"kimi plugin {plugin_id} skills path has no skills (no SKILL.md): {base}"
            )
            continue
        skill_dirs.extend(children)
    return skill_dirs


def _skill_children(base: Path) -> list[Path]:
    """Skill children."""
    try:
        entries = sorted(base.iterdir())
    except OSError:
        return []
    return [item for item in entries if item.is_dir() and (item / "SKILL.md").is_file()]


def _make_plugin_accept(plugin_id: str) -> Callable[[SkillCandidate], SkillEntry | None]:
    """Make plugin accept."""

    def accept(candidate: SkillCandidate) -> SkillEntry | None:
        if not _type_allowed(candidate.frontmatter):
            return None
        name = candidate.frontmatter.get("name", "").strip()
        description = normalize_text(candidate.frontmatter.get("description", ""))
        if not name or not description:
            return None
        qualified = f"{plugin_id}:{name}"
        return SkillEntry(id=qualified, name=qualified, description=description)

    return accept
