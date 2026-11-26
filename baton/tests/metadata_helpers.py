"""Metadata helpers module."""

from __future__ import annotations

from collections.abc import Sequence

from baton.metadata.model import (
    AGENT_KIND_PRIMARY,
    AgentEntry,
    ChannelResult,
    CommandEntry,
    ModelEntry,
    SkillEntry,
    ThoughtLevelEntry,
)

ACP = "acp"
SERVER = "opencode-server"


def model(entry_id: str, *, name: str | None = None, default: bool = False) -> ModelEntry:
    """Model."""
    provider_id, _, model_id = entry_id.rpartition("/")
    return ModelEntry(
        id=entry_id,
        provider_id=provider_id,
        model_id=model_id,
        name=name if name is not None else model_id,
        default=default,
    )


def agent(
    entry_id: str,
    kind: str = AGENT_KIND_PRIMARY,
    *,
    name: str | None = None,
    default: bool | None = None,
    hidden: bool = False,
    description: str = "",
) -> AgentEntry:
    """Agent."""
    return AgentEntry(
        id=entry_id,
        name=name if name is not None else entry_id,
        kind=kind,
        description=description,
        default=default,
        hidden=hidden,
    )


def skill(entry_id: str, *, description: str = "") -> SkillEntry:
    """Skill."""
    return SkillEntry(id=entry_id, name=entry_id, description=description)


def command(name: str, *, description: str = "") -> CommandEntry:
    """Command."""
    return CommandEntry(name=name, description=description)


def thought_level(
    value: str, *, name: str | None = None, default: bool = False
) -> ThoughtLevelEntry:
    """Thought level."""
    return ThoughtLevelEntry(value=value, name=name if name is not None else value, default=default)


def channel(
    name: str,
    *,
    models: Sequence[ModelEntry] = (),
    agents: Sequence[AgentEntry] = (),
    skills: Sequence[SkillEntry] = (),
    commands: Sequence[CommandEntry] = (),
    thought_levels: Sequence[ThoughtLevelEntry] = (),
    agent_name: str | None = None,
    agent_version: str | None = None,
    warnings: Sequence[str] = (),
) -> ChannelResult:
    """Channel."""
    return ChannelResult(
        channel=name,
        models=list(models),
        agents=list(agents),
        skills=list(skills),
        commands=list(commands),
        thought_levels=list(thought_levels),
        agent_name=agent_name,
        agent_version=agent_version,
        warnings=list(warnings),
    )
