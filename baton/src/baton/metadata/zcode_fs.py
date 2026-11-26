"""Zcode fs module."""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from pathlib import Path

from baton.metadata.model import ChannelResult, CommandEntry, SkillEntry, normalize_text
from baton.metadata.skill_md import SkillCandidate, scan_skill_dir
from baton.providers.zcode.disk_models import latest_version_dir

CHANNEL_ZCODE_FS = "zcode-fs"


class ZcodeFsCollector:
    """Zcode Fs Collector."""

    channel = CHANNEL_ZCODE_FS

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
        cli_config = _read_json(home / "cli" / "config.json")
        disabled = _disabled_skill_paths(cli_config)
        enabled_plugins = _enabled_plugins(cli_config)

        seen: set[str] = set()
        skills: list[SkillEntry] = []

        def accept(candidate: SkillCandidate) -> SkillEntry | None:
            """Accept."""
            if str(candidate.path.resolve()) in disabled:
                return None
            description = normalize_text(candidate.frontmatter.get("description", ""))
            if not description:
                return None
            if candidate.frontmatter.get("user-invocable", "").lower() == "false":
                return None
            name = candidate.name
            return SkillEntry(id=name, name=name, description=description)

        scan_skill_dir(
            home / "skills", include_flat=False, seen=seen, results=skills, accept=accept
        )
        scan_skill_dir(
            self._shared_agents_dir, include_flat=False, seen=seen, results=skills, accept=accept
        )
        for marketplace, plugin in enabled_plugins:
            plugin_dir = home / "cli" / "plugins" / "cache" / marketplace / plugin
            latest = latest_version_dir(plugin_dir)
            if latest is not None:
                scan_skill_dir(
                    latest / "skills", include_flat=False, seen=seen, results=skills, accept=accept
                )
        scan_skill_dir(
            Path(cwd) / ".agents" / "skills",
            include_flat=False,
            seen=seen,
            results=skills,
            accept=accept,
        )

        commands = [
            CommandEntry(name=f"${skill.name}", description=skill.description) for skill in skills
        ]
        from baton.providers.zcode.disk_models import disk_models

        models, thought_levels = disk_models(home)
        return ChannelResult(
            channel=self.channel,
            models=models,
            skills=skills,
            commands=commands,
            thought_levels=thought_levels,
        )


def _default_home() -> str:
    """Default home."""
    return os.environ.get("ZCODE_HOME") or str(Path.home() / ".zcode")


def _read_json(path: Path) -> object:
    """Read json."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _disabled_skill_paths(cli_config: object) -> set[str]:
    """Disabled skill paths."""
    disabled: set[str] = set()
    if not isinstance(cli_config, dict):
        return disabled
    skills = cli_config.get("skills")
    if not isinstance(skills, dict):
        return disabled
    for skill_path, cfg in skills.items():
        if isinstance(cfg, dict) and cfg.get("enable") is False and isinstance(skill_path, str):
            disabled.add(skill_path)
    return disabled


def _enabled_plugins(cli_config: object) -> list[tuple[str, str]]:
    """Enabled plugins."""
    if not isinstance(cli_config, dict):
        return []
    plugins = cli_config.get("plugins")
    if not isinstance(plugins, dict):
        return []
    enabled = plugins.get("enabledPlugins")
    if not isinstance(enabled, dict):
        return []
    result: list[tuple[str, str]] = []
    for plugin_key, enabled_flag in enabled.items():
        if enabled_flag is not True or not isinstance(plugin_key, str):
            continue
        at_index = plugin_key.find("@")
        if at_index <= 0:
            continue
        result.append((plugin_key[at_index + 1 :], plugin_key[:at_index]))
    return result
