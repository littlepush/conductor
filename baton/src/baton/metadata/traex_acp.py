"""TraeX ACP metadata collector.

TraeX exposes loaded skills through ``available_commands_update`` alongside
built-in slash commands. The wire shape identifies skills with the input hint
``Optional skill instructions``.
"""

from __future__ import annotations

from baton.catalog import ProviderEntry
from baton.metadata.acp_collector import AcpMetadataCollector
from baton.metadata.model import ChannelResult, CommandEntry, SkillEntry, normalize_text

CHANNEL_TRAEX_ACP = "traex-acp"

_BUILTIN_COMMANDS = {
    "compact",
    "init",
    "logout",
    "review",
    "review-branch",
    "review-commit",
}


class TraexAcpCollector(AcpMetadataCollector):
    """Collect TraeX ACP settings, commands, and loaded skills."""

    channel = CHANNEL_TRAEX_ACP

    def __init__(self, entry: ProviderEntry, timeout_seconds: float = 10.0) -> None:
        super().__init__(entry, timeout_seconds=timeout_seconds)
        self._skills: list[SkillEntry] = []

    async def collect(self, cwd: str) -> ChannelResult:
        """Collect ACP metadata and attach skills classified from commands."""
        result = await super().collect(cwd)
        result.skills = self._skills
        for entry in result.skills:
            entry.source = self.channel
        return result

    def _parse_commands(self, command_updates: list[dict]) -> list[CommandEntry]:
        commands: list[CommandEntry] = []
        skills: list[SkillEntry] = []
        for item in _command_items(command_updates):
            raw_name = item.get("name")
            if not isinstance(raw_name, str) or not raw_name:
                continue
            name = normalize_text(raw_name).lstrip("/")
            raw_description = item.get("description")
            description = (
                normalize_text(raw_description) if isinstance(raw_description, str) else ""
            )
            if _is_skill(item, name):
                skills.append(SkillEntry(id=name, name=name, description=description))
            else:
                commands.append(CommandEntry(name=name, description=description))
        self._skills = skills
        return commands


def _command_items(command_updates: list[dict]) -> list[dict]:
    """Flatten supported ACP available-command field spellings."""
    items: list[dict] = []
    for update in command_updates:
        if not isinstance(update, dict):
            continue
        values = update.get("commands")
        if not isinstance(values, list):
            values = update.get("availableCommands")
        if not isinstance(values, list):
            values = update.get("available_commands")
        if isinstance(values, list):
            items.extend(item for item in values if isinstance(item, dict))
    return items


def _is_skill(item: dict, name: str) -> bool:
    """Classify the observed TraeX skill command shape."""
    if name in _BUILTIN_COMMANDS:
        return False
    raw_kind = item.get("kind") or item.get("type") or item.get("category")
    if isinstance(raw_kind, str):
        normalized = raw_kind.strip().lower()
        if normalized in {"skill", "skills"}:
            return True
        if normalized in {"command", "commands", "slash_command", "slash-command"}:
            return False
    input_value = item.get("input")
    hint = input_value.get("hint") if isinstance(input_value, dict) else item.get("input_hint")
    return isinstance(hint, str) and hint.strip().lower() == "optional skill instructions"
