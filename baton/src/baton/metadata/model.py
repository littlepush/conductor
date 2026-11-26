"""Model module."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime

from baton import __version__

AGENT_KIND_PRIMARY = "primary"
AGENT_KIND_SUBAGENT = "subagent"


SCOPE_GLOBAL = "global"
SCOPE_PROJECT = "project"


DISPLAY_MAX_CHARS = 160


def normalize_text(text: str) -> str:
    """Normalize text."""
    return " ".join(text.split())


def truncate_for_display(text: str) -> str:
    """Truncate for display."""
    if len(text) <= DISPLAY_MAX_CHARS:
        return text
    return text[:DISPLAY_MAX_CHARS] + "…"


@dataclass
class ModelEntry:
    """Model Entry."""

    id: str
    provider_id: str
    model_id: str
    name: str = ""
    default: bool = False
    variants: list[str] = field(default_factory=list)
    source: str = ""

    def to_dict(self) -> dict:
        """To dict."""
        return {
            "id": self.id,
            "provider_id": self.provider_id,
            "model_id": self.model_id,
            "name": self.name,
            "default": self.default,
            "variants": list(self.variants),
            "source": self.source,
        }


@dataclass
class AgentEntry:
    """Agent Entry."""

    id: str
    name: str = ""
    kind: str = AGENT_KIND_PRIMARY
    description: str = ""
    default: bool | None = None
    hidden: bool = False
    source: str = ""

    def to_dict(self) -> dict:
        """To dict."""
        data: dict = {
            "id": self.id,
            "name": self.name,
            "kind": self.kind,
            "description": self.description,
        }
        if self.default is not None:
            data["default"] = self.default
        data["source"] = self.source
        return data


@dataclass
class SkillEntry:
    """Skill Entry."""

    id: str
    name: str = ""
    description: str = ""
    source: str = ""

    def to_dict(self) -> dict:
        """To dict."""
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "source": self.source,
        }


@dataclass
class CommandEntry:
    """Command Entry."""

    name: str
    description: str = ""
    source: str = ""

    def to_dict(self) -> dict:
        """To dict."""
        return {
            "name": self.name,
            "description": self.description,
            "source": self.source,
        }


@dataclass
class ThoughtLevelEntry:
    """Thought Level Entry."""

    value: str
    name: str = ""
    default: bool = False
    source: str = ""

    def to_dict(self) -> dict:
        """To dict."""
        data: dict = {"value": self.value, "name": self.name}
        if self.default:
            data["default"] = True
        data["source"] = self.source
        return data


@dataclass
class ChannelResult:
    """Channel Result."""

    channel: str
    models: list[ModelEntry] = field(default_factory=list)
    agents: list[AgentEntry] = field(default_factory=list)
    skills: list[SkillEntry] = field(default_factory=list)
    commands: list[CommandEntry] = field(default_factory=list)
    thought_levels: list[ThoughtLevelEntry] = field(default_factory=list)
    agent_name: str | None = None
    agent_version: str | None = None
    warnings: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:

        for entry in (
            *self.models,
            *self.agents,
            *self.skills,
            *self.commands,
            *self.thought_levels,
        ):
            entry.source = self.channel


@dataclass
class Scope:
    """Scope."""

    mode: str = SCOPE_GLOBAL
    workdir: str | None = None

    def to_dict(self) -> dict:
        """To dict."""
        return {"mode": self.mode, "workdir": self.workdir}


@dataclass
class ProviderMetadata:
    """Provider Metadata."""

    provider: str
    ok: bool = True
    config_layout: dict | None = None
    agent_name: str | None = None
    agent_version: str | None = None
    scope: Scope = field(default_factory=Scope)
    duration_ms: int | None = None
    models: list[ModelEntry] = field(default_factory=list)
    agents: list[AgentEntry] = field(default_factory=list)
    skills: list[SkillEntry] = field(default_factory=list)
    commands: list[CommandEntry] = field(default_factory=list)
    thought_levels: list[ThoughtLevelEntry] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    primary_channel: str | None = None
    error_code: str | None = None
    error_message: str | None = None

    def to_dict(self) -> dict:
        """To dict."""
        data: dict = {"provider": self.provider, "ok": self.ok}
        if self.config_layout is not None:
            data["config_layout"] = self.config_layout
        if self.ok:
            data["agent"] = {"name": self.agent_name, "version": self.agent_version}
            data["scope"] = self.scope.to_dict()
            data["duration_ms"] = self.duration_ms
            data["models"] = [entry.to_dict() for entry in self.models]
            data["agents"] = [entry.to_dict() for entry in self.agents]
            data["skills"] = [entry.to_dict() for entry in self.skills]
            data["commands"] = [entry.to_dict() for entry in self.commands]
            data["thought_levels"] = [entry.to_dict() for entry in self.thought_levels]
        else:
            data["error"] = {"code": self.error_code, "message": self.error_message}
        data["warnings"] = list(self.warnings)
        return data


def make_failure(
    provider: str,
    code: str,
    message: str,
    warnings: Sequence[str] = (),
) -> ProviderMetadata:
    """Make failure."""
    return ProviderMetadata(
        provider=provider,
        ok=False,
        error_code=code,
        error_message=message,
        warnings=list(warnings),
    )


def now_local_ts() -> str:
    """Now local ts."""
    return datetime.now().astimezone().isoformat(timespec="seconds")


def build_envelope(
    providers: Sequence[ProviderMetadata],
    baton_version: str | None = None,
    generated_at: str | None = None,
) -> dict:
    """Build envelope."""
    return {
        "baton_version": baton_version if baton_version is not None else __version__,
        "generated_at": generated_at if generated_at is not None else now_local_ts(),
        "providers": [item.to_dict() for item in providers],
    }


def parse_named_commands(items: object) -> list[CommandEntry]:
    """Parse command entries that share name and description fields.

    Example: parse_named_commands([{"name": "review", "description": "Review code"}])
    """
    commands: list[CommandEntry] = []
    if not isinstance(items, list):
        return commands
    for item in items:
        if not isinstance(item, dict):
            continue
        raw_name = item.get("name")
        if not isinstance(raw_name, str) or not raw_name:
            continue
        raw_description = item.get("description")
        commands.append(
            CommandEntry(
                name=normalize_text(raw_name),
                description=normalize_text(raw_description)
                if isinstance(raw_description, str)
                else "",
            )
        )
    return commands
