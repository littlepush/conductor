"""Patch module."""

from __future__ import annotations

from baton.providers.acp.patches import AgentMatcher

ZCODE_CHILD_AGENT_META = "zcode/child-agent"


class ZcodePatch:
    """Zcode Patch."""

    name = "zcode"
    applies_to = AgentMatcher(agent_name="zcode")

    def rewrite_initialize_result(self, raw: dict) -> dict | None:
        """Rewrite initialize result."""
        return None

    def rewrite_session_update(self, raw: dict) -> dict | list[dict] | None:
        """Rewrite session update."""
        return None

    def rewrite_prompt_blocks(self, blocks: list[dict]) -> list[dict] | None:
        """Rewrite prompt blocks."""
        return None

    def resolve_tool_action(
        self, name: str, raw_input: object, acp_kind: str | None
    ) -> tuple[str, list[str]] | None:
        """Resolve tool action."""
        return None

    def interpret_meta(self, meta: dict) -> str | None:
        """Interpret meta."""
        child = meta.get(ZCODE_CHILD_AGENT_META)
        if isinstance(child, dict):
            label = child.get("label")
            if isinstance(label, str) and label:
                return label
        return None

    def child_session_of(self, meta: dict) -> tuple[str, str] | None:
        """Child session of."""
        return None

    def interpret_background(self, update: dict, tool_memory: dict) -> bool | None:
        """Interpret background."""
        return None
