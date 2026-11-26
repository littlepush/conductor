"""Init module."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class AgentMatcher:
    """Agent Matcher."""

    agent_name: str
    min_version: str | None = None
    max_version: str | None = None


class AgentCompatibilityPatch(Protocol):
    """Agent Compatibility Patch."""

    name: str
    applies_to: AgentMatcher

    def rewrite_initialize_result(self, raw: dict) -> dict | None:
        """Rewrite initialize result."""
        ...

    def rewrite_session_update(self, raw: dict) -> dict | list[dict] | None:
        """Rewrite session update."""
        ...

    def rewrite_prompt_blocks(self, blocks: list[dict]) -> list[dict] | None:
        """Rewrite prompt blocks."""
        ...

    def resolve_tool_action(
        self, name: str, raw_input: object, acp_kind: str | None
    ) -> tuple[str, list[str]] | None:
        """Resolve tool action."""
        ...

    def interpret_meta(self, meta: dict) -> str | None:
        """Interpret meta."""
        ...

    def child_session_of(self, meta: dict) -> tuple[str, str] | None:
        """Child session of."""
        ...

    def interpret_background(self, update: dict, tool_memory: dict) -> bool | None:
        """Interpret background."""
        ...


from baton.providers.acp.patches.kimi import KimiPatch  # noqa: E402
from baton.providers.acp.patches.opencode import OpenCodePatch  # noqa: E402
from baton.providers.acp.patches.traex import TraexPatch  # noqa: E402

PATCHES: tuple[type, ...] = (OpenCodePatch, KimiPatch, TraexPatch)


def match_patch(
    compat_patch: str,
    agent_name: str | None,
    agent_version: str | None,
) -> AgentCompatibilityPatch | None:
    """Match patch."""
    if compat_patch == "none" or not agent_name:
        return None
    lowered = agent_name.lower()
    for patch_cls in PATCHES:
        if compat_patch != "auto" and getattr(patch_cls, "name", "") != compat_patch:
            continue
        patch = patch_cls()
        matcher = patch.applies_to
        if matcher.agent_name.lower() != lowered:
            continue
        if not _version_in_range(agent_version, matcher):
            continue
        return patch  # type: ignore[return-value]
    return None


def _version_in_range(version: str | None, matcher: AgentMatcher) -> bool:
    """Version in range."""
    if matcher.min_version is None and matcher.max_version is None:
        return True
    return version is not None
